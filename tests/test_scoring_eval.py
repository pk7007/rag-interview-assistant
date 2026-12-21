"""Scoring evaluation (Phase 3): answer set, live-path run, blind sheet, agreement metrics.

The LLM is always FakeLLMClient; masking is real (conftest)."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest

from app.config import get_settings
from app.errors import EvalDataError, LLMUnavailableError
from app.kb.schema import QuestionBank
from app.llm.client import FakeLLMClient
from app.masking import Masker
from app.retrieval.store import VectorStore
from app.scoring.agreement import (
    Pair,
    agreement,
    join,
    quadratic_weighted_kappa,
    report,
    report_by,
)
from app.scoring.evaluation import (
    AnswerCase,
    CaseResult,
    ItemResult,
    grounding_breakdown,
    load_answer_set,
    nearest_rank,
    run_case,
    summarise,
    text_fingerprint,
)
from app.scoring.grounding import Status
from app.scoring.sheet import (
    COLUMNS,
    HumanScore,
    _escape,
    _unescape,
    filled_scores,
    merge_sheet,
    read_sheet,
    write_sheet,
)
from tests.conftest import grounded_reply

# ---- answer set -------------------------------------------------------------------------------


def test_real_answer_set_is_valid_and_balanced(real_bank: QuestionBank) -> None:
    answer_set = load_answer_set(get_settings().scoring_answers_path, real_bank)
    roles = {q.id: q.role.value for q in real_bank.questions}
    by_role = Counter(roles[a.qid] for a in answer_set.answers)
    assert by_role == {"backend": 10, "data": 10, "ml": 10}
    qualities = {a.intended_quality for a in answer_set.answers}
    assert qualities == {"strong", "partial", "weak", "off_topic"}


def _write_set(tmp_path: Path, answers: list[dict[str, str]]) -> Path:
    path = tmp_path / "answers.json"
    path.write_text(json.dumps({"version": 1, "answers": answers}), encoding="utf-8")
    return path


def test_answer_set_rejects_duplicate_ids(tmp_path: Path, real_bank: QuestionBank) -> None:
    a = {"id": "ans-001", "qid": "data-sql-001", "intended_quality": "weak", "answer": "x"}
    with pytest.raises(EvalDataError, match="duplicate"):
        load_answer_set(_write_set(tmp_path, [a, a]), real_bank)


def test_answer_set_rejects_unknown_question(tmp_path: Path, real_bank: QuestionBank) -> None:
    a = {"id": "ans-001", "qid": "data-sql-999", "intended_quality": "weak", "answer": "x"}
    with pytest.raises(EvalDataError, match="not in the bank"):
        load_answer_set(_write_set(tmp_path, [a]), real_bank)


def test_missing_answer_set_is_a_clear_error(tmp_path: Path, real_bank: QuestionBank) -> None:
    with pytest.raises(EvalDataError, match="not found"):
        load_answer_set(tmp_path / "nope.json", real_bank)


# ---- one answer through the live path ---------------------------------------------------------

CASE = AnswerCase(
    id="ans-001",
    qid="data-sql-001",
    intended_quality="strong",
    answer="An INNER JOIN keeps only matching rows. A LEFT JOIN keeps all left rows.",
)


def _clock(*ticks: float) -> Callable[[], float]:
    it = iter(ticks)
    return lambda: next(it)


def _question(bank: QuestionBank, qid: str):
    return next(q for q in bank.questions if q.id == qid)


def test_run_case_uses_the_live_grading_path(
    real_bank: QuestionBank, fake_store: VectorStore, masker: Masker
) -> None:
    llm = FakeLLMClient([grounded_reply(score=4)])
    question = _question(real_bank, CASE.qid)
    result, masked = run_case(CASE, question, fake_store, masker, llm, clock=_clock(10.0, 12.5))
    assert result.role == "data"
    assert result.seconds == 2.5
    assert result.answer_sha == text_fingerprint(masked)
    assert not result.needs_human_review and not result.scoring_failed
    assert [i.rubric_id for i in result.items] == [f"data-sql-001-r{n}" for n in (1, 2, 3)]
    assert all(i.ai_status is Status.ACCEPTED and i.ai_score == 4 for i in result.items)
    assert "<candidate_answer>" in llm.calls[0]["user"]  # same prompt as the interview


def test_run_case_records_an_unreachable_model(
    real_bank: QuestionBank, fake_store: VectorStore, masker: Masker
) -> None:
    down = LLMUnavailableError("down")
    question = _question(real_bank, CASE.qid)
    result, _ = run_case(CASE, question, fake_store, masker, FakeLLMClient([down, down]))
    assert result.needs_human_review and result.scoring_failed and result.llm_unavailable
    assert {i.ai_status for i in result.items} == {Status.MISSING}


def test_run_case_invalid_replies_are_a_failure_but_not_unreachable(
    real_bank: QuestionBank, fake_store: VectorStore, masker: Masker
) -> None:
    question = _question(real_bank, CASE.qid)
    result, _ = run_case(CASE, question, fake_store, masker, FakeLLMClient(["nope", "nope"]))
    assert result.scoring_failed and not result.llm_unavailable


def test_run_case_rejects_the_wrong_question(
    real_bank: QuestionBank, fake_store: VectorStore, masker: Masker
) -> None:
    wrong = _question(real_bank, "data-sql-002")
    with pytest.raises(EvalDataError, match="not data-sql-002"):
        run_case(CASE, wrong, fake_store, masker, FakeLLMClient([]))


def _case(
    answer_id: str,
    statuses: list[Status],
    seconds: float,
    reason: str | None = None,
    failed: bool = False,
    answer: str = "text",
) -> CaseResult:
    items = tuple(
        ItemResult(rubric_id=f"{answer_id}-r{n}", ai_score=3, ai_status=s)
        for n, s in enumerate(statuses, start=1)
    )
    return CaseResult(
        answer_id=answer_id,
        qid="data-sql-001",
        role="data",
        intended_quality="partial",
        answer_sha=text_fingerprint(answer),
        attempts=2 if failed else 1,
        needs_human_review=reason is not None,
        reason=reason,
        scoring_failed=failed,
        llm_unavailable=False,
        seconds=seconds,
        items=items,
    )


def test_grounding_breakdown_separates_zero_scores_that_needed_no_quote() -> None:
    a = Status.ACCEPTED
    quoted = ItemResult(
        rubric_id="r1", ai_score=4, ai_status=a, evidence_quotes=("keeps all left rows",)
    )
    zero = ItemResult(rubric_id="r2", ai_score=0, ai_status=a)
    flagged = ItemResult(rubric_id="r3", ai_score=3, ai_status=Status.QUOTE_NOT_FOUND)
    extra = ItemResult(rubric_id="x", ai_score=2, ai_status=Status.UNKNOWN_RUBRIC_ID)
    case = _case("ans-001", [], 1.0).model_copy(update={"items": (quoted, zero, flagged, extra)})
    assert grounding_breakdown([case]) == {
        "rubric_items": 3,  # the unknown id is not one of the question's items
        "accepted_with_quotes_checked": 1,
        "accepted_score_0_no_quote_needed": 1,
        "flagged": 1,
    }


def test_summarise_counts_only_what_happened() -> None:
    a, q = Status.ACCEPTED, Status.QUOTE_NOT_FOUND
    results = [
        _case("ans-001", [a, a, q], 10.0, reason="1 rubric item(s) flagged"),
        # the extra (unknown) id is not one of the question's rubric items
        _case("ans-002", [a, a, Status.UNKNOWN_RUBRIC_ID], 20.0),
        _case("ans-003", [Status.MISSING] * 2, 0.1, reason="scoring failed", failed=True),
    ]
    s = summarise(results)
    assert s["rubric_items"] == 7
    assert s["accepted_items"] == 4
    assert s["accepted_rate"] == round(4 / 7, 3)
    assert s["answers_needing_review"] == 2
    assert s["answers_scoring_failed"] == 1
    # the failed answer's 0.1 s is left out, so a dead model cannot make scoring look fast
    timing = s["scoring_seconds_per_scored_answer"]
    assert timing == {"n": 2, "median": 15.0, "p90": 20.0, "max": 20.0, "total": 30.0}


def test_nearest_rank_percentile() -> None:
    values = [float(v) for v in range(1, 11)]
    assert nearest_rank(values, 90) == 9.0
    assert nearest_rank(values, 50) == 5.0
    assert nearest_rank([7.0], 90) == 7.0
    assert nearest_rank([float(v) for v in range(1, 31)], 90) == 27.0


# ---- the blind human score sheet --------------------------------------------------------------


def _row(answer_id: str, rubric_id: str, answer: str = "text", **human: str) -> dict[str, str]:
    row = {c: "" for c in COLUMNS} | {"answer_id": answer_id, "rubric_id": rubric_id}
    return row | {"answer": answer, "criterion": "crit"} | human


def test_sheet_is_blind() -> None:
    assert not {"ai_score", "ai_status", "intended_quality", "evidence"} & set(COLUMNS)


def test_sheet_round_trip_neutralises_formulas(tmp_path: Path) -> None:
    path = tmp_path / "h.csv"
    rows = [_row("ans-001", "r1", answer='=HYPERLINK("x")'), _row("ans-002", "r1", answer="+1")]
    write_sheet(path, rows)
    raw = path.read_text(encoding="utf-8-sig")
    assert "'=HYPERLINK" in raw and "'+1" in raw  # a spreadsheet shows text, runs nothing
    assert read_sheet(path) == rows  # and reading gives back the original text
    assert not path.with_suffix(".csv.tmp").exists()  # written via a temp file, then swapped


@pytest.mark.parametrize("value", ["=x", "'=x", "''=x", "'plain", "-1", "@a", "plain", ""])
def test_escape_round_trips_every_value(value: str) -> None:
    assert _unescape(_escape(value)) == value


def test_read_sheet_accepts_excel_bom_and_crlf(tmp_path: Path) -> None:
    path = tmp_path / "h.csv"
    header = ",".join(COLUMNS)
    line = 'ans-001,q,r1,Q?,crit,"line one\r\nline two",3,AB,'
    path.write_bytes(("﻿" + header + "\r\n" + line + "\r\n").encode("utf-8"))
    [row] = read_sheet(path)
    assert row["answer_id"] == "ans-001" and row["human_score"] == "3"
    # Excel's CRLF inside the answer does not make the score look stale
    assert text_fingerprint(row["answer"]) == text_fingerprint("line one\nline two")


def test_read_sheet_missing_file_is_empty(tmp_path: Path) -> None:
    assert read_sheet(tmp_path / "none.csv") == []


def test_read_sheet_rejects_missing_columns(tmp_path: Path) -> None:
    path = tmp_path / "h.csv"
    path.write_text("answer_id;rubric_id\nans-001;r1\n", encoding="utf-8")
    with pytest.raises(EvalDataError, match="semicolons"):
        read_sheet(path)


def test_read_sheet_rejects_duplicate_rows(tmp_path: Path) -> None:
    path = tmp_path / "h.csv"
    write_sheet(path, [_row("ans-001", "r1", human_score="2"), _row("ans-001", "r1")])
    with pytest.raises(EvalDataError, match="two rows"):
        read_sheet(path)


def test_merge_never_loses_or_changes_human_work() -> None:
    existing = [
        _row("ans-001", "r1", answer="old", human_score="4", scorer="AB"),  # scored
        _row("ans-001", "r2", answer="old", notes="look again"),  # not scored, has a note
        _row("ans-009", "r1", answer="gone", human_score="2"),  # scored, no longer generated
    ]
    new = [_row("ans-001", "r1", answer="new"), _row("ans-001", "r2", answer="new")]
    merged = merge_sheet(new, existing)
    assert merged[0] == existing[0]  # kept as-is, text included
    assert merged[1]["answer"] == "new" and merged[1]["notes"] == "look again"
    assert merged[2] == existing[2]  # appended, never dropped
    assert len(merged) == 3


def test_filled_scores_reads_only_human_rows() -> None:
    rows = [_row("ans-001", "r1", human_score=" 4 "), _row("ans-001", "r2")]
    assert filled_scores(rows) == [HumanScore("ans-001", "r1", "text", "crit", 4)]


@pytest.mark.parametrize("bad", ["6", "-1", "4.5", "four", "²"])
def test_filled_scores_rejects_invalid_scores(bad: str) -> None:
    with pytest.raises(EvalDataError, match="answer ans-001, rubric item r1"):
        filled_scores([_row("ans-001", "r1", human_score=bad)])


# ---- agreement --------------------------------------------------------------------------------


def test_kappa_perfect_and_opposite() -> None:
    assert quadratic_weighted_kappa([0, 1, 2, 3, 4, 5], [0, 1, 2, 3, 4, 5]) == 1.0
    # worked by hand: sum(W*O) = 2, sum(W*E) = 1, so kappa = 1 - 2/1 = -1
    assert quadratic_weighted_kappa([0, 5], [5, 0]) == -1.0


def test_kappa_undefined_only_when_both_give_one_same_score() -> None:
    assert quadratic_weighted_kappa([3, 3, 3], [3, 3, 3]) is None
    assert quadratic_weighted_kappa([3, 3], [3, 4]) == 0.0  # one constant rater: chance level


def test_kappa_rejects_bad_input() -> None:
    with pytest.raises(ValueError):
        quadratic_weighted_kappa([], [])
    with pytest.raises(ValueError):
        quadratic_weighted_kappa([1, 2], [1])


def test_agreement_metrics_by_hand() -> None:
    pairs = [Pair(3, 3, "data", "strong"), Pair(4, 2, "data", "weak"), Pair(2, 2, "ml", "weak")]
    a = agreement(pairs)
    assert a is not None
    assert (a.n, a.exact, a.within_1, a.mae) == (3, 0.667, 0.667, 0.667)


def test_agreement_reports_nothing_without_human_scores() -> None:
    assert agreement([]) is None
    assert report([], [])["agreement_on_accepted_items"] is None


CRITERIA = {"ans-001-r1": "crit", "ans-001-r2": "crit"}


def test_join_puts_every_human_score_in_one_bucket() -> None:
    a, q = Status.ACCEPTED, Status.QUOTE_NOT_FOUND
    case = _case("ans-001", [a, q], 1.0, answer="text")
    scores = [
        HumanScore("ans-001", "ans-001-r1", "text", "crit", 3),  # compared
        HumanScore("ans-001", "ans-001-r2", "text", "crit", 1),  # AI item flagged
        HumanScore("ans-001", "ans-001-r1", "edited", "crit", 3),  # answer changed
        HumanScore("ans-001", "ans-001-r1", "text", "old wording", 3),  # criterion changed
        HumanScore("ans-404", "ans-404-r1", "text", "crit", 3),  # not in the run
    ]
    j = join([case], scores, CRITERIA)
    assert j.pairs == [Pair(3, 3, "data", "partial")]
    assert (len(j.flagged), j.changed, j.unmatched) == (1, 2, 1)


def test_report_shows_coverage_next_to_agreement() -> None:
    a, q = Status.ACCEPTED, Status.NO_EVIDENCE
    case = _case("ans-001", [a, q], 1.0)
    scores = [
        HumanScore("ans-001", "ans-001-r1", "text", "crit", 3),
        HumanScore("ans-001", "ans-001-r2", "text", "crit", 0),
    ]
    j = join([case], scores, CRITERIA)
    r = report(j.pairs, j.flagged)
    assert (r["compared"], r["ai_item_flagged"], r["coverage"]) == (1, 1, 0.5)
    by_quality = report_by(j, "quality")
    assert by_quality["partial"]["coverage"] == 0.5


def test_prompt_version_tracks_both_templates(monkeypatch: pytest.MonkeyPatch) -> None:
    from string import Template

    from app import prompts

    templates = {"score_system": "rules", "score_user": "question"}
    monkeypatch.setattr(prompts, "load_prompt", lambda name: Template(templates[name]))
    original = prompts.scoring_prompt_sha256()
    assert original == prompts.scoring_prompt_sha256()
    for name in templates:
        templates[name] += "!"
        assert prompts.scoring_prompt_sha256() != original
        templates[name] = templates[name][:-1]
