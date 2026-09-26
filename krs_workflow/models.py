from enum import StrEnum
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class RunStatus(StrEnum):
    CREATED = "CREATED"
    IMPORTING = "IMPORTING"
    READY = "READY"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    NEEDS_INPUT = "NEEDS_INPUT"
    EXPORTING = "EXPORTING"
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_EXCEPTIONS = "COMPLETED_WITH_EXCEPTIONS"
    FAILED = "FAILED"


class RecordStatus(StrEnum):
    PENDING = "PENDING"
    FETCHING = "FETCHING"
    RETRY_WAIT = "RETRY_WAIT"
    VALIDATING = "VALIDATING"
    NEXT_SOURCE_PENDING = "NEXT_SOURCE_PENDING"
    RESOLVED = "RESOLVED"
    NEEDS_MORE_EVIDENCE = "NEEDS_MORE_EVIDENCE"
    CONFLICTING_EVIDENCE = "CONFLICTING_EVIDENCE"
    FAILED = "FAILED"


class InputStatus(StrEnum):
    VALID_UNIQUE = "VALID_UNIQUE"
    VALID_DUPLICATE = "VALID_DUPLICATE"
    INVALID_INPUT = "INVALID_INPUT"


class Verdict(StrEnum):
    MENTION_CONFIRMED = "MENTION_CONFIRMED"
    NO_MENTION_IN_CHECKED_SOURCE = "NO_MENTION_IN_CHECKED_SOURCE"
    UNDETERMINED = "UNDETERMINED"


class Completeness(StrEnum):
    COMPLETE_FOR_SELECTED_PLAN = "COMPLETE_FOR_SELECTED_PLAN"
    PARTIAL = "PARTIAL"
    UNAVAILABLE = "UNAVAILABLE"


class PeriodStatus(StrEnum):
    EXACT = "EXACT"
    YEAR_ONLY = "YEAR_ONLY"
    AMBIGUOUS = "AMBIGUOUS"
    EMPTY = "EMPTY"


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RunConfig(Model):
    registries: list[Literal["P"]] = Field(default_factory=lambda: ["P"], min_length=1, max_length=1)
    history: Literal["CURRENT_AND_FULL"] = "CURRENT_AND_FULL"
    max_attempts: int = Field(default=5, ge=1, le=5)
    request_interval: float = Field(default=1.0, ge=1.0)
    max_response_bytes: int = Field(default=50 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    connect_timeout: float = Field(default=5, gt=0, le=5)
    read_timeout: float = Field(default=30, gt=0, le=30)
    max_rss_mib: int = Field(default=1024, ge=64)
    min_free_disk_mib: int = Field(default=2048, ge=0)
    max_run_disk_mib: int = Field(gt=0)
    resume_deadline_s: float = Field(default=60, gt=0)
    session_budget: int = Field(default=1000, gt=0)


class Period(Model):
    raw: str
    start: str | None = None
    end: str | None = None
    year: int | None = None
    status: PeriodStatus


class Mention(Model):
    scope: Literal["jednostkowe", "skonsolidowane"]
    period: Period
    path: str
    entry_state: Literal["aktualny", "historyczny", "nieustalony"]
    metadata: dict = Field(default_factory=dict)


class ParsedSource(Model):
    requested_krs: str
    returned_krs: str | None = None
    kind: Literal["current", "full"]
    company: dict = Field(default_factory=dict)
    schema_id: str | None = None
    complete: bool = False
    issues: list[str] = Field(default_factory=list)
    mentions: list[Mention] = Field(default_factory=list)

    @model_validator(mode="after")
    def identity(self):
        if self.mentions and self.returned_krs != self.requested_krs:
            raise ValueError("Mentions require matching source identity")
        return self


class Assessment(Model):
    krs: str
    sources: list[str]
    company: dict
    issues: list[str]
    status: RecordStatus
    verdict: Verdict
    completeness: Completeness
    mentions: list[dict]
    next_action: "FetchAction | RetryAction | FinalAction | PauseAction | ExportAction" = Field(discriminator="kind")

    @model_validator(mode="after")
    def invariants(self):
        if self.verdict == Verdict.MENTION_CONFIRMED and not self.mentions:
            raise ValueError("Positive assessment needs mentions")
        if self.verdict == Verdict.NO_MENTION_IN_CHECKED_SOURCE:
            if self.completeness != Completeness.COMPLETE_FOR_SELECTED_PLAN or self.mentions:
                raise ValueError("Negative assessment needs complete evidence")
        if self.mentions and not self.sources:
            raise ValueError("Mentions require archived observations")
        return self


class FetchAction(Model):
    kind: Literal["FETCH_CURRENT", "FETCH_FULL"]
    krs: str = Field(pattern=r"^[0-9]{10}$")
    registry: Literal["P", "S"] = "P"


class RetryAction(Model):
    kind: Literal["RETRY_LATER"]
    krs: str = Field(pattern=r"^[0-9]{10}$")
    at: float


class FinalAction(Model):
    kind: Literal["FINALIZE_RECORD", "ESCALATE_RECORD"]
    krs: str = Field(pattern=r"^[0-9]{10}$")


class PauseAction(Model):
    kind: Literal["PAUSE_RUN"]
    at: float


class ExportAction(Model):
    kind: Literal["EXPORT_RUN"]


class SourceObservation(Model):
    request_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    krs: str = Field(pattern=r"^[0-9]{10}$")
    kind: Literal["current", "full"]
    registry: Literal["P", "S"]
    url: str
    started: float
    finished: float
    http_status: int | None = Field(default=None, ge=100, le=599)
    headers: dict[str, str]
    error: str | None
    raw_path: str | None
    sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    bytes: int = Field(ge=0)

    @model_validator(mode="after")
    def evidence(self):
        path = "OdpisAktualny" if self.kind == "current" else "OdpisPelny"
        expected = f"https://api-krs.ms.gov.pl/api/krs/{path}/{self.krs}?rejestr={self.registry}&format=json"
        if self.url != expected: raise ValueError("Observation URL disagrees with request identity")
        if (self.raw_path is None) != (self.sha256 is None): raise ValueError("Incomplete RAW reference")
        if self.raw_path is None and self.bytes != 0: raise ValueError("Bytes without RAW")
        if self.raw_path and self.raw_path != f"raw/{self.sha256[:2]}/{self.sha256}.bin":
            raise ValueError("RAW path and hash disagree")
        return self


Assessment.model_rebuild()
