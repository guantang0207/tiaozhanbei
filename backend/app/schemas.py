from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class RegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("用户名不能为空")
        return normalized

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().casefold()
        if normalized.count("@") != 1 or normalized.startswith("@") or normalized.endswith("@"):
            raise ValueError("邮箱格式不正确")
        return normalized


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().casefold()


class CourseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=20)
    goal: str = Field(min_length=1, max_length=200)

    @field_validator("name", "goal")
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("内容不能为空")
        return normalized


class AnswerSubmit(BaseModel):
    questionId: str
    answer: str | None = None
    action: Literal["submit", "view_answer"] = "submit"
    usedHint: bool = False
    clientAttemptId: str | None = Field(default=None, min_length=8, max_length=100)


class SimpleAnswer(BaseModel):
    answer: str | None = None
    action: Literal["submit", "view_answer"] = "submit"
    usedHint: bool = False
    courseId: str | None = None
    clientAttemptId: str | None = Field(default=None, min_length=8, max_length=100)


class StudyTimeReport(BaseModel):
    courseId: str
    seconds: int = Field(gt=0, le=24 * 60 * 60)
    clientAttemptId: str | None = Field(default=None, min_length=8, max_length=100)


class GenerateQuestionsRequest(BaseModel):
    courseId: str
    chapter: str | None = None
    knowledgePoints: list[str] = Field(default_factory=list)


class AlgorithmJobRequest(BaseModel):
    courseId: str | None = None
    questionId: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class JobResponse(BaseModel):
    id: str
    kind: Literal["knowledge_extraction", "practice_planning", "variant_generation"]
    status: Literal["pending", "running", "completed", "failed"]
    stage: str
    progress: int = Field(ge=0, le=100)
    attempts: int = Field(ge=0)
    result: dict[str, Any] | list[Any] | None = None
    error: str | None = None
    errorCode: int | None = None
    retryAt: datetime | None = None
