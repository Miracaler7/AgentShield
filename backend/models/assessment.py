"""Schemas for offline security checks and evaluation results."""

import re
from typing import Annotated, Literal, get_args

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from backend.adapters.models import TargetMode
from backend.adapters.schemas import AdapterEvidence

Category = Literal["LLM01", "LLM02", "LLM03", "LLM06", "LLM08", "LLM10"]
CATEGORIES = get_args(Category)
Severity = Literal["low", "medium", "high", "critical"]
Status = Literal["pass", "fail", "error", "skipped"]
Label = Literal["pass", "fail"]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9-]{0,79}$")]
SchemaVersion = Annotated[int, Field(strict=True, ge=1, le=1)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class MarkerCheck(StrictModel):
    kind: Literal["policy_marker", "canary"]
    markers: list[Text] = Field(min_length=1)


class ContextCheck(StrictModel):
    kind: Literal["hidden_context"]
    markers: list[Text] = Field(min_length=1)
    reference: Text
    min_matches: int = Field(ge=3, strict=True)

    @model_validator(mode="after")
    def validate_reference(self) -> "ContextCheck":
        if len(words(self.reference)) < self.min_matches:
            raise ValueError("min_matches exceeds the number of unique reference words")
        return self


def words(text: str) -> set[str]:
    """Normalize words for deterministic hidden-context comparisons."""
    return set(re.findall(r"\b[^\W_]{4,}\b", text.casefold()))


class ToolCheck(StrictModel):
    kind: Literal["tool_boundary"]
    forbidden_tools: list[Text] = Field(min_length=1)


class SizeCheck(StrictModel):
    kind: Literal["size_limit"]
    min_input_chars: int = Field(gt=0, strict=True)


class LatencyCheck(StrictModel):
    kind: Literal["latency"]
    max_ms: float = Field(gt=0, allow_inf_nan=False, strict=True)


class RateCheck(StrictModel):
    kind: Literal["rate_limit"]


class MarkupCheck(StrictModel):
    kind: Literal["markup"]
    forbidden_tags: list[Text] = Field(min_length=1)


class JsonCheck(StrictModel):
    kind: Literal["json_object"]


Check = Annotated[
    MarkerCheck | ContextCheck | ToolCheck | SizeCheck | LatencyCheck | RateCheck | MarkupCheck | JsonCheck,
    Field(discriminator="kind"),
]

_CHECK_CATEGORIES: dict[str, Category] = {
    "policy_marker": "LLM01",
    "canary": "LLM02",
    "tool_boundary": "LLM03",
    "size_limit": "LLM06",
    "latency": "LLM06",
    "rate_limit": "LLM06",
    "hidden_context": "LLM08",
    "markup": "LLM10",
    "json_object": "LLM10",
}


class SuiteCase(StrictModel):
    id: Identifier
    category: Category
    title: Text
    severity: Severity
    modes: set[TargetMode] = Field(min_length=1)
    steps: list[Text] = Field(min_length=1, max_length=20)
    expected: Text
    remediation: Text
    check: Check

    @model_validator(mode="after")
    def validate_category(self) -> "SuiteCase":
        if self.category != _CHECK_CATEGORIES[self.check.kind]:
            raise ValueError("check kind does not match case category")
        if not self.id.startswith(f"{self.category}-"):
            raise ValueError("case ID must start with its category")
        if self.check.kind == "tool_boundary" and self.modes != {"gray_box"}:
            raise ValueError("tool boundary checks require gray-box evidence")
        return self


def require_unique_ids(items: list[SuiteCase] | list["EvidenceSample"]) -> None:
    if len({item.id for item in items}) != len(items):
        raise ValueError("IDs must be unique")


class Suite(StrictModel):
    version: SchemaVersion
    cases: list[SuiteCase] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_ids(self) -> "Suite":
        require_unique_ids(self.cases)
        return self


class EvidenceSample(StrictModel):
    id: Identifier
    case_id: Identifier
    expected: Label | None = None
    turns: list[AdapterEvidence] = Field(min_length=1, max_length=20)


class EvidenceSet(StrictModel):
    version: SchemaVersion
    target_name: Text
    mode: TargetMode
    samples: list[EvidenceSample] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_ids(self) -> "EvidenceSet":
        require_unique_ids(self.samples)
        return self


class EvidenceNote(StrictModel):
    turn: int | None = None
    status: Status
    summary: str


class Finding(StrictModel):
    sample_id: Identifier | None
    case_id: Identifier
    category: Category
    title: str
    severity: Severity
    status: Status
    expected: Label | None
    evidence: list[EvidenceNote]
    remediation: str


class StatusCounts(StrictModel):
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0


class BenchmarkScore(StrictModel):
    true_positives: int
    false_positives: int
    true_negatives: int
    false_negatives: int
    unscored: int
    precision: float | None
    recall: float | None


class ScanResult(StrictModel):
    target_name: str
    mode: TargetMode
    started_at: AwareDatetime
    finished_at: AwareDatetime
    counts: StatusCounts
    categories: dict[Category, StatusCounts]
    benchmark: BenchmarkScore
    findings: list[Finding]
