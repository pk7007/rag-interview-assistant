"""Retrieve supporting passages within each application. No candidate scoring or ranking."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from pydantic import BaseModel

from app.retrieval.embedder import Embedder
from app.retrieval.hybrid import Reranker, hybrid_rank, tokenize

# Conservative vocabulary for literal CV mentions. Never infer competence from a mention.
_TERMS = [
    "Python",
    "SQL",
    "Java",
    "JavaScript",
    "TypeScript",
    "React",
    "Angular",
    "Go",
    "Rust",
    "C++",
    "C#",
    "F#",
    ".NET",
    "Kotlin",
    "Scala",
    "PostgreSQL",
    "MySQL",
    "MongoDB",
    "Redis",
    "Kafka",
    "Spark",
    "Airflow",
    "Hadoop",
    "Snowflake",
    "Docker",
    "Kubernetes",
    "AWS",
    "Azure",
    "GCP",
    "Terraform",
    "Linux",
    "Git",
    "REST",
    "GraphQL",
    "Django",
    "FastAPI",
    "Flask",
    "Pandas",
    "NumPy",
    "TensorFlow",
    "PyTorch",
    "ML",
    "NLP",
    "ETL",
    "SQLAlchemy",
    "Elasticsearch",
    "Jenkins",
    "Tableau",
]
_PLACEHOLDER = re.compile(r"<[A-Z_]+_\d+>")


def remove_placeholders(text: str) -> str:
    return " ".join(_PLACEHOLDER.sub(" ", text).split())


# Also ordinary English words ("go through", "the rest", "react quickly"): these count only when
# written exactly as the technology is, so prose does not earn a skill badge.
_EXACT_CASE = frozenset({"Go", "REST", "React", "Rust", "Spark", "Flask", "Git"})


def skills_in(text: str) -> list[str]:
    words = set(tokenize(text))
    exact = set(re.findall(r"\w+", text))
    return [
        term for term in _TERMS if (term in exact if term in _EXACT_CASE else term.lower() in words)
    ]


class Evidence(BaseModel):
    requirement: str
    source: str
    quote: str


@dataclass(frozen=True)
class Passage:
    session_id: str
    source: str
    quote: str


def passages(session_id: str, source: str, masked: str) -> list[Passage]:
    """Split only masked text. Keep CV line numbers and question numbers for review."""
    result = []
    for line_no, line in enumerate(masked.splitlines(), 1):
        label = f"CV line {line_no}" if source == "CV" else source
        line = line.strip()
        while line:
            end = len(line)
            if end > 360:
                end = line.rfind(" ", 180, 360)
                if end < 0:
                    end = 360
            quote, line = line[:end].strip(), line[end:].strip()
            if tokenize(remove_placeholders(quote)):
                result.append(Passage(session_id, label, quote))
    return result


def match_passages(
    requirements: list[str],
    items: list[Passage],
    embedder: Embedder,
    reranker: Reranker,
) -> dict[str, list[Evidence]]:
    """Batch embedding and reranking. Select one excerpt per source type per requirement.

    Never compare a person's results to other people. Keyword statistics are local to one
    application and one source type. Vectors and excerpts are request-local.
    """
    matches: dict[str, list[Evidence]] = defaultdict(list)
    if not items or not requirements:
        return matches
    groups: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    for i, item in enumerate(items):
        group = item.session_id, item.source.split()[0]
        groups[group][str(i)] = remove_placeholders(item.quote)
    texts = [remove_placeholders(p.quote) for p in items]
    vectors = embedder.embed([*requirements, *texts])
    n = len(requirements)
    similarity = vectors[:n] @ vectors[n:].T
    for row, query in enumerate(requirements):
        terms = set(tokenize(query))
        candidates = []
        for corpus in groups.values():
            ids = sorted(corpus, key=lambda key: -similarity[row, int(key)])
            top = hybrid_rank(query, corpus, ids)[:3]
            candidates.append([int(key) for key in top])
        ids_to_score = [i for group_ids in candidates for i in group_ids]
        scores = dict(
            zip(ids_to_score, reranker.score(query, [texts[i] for i in ids_to_score]), strict=True)
        )
        for group_ids in candidates:
            for i in sorted(group_ids, key=lambda idx: -scores[idx]):
                overlap = terms.intersection(tokenize(texts[i]))
                # The answer reranker can give a negative logit even to strong CV
                # paraphrases. Require stronger semantic support without shared words.
                lexical = bool(terms) and len(overlap) * 2 >= len(terms)
                if len(terms) == 2 and len(overlap) == 1:
                    lexical = similarity[row, i] >= 0.35
                semantic = len(terms) >= 2 and similarity[row, i] >= (0.40 if overlap else 0.46)
                if scores[i] <= 0 and not lexical and not semantic:
                    continue
                item = items[i]
                matches[item.session_id].append(
                    Evidence(requirement=query, source=item.source, quote=item.quote)
                )
                break
    return matches
