"""Custom exceptions. Modules raise these; only app/api.py turns them into HTTP errors."""


class BeaconError(Exception):
    """Base class for all app errors."""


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
    """A panel-only endpoint was called without the right panel token."""


class InvalidHumanScoreError(BeaconError):
    """A human score names a rubric item that this session's answered questions do not have."""
