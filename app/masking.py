"""PII masking with Presidio. Runs before any candidate text reaches the LLM or is stored.

What is masked: person names, emails, phone numbers (incl. Indian mobile formats), URLs,
locations, Aadhaar/PAN/credit-card numbers, IP addresses, and college names from a
deny-list (data/masking/colleges.json).
Each value becomes a numbered placeholder, e.g. "<PERSON_1>"; the same value always gets
the same placeholder within one text, so the answer still reads sensibly.

Fail closed: if anything goes wrong we raise MaskingError and the text goes nowhere.

Two filters stop technical answers being destroyed (spaCy tags "Kafka", "Adam", "GIL" as
names, and Presidio reads `self.name` as a URL):
  - single-word PERSON/LOCATION hits that are known tech terms are kept (allow-list).
  - URL hits are kept only if they look like real web addresses.
Emails, phones and colleges are never allow-listed.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.errors import MaskingError

log = logging.getLogger(__name__)

# Presidio entity -> placeholder label. Several detectors can map to one label.
_LABELS = {
    "PERSON": "PERSON",
    "EMAIL_ADDRESS": "EMAIL",
    "PHONE_NUMBER": "PHONE",
    "IN_MOBILE": "PHONE",
    "URL": "URL",
    "LOCATION": "LOCATION",
    "COLLEGE": "COLLEGE",
    "IN_AADHAAR": "ID_NUMBER",
    "IN_PAN": "ID_NUMBER",
    "CREDIT_CARD": "ID_NUMBER",
    "IP_ADDRESS": "IP_ADDRESS",
}
SCORE_THRESHOLD = 0.4

# Indian mobile: optional +91 / 91 / 0 prefix, then 10 digits starting 6-9, optional space/dash.
_IN_MOBILE_REGEX = r"(?<!\d)(?:\+?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?!\d)"

# Labels where the allow-list may veto a hit (NER guesses). Pattern-based labels are exact.
_ALLOW_LISTABLE = {"PERSON", "LOCATION"}
# A bare "a.b" only counts as a URL if it ends in one of these (so `self.name` is not a URL).
# Not every 2-letter country code: `main.py` must not become a URL (.py is Paraguay).
_WEB_TLDS = {
    *("com", "org", "net", "io", "dev", "in", "co", "ai", "edu", "app", "me", "info"),
    *("uk", "us", "ca", "au", "de", "sg", "ae", "gov", "ac", "biz", "xyz", "tech"),
    *("site", "online", "cloud", "ly", "gg", "tv", "page", "blog"),
}
_WORD_RE = re.compile(r"[A-Za-z0-9+#]+")


class MaskedText(BaseModel):
    """Text that has been through `Masker.mask`. Only this type is accepted by the scorer."""

    model_config = ConfigDict(frozen=True)

    text: str
    counts: dict[str, int]  # how many values of each label were masked (no values kept)


@dataclass(frozen=True)
class _Span:
    start: int
    end: int
    label: str
    score: float
    # Where the strongest detection sits. Used to number placeholders, so the same email
    # gets the same placeholder even when a merge widened one of its spans.
    key_start: int = -1
    key_end: int = -1

    def core(self) -> tuple[int, int]:
        return (self.key_start, self.key_end) if self.key_start >= 0 else (self.start, self.end)

    def key(self, text: str) -> tuple[str, str]:
        start, end = self.core()
        return self.label, text[start:end].casefold()


def load_colleges(path: Path) -> list[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        colleges = [str(c) for c in data["colleges"]]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise MaskingError(f"cannot load college deny-list {path}: {exc}") from exc
    if not colleges:
        raise MaskingError(f"college deny-list {path} is empty")
    return colleges


def load_tech_terms(path: Path, extra: Sequence[str] = ()) -> frozenset[str]:
    """Allow-list words (case-folded) from the curated file plus `extra` (e.g. bank words)."""
    try:
        terms = [str(t) for t in json.loads(path.read_text(encoding="utf-8"))["terms"]]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise MaskingError(f"cannot load tech terms {path}: {exc}") from exc
    words = {w.casefold() for term in [*terms, *extra] for w in _WORD_RE.findall(term)}
    return frozenset(words)


def looks_like_web_address(value: str) -> bool:
    value = value.strip().lower()
    if "://" in value or value.startswith("www."):
        return True
    host = value.split("/", 1)[0]
    return "." in host and host.rsplit(".", 1)[1] in _WEB_TLDS


def is_false_positive(label: str, value: str, allow_terms: frozenset[str]) -> bool:
    """True if a detector hit is almost certainly technical text, not PII."""
    if label == "URL":
        return not looks_like_web_address(value)
    if label in _ALLOW_LISTABLE:
        # Only single-word hits ("Kafka") are vetoed. A multi-word hit ("Rahul Kumar") is
        # always masked, even if each word happens to be in the allow-list.
        words = [w.casefold() for w in _WORD_RE.findall(value)]
        return len(words) == 1 and words[0] in allow_terms
    return False


def _merge_overlapping(spans: list[_Span]) -> list[_Span]:
    """Merge spans that overlap into one span covering both (label of the higher score).

    Dropping the weaker of two overlapping spans would leave part of it unmasked, e.g.
    PERSON "Anil Kumar" + LOCATION "Kumar Nagar" would leak "Nagar".
    """
    merged: list[_Span] = []
    for span in sorted(spans, key=lambda s: (s.start, -s.end)):
        if merged and span.start < merged[-1].end:
            last = merged[-1]
            best = last if last.score >= span.score else span
            end = max(last.end, span.end)
            merged[-1] = _Span(last.start, end, best.label, best.score, *best.core())
        else:
            merged.append(span)
    return merged


def replace_spans(text: str, spans: list[_Span]) -> MaskedText:
    """Swap each span for a numbered placeholder. Same value + label -> same placeholder."""
    numbering: dict[tuple[str, str], str] = {}
    counts: dict[str, int] = {}
    pieces: list[str] = []
    cursor = 0
    for span in _merge_overlapping(spans):
        key = span.key(text)
        if key not in numbering:
            counts[span.label] = counts.get(span.label, 0) + 1
            numbering[key] = f"<{span.label}_{counts[span.label]}>"
        pieces.append(text[cursor : span.start])
        pieces.append(numbering[key])
        cursor = span.end
    pieces.append(text[cursor:])
    return MaskedText(text="".join(pieces), counts=counts)


class Masker:
    """Wraps a Presidio AnalyzerEngine. Building it loads spaCy, so create it once."""

    def __init__(
        self,
        colleges: list[str],
        allow_terms: frozenset[str] = frozenset(),
        spacy_model: str = "en_core_web_lg",
    ) -> None:
        self._allow_terms = allow_terms
        try:
            self._analyzer = self._build_analyzer(colleges, spacy_model)
        except MaskingError:
            raise
        except Exception as exc:  # Presidio/spaCy raise many types
            raise MaskingError(f"could not start the PII masker: {exc}") from exc

    @staticmethod
    def _build_analyzer(colleges: list[str], spacy_model: str) -> Any:
        import spacy
        from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
        from presidio_analyzer.nlp_engine import NlpEngineProvider
        from presidio_analyzer.predefined_recognizers import (
            InAadhaarRecognizer,
            InPanRecognizer,
        )

        # Presidio silently downloads a missing spaCy model (and spaCy then calls sys.exit on
        # failure). We never want surprise downloads, so require it to be installed already.
        if not spacy.util.is_package(spacy_model):
            raise MaskingError(f"spaCy model {spacy_model!r} is not installed. Run `make install`.")

        nlp_engine = NlpEngineProvider(
            nlp_configuration={
                "nlp_engine_name": "spacy",
                "models": [{"lang_code": "en", "model_name": spacy_model}],
            }
        ).create_engine()
        analyzer = AnalyzerEngine(nlp_engine=nlp_engine, supported_languages=["en"])
        analyzer.registry.add_recognizer(
            PatternRecognizer(supported_entity="COLLEGE", deny_list=colleges)
        )
        analyzer.registry.add_recognizer(
            PatternRecognizer(
                supported_entity="IN_MOBILE",
                patterns=[Pattern(name="indian mobile", regex=_IN_MOBILE_REGEX, score=0.85)],
            )
        )
        # Indian ID numbers are not in Presidio's default (country-neutral) set.
        analyzer.registry.add_recognizer(InAadhaarRecognizer())
        analyzer.registry.add_recognizer(InPanRecognizer())
        return analyzer

    def mask(self, text: str) -> MaskedText:
        # Fold look-alikes FIRST, so an email typed in fullwidth letters is detected and masked
        # here instead of slipping past Presidio. Everything downstream sees this same text.
        text = fold_text(text)
        if not text.strip():
            return MaskedText(text=text, counts={})
        try:
            results = self._analyzer.analyze(
                text=text,
                language="en",
                entities=list(_LABELS),
                score_threshold=SCORE_THRESHOLD,
            )
            spans = [_Span(r.start, r.end, _LABELS[r.entity_type], r.score) for r in results]
            spans = [
                s
                for s in spans
                if not is_false_positive(s.label, text[s.start : s.end], self._allow_terms)
            ]
            masked = replace_spans(text, spans)
        except Exception as exc:  # fail closed on any analyzer error
            raise MaskingError(f"masking failed: {type(exc).__name__}") from exc
        log.info("masked text: %s", masked.counts)  # counts only, never values
        return masked


def fold_text(text: str) -> str:
    """Unicode compatibility form (NFKC: fullwidth letters become plain ones) without invisible
    format characters (such as zero-width spaces). Applied before masking and in comparisons."""
    text = unicodedata.normalize("NFKC", text)
    return "".join(ch for ch in text if unicodedata.category(ch) != "Cf")


def bank_words(texts: list[str]) -> list[str]:
    """Capitalised / mixed-case words from the question bank, e.g. 'Kafka', 'GraphQL'.

    These are technical vocabulary we wrote ourselves, so they are safe to allow-list.
    """
    return sorted({w for t in texts for w in _WORD_RE.findall(t) if w[:1].isupper()})


@lru_cache(maxsize=1)
def get_masker(
    colleges_path: Path, tech_terms_path: Path, extra_terms: tuple[str, ...], spacy_model: str
) -> Masker:
    """One shared Masker per process (loading spaCy takes a few seconds)."""
    allow = load_tech_terms(tech_terms_path, list(extra_terms))
    return Masker(load_colleges(colleges_path), allow, spacy_model)
