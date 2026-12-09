"""Masking with the real Presidio + spaCy model, on dummy PII only."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.errors import MaskingError
from app.masking import (
    Masker,
    _Span,
    is_false_positive,
    load_colleges,
    looks_like_web_address,
    replace_spans,
)

# ---- what must be masked ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "secret", "label"),
    [
        ("Reach me at priya.r@example.com please.", "priya.r@example.com", "EMAIL"),
        ("My number is +91 98765 43210.", "98765 43210", "PHONE"),
        ("Call 9876543210 after six.", "9876543210", "PHONE"),
        ("See my work at https://priya-portfolio.dev/projects.", "priya-portfolio.dev", "URL"),
        ("I studied at Anna University in 2021.", "Anna University", "COLLEGE"),
        ("i studied at iit madras.", "iit madras", "COLLEGE"),  # deny-list ignores case
        ("Hello, my name is Rahul Sharma.", "Rahul Sharma", "PERSON"),
        ("I live in Chennai near the beach.", "Chennai", "LOCATION"),
    ],
)
def test_pii_is_masked(masker: Masker, text: str, secret: str, label: str) -> None:
    masked = masker.mask(text)
    assert secret.lower() not in masked.text.lower()
    assert f"<{label}_1>" in masked.text
    assert masked.counts.get(label, 0) >= 1


def test_mixed_answer_keeps_technical_content(masker: Masker) -> None:
    text = (
        "Hi, I'm Priya Raman from Anna University (priya@example.com). The GIL lets one "
        "thread run Python bytecode at a time, so I use multiprocessing with Kafka and Django."
    )
    masked = masker.mask(text).text
    for secret in ("Priya", "Raman", "Anna University", "priya@example.com"):
        assert secret not in masked
    for kept in ("GIL", "one thread run Python bytecode", "multiprocessing", "Kafka", "Django"):
        assert kept in masked


@pytest.mark.parametrize(
    "text",
    [
        "The GIL lets one thread run Python bytecode at a time.",
        "Use self.name in __init__ and numpy.dot for the product.",
        "Adam usually converges faster than SGD; BERT uses attention.",
        "INNER JOIN keeps matching rows; LEFT JOIN keeps all left rows.",
    ],
)
def test_technical_answers_are_not_masked(masker: Masker, text: str) -> None:
    masked = masker.mask(text)
    assert masked.text == text
    assert masked.counts == {}


def test_same_value_gets_same_placeholder(masker: Masker) -> None:
    masked = masker.mask("Email a@example.com, then email a@example.com again, or b@example.com.")
    assert masked.text.count("<EMAIL_1>") == 2
    assert "<EMAIL_2>" in masked.text
    assert masked.counts["EMAIL"] == 2


def test_empty_text(masker: Masker) -> None:
    assert masker.mask("   ").text == "   "


# ---- helpers (pure, no model) ---------------------------------------------------------------


def test_replace_spans_prefers_stronger_overlap() -> None:
    text = "Ravi Kumar"
    spans = [_Span(0, 4, "PERSON", 0.6), _Span(0, 10, "PERSON", 0.85)]
    assert replace_spans(text, spans).text == "<PERSON_1>"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://x.y/z", True),
        ("www.example", True),
        ("priya.dev", True),
        ("example.com/path", True),
        ("self.name", False),
        ("numpy.dot", False),
        ("torch.nn", False),
    ],
)
def test_looks_like_web_address(value: str, expected: bool) -> None:
    assert looks_like_web_address(value) is expected


def test_allow_list_only_vetoes_ner_labels() -> None:
    allow = frozenset({"kafka", "adam"})
    assert is_false_positive("PERSON", "Kafka", allow)
    assert not is_false_positive("PERSON", "Rahul", allow)
    assert not is_false_positive("PERSON", "Adam Smith", allow)  # 'smith' is not a tech word
    assert not is_false_positive("EMAIL", "kafka@example.com", allow)  # never for emails
    assert not is_false_positive("COLLEGE", "Kafka", allow)


def test_bad_college_list_fails_closed(tmp_path: Path) -> None:
    bad = tmp_path / "colleges.json"
    bad.write_text('{"colleges": []}', encoding="utf-8")
    with pytest.raises(MaskingError):
        load_colleges(bad)


def test_masker_with_missing_spacy_model_fails_closed() -> None:
    with pytest.raises(MaskingError):
        Masker(["Some College"], frozenset(), spacy_model="xx_not_a_real_model")


def test_analyzer_error_fails_closed(masker: Masker, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(**kwargs: object) -> None:
        raise RuntimeError("analyzer broke")

    monkeypatch.setattr(masker._analyzer, "analyze", boom)
    with pytest.raises(MaskingError):
        masker.mask("Rahul Sharma wrote this")


# ---- review fixes ------------------------------------------------------------------------------


def test_partial_overlap_masks_the_union() -> None:
    # PERSON "Anil Kumar" + LOCATION "Kumar Nagar": dropping either would leak a word.
    text = "I am Anil Kumar Nagar resident"
    spans = [_Span(5, 15, "PERSON", 0.85), _Span(10, 21, "LOCATION", 0.6)]
    masked = replace_spans(text, spans)
    assert masked.text == "I am <PERSON_1> resident"
    assert "Nagar" not in masked.text and "Anil" not in masked.text


def test_merged_span_keeps_numbering_of_strongest_detection() -> None:
    text = "Email a@x.com or a@x.com"
    spans = [_Span(0, 13, "PERSON", 0.85), _Span(6, 13, "EMAIL", 1.0), _Span(17, 24, "EMAIL", 1.0)]
    assert replace_spans(text, spans).text == "<EMAIL_1> or <EMAIL_1>"


def test_multi_word_name_of_allow_listed_words_is_still_masked() -> None:
    allow = frozenset({"kafka", "spark"})
    assert is_false_positive("PERSON", "Spark", allow)
    assert not is_false_positive("PERSON", "Kafka Spark", allow)


@pytest.mark.parametrize("value", ["priya.co.uk", "portfolio.xyz"])
def test_more_web_tlds(value: str) -> None:
    assert looks_like_web_address(value)


def test_python_file_name_is_not_a_url() -> None:
    assert not looks_like_web_address("main.py")


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("My PAN is ABCPE1234F, please note.", "ABCPE1234F"),
        ("Server was at 192.168.10.25 during the outage.", "192.168.10.25"),
    ],
)
def test_ids_and_ip_addresses_are_masked(masker: Masker, text: str, secret: str) -> None:
    assert secret not in masker.mask(text).text
