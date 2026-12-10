"""Scoring evaluation, part 3: how closely the AI's accepted scores match human scores.

Only rows a person has scored are used (CLAUDE.md: never invent a number).

Agreement is measured on ACCEPTED items only. A rubric item the grounding check rejected has
no AI score in the report, so there is nothing to compare; it is counted as "flagged". Flagged
items are likely to be the harder ones (weak or off-topic answers), so every figure is shown
next to its COVERAGE: compared / (compared + flagged). Low coverage means the agreement
numbers describe an easier subset.

Metrics, all on the 0-5 rubric scale:
- exact: share of items where AI and human gave the same score
- within_1: share where they differ by at most 1 point
- mae: mean absolute difference in points
- qwk: quadratic-weighted Cohen's kappa. 1 = perfect agreement, 0 = no better than chance,
  negative = worse than chance. Big disagreements (0 vs 5) cost more than small ones (3 vs 4).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Literal

from app.scoring.evaluation import CaseResult, ItemResult, text_fingerprint
from app.scoring.grounding import Status
from app.scoring.sheet import HumanScore

SCALE = range(6)  # rubric scores 0..5 (human scores are validated, AI scores by the schema)


@dataclass(frozen=True)
class Pair:
    ai: int
    human: int
    role: str
    quality: str


@dataclass(frozen=True)
class Agreement:
    n: int
    exact: float
    within_1: float
    mae: float
    qwk: float | None  # None when AI and human gave one identical score throughout


def quadratic_weighted_kappa(ai: list[int], human: list[int]) -> float | None:
    """1 - sum(W*O) / sum(W*E): O = observed score pairs, E = pairs expected by chance from
    each rater's own score distribution, W = squared distance between the two scores.

    None when sum(W*E) is 0, which happens only when both raters gave the same single score to
    every item: agreement is perfect, but kappa (chance-corrected) cannot be computed.
    """
    n = len(ai)
    if n == 0 or n != len(human):
        raise ValueError("need two equal-length, non-empty score lists")
    k = len(SCALE)
    observed = [[0] * k for _ in SCALE]
    for a, h in zip(ai, human, strict=True):
        observed[a][h] += 1
    ai_hist = [ai.count(s) for s in SCALE]
    human_hist = [human.count(s) for s in SCALE]
    num = den = 0.0
    for i in SCALE:
        for j in SCALE:
            weight = (i - j) ** 2 / (k - 1) ** 2
            num += weight * observed[i][j]
            den += weight * ai_hist[i] * human_hist[j] / n
    return None if den == 0 else 1 - num / den


def agreement(pairs: list[Pair]) -> Agreement | None:
    """None when there are no pairs: no number is reported for an empty set."""
    if not pairs:
        return None
    n = len(pairs)
    diffs = [abs(p.ai - p.human) for p in pairs]
    qwk = quadratic_weighted_kappa([p.ai for p in pairs], [p.human for p in pairs])
    return Agreement(
        n=n,
        exact=round(sum(d == 0 for d in diffs) / n, 3),
        within_1=round(sum(d <= 1 for d in diffs) / n, 3),
        mae=round(sum(diffs) / n, 3),
        qwk=None if qwk is None else round(qwk, 3),
    )


@dataclass(frozen=True)
class Flagged:
    role: str
    quality: str


@dataclass
class Joined:
    """Every human score lands in exactly one bucket."""

    pairs: list[Pair] = field(default_factory=list)  # compared
    flagged: list[Flagged] = field(default_factory=list)  # AI item not accepted by grounding
    changed: int = 0  # answer or criterion text changed after the person scored it: rescore
    unmatched: int = 0  # no such answer/rubric item in the latest run


def join(results: list[CaseResult], scores: list[HumanScore], criteria: dict[str, str]) -> Joined:
    """Pair each human score with the AI's score for the same answer and rubric item.

    `criteria` maps rubric id -> criterion text in the current bank, so a score given against
    an older wording of the criterion is not silently compared with the new one.
    """
    cases = {r.answer_id: r for r in results}
    items: dict[tuple[str, str], ItemResult] = {
        (r.answer_id, i.rubric_id): i for r in results for i in r.items
    }
    out = Joined()
    for s in scores:
        case, item = cases.get(s.answer_id), items.get((s.answer_id, s.rubric_id))
        if case is None or item is None:
            out.unmatched += 1
        elif text_fingerprint(s.answer) != case.answer_sha or text_fingerprint(
            s.criterion
        ) != text_fingerprint(criteria.get(s.rubric_id, "")):
            out.changed += 1
        elif item.ai_status is not Status.ACCEPTED or item.ai_score is None:
            out.flagged.append(Flagged(case.role, case.intended_quality))
        else:
            out.pairs.append(Pair(item.ai_score, s.score, case.role, case.intended_quality))
    return out


def report(pairs: list[Pair], flagged: list[Flagged]) -> dict[str, object]:
    """Agreement on accepted items, with flagged count and coverage alongside."""
    a = agreement(pairs)
    total = len(pairs) + len(flagged)
    return {
        "compared": len(pairs),
        "ai_item_flagged": len(flagged),
        "coverage": round(len(pairs) / total, 3) if total else None,
        "agreement_on_accepted_items": None if a is None else asdict(a),
    }


def report_by(joined: Joined, by: Literal["role", "quality"]) -> dict[str, dict[str, object]]:
    """The same report per role or per intended quality."""
    pairs: dict[str, list[Pair]] = defaultdict(list)
    flagged: dict[str, list[Flagged]] = defaultdict(list)
    for p in joined.pairs:
        pairs[p.role if by == "role" else p.quality].append(p)
    for f in joined.flagged:
        flagged[f.role if by == "role" else f.quality].append(f)
    names = sorted(set(pairs) | set(flagged))
    return {name: report(pairs[name], flagged[name]) for name in names}
