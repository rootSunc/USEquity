from .core import canonical, utc
from .errors import LakeError
from .public_workbooks import Cell, numeric

PARSER_VERSION = "public-files-v1"


FLAGS = [
    "publication_time_unverified",
    "retrieval_snapshot_not_historical_vintage",
    "source_identity_unreviewed",
]


def fail(message):
    raise LakeError("SOURCE_SCHEMA_ERROR", message)


def common(provider, evidence, observed):
    return {
        "source_id": provider,
        "evidence_ids": [evidence],
        "first_observed_at": utc(observed),
        "quality_flags": FLAGS.copy(),
    }


def value(raw):
    return numeric(Cell("n", raw))


def metadata(**values):
    return canonical({"parser_version": PARSER_VERSION, **values}).decode()
