from typing import Literal
from uuid import UUID

from typing import Annotated
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, StringConstraints, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RecipeScope(StrictModel):
    family_id: UUID
    member_id: UUID


class Ingredient(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    quantity: str | None = Field(default=None, max_length=80)
    unit: str | None = Field(default=None, max_length=40)


Instruction = Annotated[str, StringConstraints(min_length=1, max_length=4_000)]
Category = Annotated[str, StringConstraints(min_length=1, max_length=100)]


class RecipeCreate(StrictModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2_000)
    ingredients: list[Ingredient] = Field(min_length=1, max_length=100)
    instructions: list[Instruction] = Field(min_length=1, max_length=100)
    prep_minutes: int | None = Field(default=None, ge=0, le=1_440)
    cook_minutes: int | None = Field(default=None, ge=0, le=1_440)
    categories: list[Category] = Field(default_factory=list, max_length=50)
    visibility: Literal["private", "family"]
    source_url: AnyHttpUrl | None = None
    attribution: str | None = Field(default=None, max_length=2_000)


class RecipeUpdate(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2_000)
    ingredients: list[Ingredient] | None = Field(default=None, min_length=1, max_length=100)
    instructions: list[Instruction] | None = Field(default=None, min_length=1, max_length=100)
    prep_minutes: int | None = Field(default=None, ge=0, le=1_440)
    cook_minutes: int | None = Field(default=None, ge=0, le=1_440)
    categories: list[Category] | None = Field(default=None, max_length=50)
    visibility: Literal["private", "family"] | None = None
    source_url: AnyHttpUrl | None = None
    attribution: str | None = Field(default=None, max_length=2_000)

    @model_validator(mode="after")
    def reject_null_required_fields(self):
        for field in ("title", "ingredients", "instructions", "visibility"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class RecipeOut(StrictModel):
    recipe_id: int
    version: int
    visibility: Literal["private", "family"]
    canonical_url: str
    title: str
    description: str | None = None
    ingredients: list[Ingredient]
    instructions: list[str]
    prep_minutes: int | None = None
    cook_minutes: int | None = None
    categories: list[str]
    source_url: AnyHttpUrl | None = None
    attribution: str | None = None


class RecipeListOut(StrictModel):
    items: list[RecipeOut]
    next_cursor: str | None = None
