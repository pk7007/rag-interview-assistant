"""Candidate portal: open positions and their details. No sign-in; nothing personal here.

Kept apart from app/api.py so each file stays small. Errors raised here (JobNotFoundError)
are still turned into HTTP errors by the handler in app/api.py.
"""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.config import get_settings
from app.jobs import Job, JobBoard, PrepTopic, load_jobs, prep_topics
from app.kb.loader import load_bank
from app.kb.schema import QuestionBank


def get_jobs() -> JobBoard:
    return load_jobs(get_settings().jobs_path)


@lru_cache(maxsize=1)
def get_bank() -> QuestionBank:
    """The question bank, read once (it only changes with `make ingest` and a restart)."""
    return load_bank(get_settings().bank_path)


JobsDep = Annotated[JobBoard, Depends(get_jobs)]


class JobDetailOut(BaseModel):
    job: Job
    prep_topics: list[PrepTopic]


router = APIRouter(prefix="/jobs", tags=["candidate portal"])


def today() -> date:
    """Today's date (a dependency, so tests can fix it)."""
    return date.today()


TodayDep = Annotated[date, Depends(today)]


@router.get("")
def list_jobs(jobs: JobsDep, on: TodayDep) -> list[Job]:
    """Positions still taking applications, newest first."""
    return jobs.open_jobs(on)


@router.get("/{req_id}")
def job_detail(
    req_id: str, jobs: JobsDep, bank: Annotated[QuestionBank, Depends(get_bank)]
) -> JobDetailOut:
    """One position's description plus topics to revise (from the question bank, no AI)."""
    job = jobs.get(req_id)
    return JobDetailOut(job=job, prep_topics=prep_topics(bank, job.role))
