"""Custom exceptions. Modules raise these; only app/api.py turns them into HTTP errors."""


class BeaconError(Exception):
    """Base class for all app errors."""


class SearchLimitError(BeaconError):
    """The panelist exhausted the rolling search budget."""


class ApplicationLimitError(BeaconError):
    """The server accepted its rolling limit of applications for this minute."""


class ReviewConflictError(BeaconError):
    """Review data changed or this answer is not eligible for another attempt."""


class ScoringUnavailableError(BeaconError):
    """The scoring queue could not take a retry; a person scores the answer instead."""


class ApplicationConflictError(BeaconError):
    """The application changed after its initial submission."""


# ---- knowledge base / retrieval ---------------------------------------------------------


class BankValidationError(BeaconError):
    """The question bank file is missing, not valid JSON, or breaks the schema."""


class IndexNotBuiltError(BeaconError):
    """The vector store is empty or missing. Run `make ingest`."""


class EmbedderMismatchError(BeaconError):
    """The store was built with a different embedding model than the one in use."""


class GoldenSetError(BeaconError):
    """The retrieval golden set is missing, not valid JSON, or breaks the schema."""


class StaleIndexError(BeaconError):
    """The store was built from a different version of the question bank."""


class UnknownQuestionError(BeaconError):
    """A question id was requested that is not in the store."""


# ---- interview flow ---------------------------------------------------------------------


class MaskingError(BeaconError):
    """PII masking failed. Fail closed: the text must not go any further."""


class LLMUnavailableError(BeaconError):
    """The LLM could not be reached or returned an error."""


class SessionNotFoundError(BeaconError):
    """No interview session with that id."""


class InterviewCompleteError(BeaconError):
    """The session has already asked all its questions."""


class AnswerMismatchError(BeaconError):
    """The answer does not belong to the question currently open in this session."""


class ReportDataError(BeaconError):
    """Stored scoring data for a turn could not be read back (corrupted row)."""


class ConfigError(BeaconError):
    """A setting is unsafe or invalid (e.g. a remote LLM host without opt-in)."""


class PanelAuthError(BeaconError):
    """A panel-only endpoint was called without a valid, unexpired sign-in."""


class LoginFailedError(BeaconError):
    """Wrong username or password. The message never says which of the two was wrong."""


class AccountLockedError(BeaconError):
    """Too many wrong passwords in a row; the account is locked for a while."""


class PanelistError(BeaconError):
    """A panelist account could not be created or changed (e.g. username taken)."""


class OutdatedDatabaseError(BeaconError):
    """The local database was created by an older version and lacks a needed column."""


class JobNotFoundError(BeaconError):
    """No open position with that requisition id."""


class JobClosedError(BeaconError):
    """The position's apply-before date has passed."""


class InvalidHumanScoreError(BeaconError):
    """A human score names a rubric item that this session's answered questions do not have."""


class CvTooLargeError(BeaconError):
    """The uploaded CV is bigger than the size limit."""


class CvTypeError(BeaconError):
    """The uploaded CV is empty, or is not really a PDF or a Word (.docx) file."""


class CvNotFoundError(BeaconError):
    """This session has no CV on file."""


class CvIntegrityError(BeaconError):
    """The stored CV file no longer matches the size and SHA-256 recorded at upload."""


# ---- evaluation -------------------------------------------------------------------------


class EvalDataError(BeaconError):
    """An evaluation input (answer set, human score sheet, run results) is missing or invalid."""
