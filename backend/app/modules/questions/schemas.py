from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StringConstraints

QuestionType = Literal["single", "multiple", "judgment", "short_answer"]
Difficulty = Literal["easy", "medium", "hard"]
QuestionStatus = Literal["draft", "published", "unpublished"]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=15000)]
RequiredText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=15000)
]
Source = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Tags = Annotated[list[Tag], Field(max_length=40)]
Identifier = Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Option(Input):
    option_order: int = Field(strict=True, ge=1, le=6)
    content: RequiredText
    is_correct: StrictBool


class QuestionInput(Input):
    stage_id: Identifier
    question_type: QuestionType
    difficulty: Difficulty
    prompt: RequiredText
    explanation: Text | None = None
    reference_source: Source | None = None
    reference_answer: Text | None = None
    tags: Tags | None = None
    options: list[Option] = Field(default_factory=list, max_length=6)


class QuestionEdit(Input):
    difficulty: Difficulty | None = None
    prompt: RequiredText | None = None
    explanation: Text | None = None
    reference_source: Source | None = None
    reference_answer: Text | None = None
    tags: Tags | None = None
    options: list[Option] | None = Field(default=None, max_length=6)
    expected_updated_at: AwareDatetime | None = None


class ImportConfirm(Input):
    preview_token: str = Field(min_length=32, max_length=128)
