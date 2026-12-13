from typing import Annotated

from pydantic import AwareDatetime, Field, StringConstraints, model_validator

from app.modules.questions.schemas import Difficulty, Identifier, Input, Tags, Text

Topic = Annotated[str, StringConstraints(strip_whitespace=True, max_length=128)]


class Classification(Input):
    topic: Topic | None
    difficulty: Difficulty


class Batch(Classification):
    tags: Tags = Field(default_factory=list)


class Content(Input):
    prompt: str = Field(min_length=1, max_length=2000, pattern=r"\S")
    reference_answer: Text | None = None


class Manual(Batch, Content):
    subject_id: Identifier


class Edit(Classification):
    expected_updated_at: AwareDatetime


class Selection(Content):
    seq: Identifier


class Confirm(Batch):
    preview_token: str = Field(min_length=32, max_length=128)
    rows: list[Selection] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def check_selection(self):
        if len({row.seq for row in self.rows}) != len(self.rows):
            raise ValueError("不能重复选择同一题")
        if sum(len(row.prompt) + len(row.reference_answer or "") for row in self.rows) > 2_000_000:
            raise ValueError("请分批提交")
        return self
