"""Custom exceptions. Modules raise these; only app/api.py (Phase 2) turns them into HTTP errors."""


class BeaconError(Exception):
    """Base class for all app errors."""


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
