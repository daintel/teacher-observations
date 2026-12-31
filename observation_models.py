from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


Language = Literal["RU", "KZ", "EN"]
ObjectIdString = Annotated[str, Field(pattern=r"^[0-9a-fA-F]{24}$")]
Score = Annotated[int, Field(strict=True, ge=0, le=3)]
StudentCount = Annotated[int, Field(strict=True, ge=0)]
ClockTime = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
ScoreCode = Literal[
    "P1", "P2", "P3", "P4", "P5", "M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8", "E1", "E2", "E3"
]
Activity = Literal[
    "individual", "pair", "group", "discussion", "case", "practical_lab", "presentation", "research", "reflection", "other"
]
PracticeElement = Literal[
    "real_cases", "prof_tools", "practical_tasks", "industry_standards", "research_question", "data_analysis", "evidence_reasoning"
]


def normalize_choice_values(value):
    """Drop blank legacy checkbox entries while preserving every real choice."""
    if value is None or not isinstance(value, list):
        return value
    return [item.strip() if isinstance(item, str) else item for item in value
            if not isinstance(item, str) or item.strip()]


def normalize_observation_choices(document: dict) -> dict:
    normalized = dict(document)
    for field in ("activities", "practiceElements"):
        if field in normalized:
            normalized[field] = normalize_choice_values(normalized[field])
    return normalized


class Students(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enrolled: StudentCount | None = None
    present: StudentCount | None = None


class LessonTime(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: ClockTime | None = None
    end: ClockTime | None = None


class ObservationFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observationDate: date | None = None
    discipline: str | None = None
    group: str | None = None
    lessonTopic: str | None = None
    students: Students | None = None
    lessonType: Literal["lecture", "practical", "laboratory"] | None = None
    room: str | None = None
    lessonTime: LessonTime | None = None
    purpose: str | None = None
    visitType: Literal["scheduled", "follow_up", "after_comments", "other"] | None = None
    visitTypeOther: str | None = None
    scores: dict[ScoreCode, Score | None] | None = None
    engagement: Literal["low", "moderate", "active", "high"] | None = None
    activities: list[Activity] | None = None
    activitiesOther: str | None = None
    practiceElements: list[PracticeElement] | None = None
    strengths: Annotated[list[str], Field(max_length=3)] | None = None
    recommendations: Annotated[list[str], Field(max_length=3)] | None = None
    conclusion: Literal["C1", "C2", "C3", "C4"] | None = None

    @field_validator("activities", "practiceElements", mode="before")
    @classmethod
    def remove_blank_choices(cls, value):
        return normalize_choice_values(value)


class ObservationCreate(ObservationFields):
    observerId: ObjectIdString
    observedTeacherId: ObjectIdString
    academicPeriodId: ObjectIdString
    templateId: ObjectIdString
    language: Language = "RU"


class ObservationUpdate(ObservationFields):
    observedTeacherId: ObjectIdString | None = None
    language: Language | None = None


class WorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actorId: ObjectIdString
    comment: Annotated[str, Field(max_length=2000)] | None = None


class SigningTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actorId: ObjectIdString


class SigningInspectionRequest(SigningTestRequest):
    cmsBase64: Annotated[str, Field(min_length=64, max_length=8_000_000)]


class CmsFileInspectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cmsBase64: Annotated[str, Field(min_length=64, max_length=8_000_000)]
    expectedSha256: Annotated[str, Field(pattern=r"^[0-9a-fA-F]{64}$")] | None = None
