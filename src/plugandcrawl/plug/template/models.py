from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Base(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TemplateInfo(Base):
    name: str
    description: str | None = None
    version: str | None = None
    updated_at: date | None = None
    example_urls: list[str] = Field(default_factory=list)  # used only by `plugandcrawl test`


class SetupAction(Base):
    action: str
    kwargs: dict[str, Any] = Field(default_factory=dict)


class FieldOptions(Base):
    nth: int = 0
    multiple: bool = False
    flat: bool = False
    add_index: bool = True
    add_source: bool | None = None
    required: bool = False
    default: Any = None

    @model_validator(mode="after")
    def flat_default_multiple(self):
        if self.flat and not self.multiple:
            raise ValueError("'flat' and 'multiple' must both be True or both be False")
        return self

    @model_validator(mode="after")
    def check_nth(self):
        nth = self.nth
        if nth < 0:
            raise ValueError("'nth' must greater or equal to 0")
        if self.multiple and nth != 0:
            raise ValueError("Multiple selection requires 'nth' to be 0")
        return self

    @model_validator(mode="after")
    def required_xor_default(self):
        if self.required and self.default is not None:
            raise ValueError("'required' and 'default' are mutually exclusive")
        return self


class FieldFindCss(Base):
    by: Literal["css"]
    css: str = ""
    frame: str | None = None  # selector of the iframe containing the element

    @model_validator(mode="after")
    def frame_needs_selector(self):
        if self.frame and not self.css:
            raise ValueError("'frame' requires a 'css' or 'xpath' selector")
        return self


class FieldFindXPath(Base):
    by: Literal["xpath"]
    xpath: str
    frame: str | None = None  # selector of the iframe containing the element


def infer_find_by(d: dict[str, Any]) -> str:
    if d.get("by") is not None:
        return d["by"]
    elif "css" in d:
        return "css"
    elif "xpath" in d:
        return "xpath"
    else:
        raise ValueError("Cannot infer 'by' from find definition")


FieldFind = Annotated[FieldFindCss | FieldFindXPath, Field(discriminator="by")]


class FieldReadText(Base):
    kind: Literal["text"]


class FieldReadHtml(Base):
    kind: Literal["html"]


class FieldReadAttribute(Base):
    kind: Literal["attribute"]
    attribute: str


class FieldReadConstant(Base):
    kind: Literal["constant"]
    value: Any


class FieldReadFields(Base):
    kind: Literal["fields"]
    fields: list[TemplateField]

    @field_validator("fields")
    @classmethod
    def unique_names(cls, v):
        return _check_unique(v)


def infer_read_kind(d: dict[str, Any]) -> str:
    if d.get("kind") is not None:
        return d["kind"]
    elif "fields" in d:
        return "fields"
    elif "value" in d:
        return "constant"
    elif "attribute" in d:
        return "attribute"
    else:
        raise ValueError("Cannot infer 'kind' from read definition")


FieldRead = Annotated[
    FieldReadText | FieldReadHtml | FieldReadAttribute | FieldReadConstant | FieldReadFields,
    Field(discriminator="kind"),
]


class FieldParseStep(Base):
    """Call of a parser's function: `<name>(value, *args, **kwargs)`"""
    name: str
    args: list[Any] = Field(default_factory=list)
    kwargs: dict[str, Any] = Field(default_factory=dict)


def expand_parse_steps(value: Any) -> list[FieldParseStep]:
    """
    Steps from the short form used in templates:
    `to_float`, `{to_date: "%d.%m.%Y"}`, `{currency: {code: EUR}}` or a list of them.
    A mapping is passed as named arguments, any other value as the first argument.
    """
    if value is None:
        return []

    steps = []
    for item in value if isinstance(value, list) else [value]:
        if isinstance(item, FieldParseStep):
            steps.append(item)
            continue
        if isinstance(item, str):
            item = {item: None}
        if not isinstance(item, dict) or len(item) != 1 or not isinstance(next(iter(item)), str):
            raise ValueError(f"'parse' step must be a function's name or a single 'name: arguments' pair, got {item!r}")

        [(name, arguments)] = item.items()
        if arguments is None:
            steps.append(FieldParseStep(name=name))
        elif isinstance(arguments, dict):
            steps.append(FieldParseStep(name=name, kwargs=arguments))
        else:
            steps.append(FieldParseStep(name=name, args=[arguments]))
    return steps


class TemplateField(Base):
    name: str
    options: FieldOptions = Field(default_factory=FieldOptions)
    find: FieldFind | None = None
    read: FieldRead
    parse: list[FieldParseStep] = Field(default_factory=list)  # parser's functions, used one after another

    @model_validator(mode="before")
    @classmethod
    def infer_read_kind_and_find_by(cls, value):
        if not isinstance(value, dict):
            return value

        data = dict(value)

        read = data.get("read")
        if isinstance(read, dict):
            read = dict(read)
            read["kind"] = infer_read_kind(read)
            data["read"] = read

        find = data.get("find")
        if isinstance(find, dict):
            find = dict(find)
            find["by"] = infer_find_by(find)
            data["find"] = find

        return data

    @field_validator("parse", mode="before")
    @classmethod
    def expand_parse(cls, v):
        return expand_parse_steps(v)

    @field_validator("options", mode="before")
    @classmethod
    def none_to_default(cls, v):
        return FieldOptions() if v is None else v

    @model_validator(mode="after")
    def flat_only_nested(self):
        if self.options.flat and not isinstance(self.read, FieldReadFields):
            raise ValueError("'flat' is only supported for nested 'fields'")
        return self

    @model_validator(mode="after")
    def parse_only_values(self):
        if self.parse and isinstance(self.read, FieldReadFields):
            raise ValueError("'parse' is not supported for nested 'fields', use it inside them")
        return self


def iter_fields(fields: list[TemplateField]) -> Iterator[TemplateField]:
    """All fields, including the nested ones."""
    for field in fields:
        yield field
        if isinstance(field.read, FieldReadFields):
            yield from iter_fields(field.read.fields)


def _check_unique(fields):
    names = [f.name for f in fields]
    dupes = {n for n in names if names.count(n) > 1}
    if dupes:
        raise ValueError(f"duplicate field names: {sorted(dupes)}")
    return fields


class Template(Base):
    info: TemplateInfo
    setup: list[SetupAction] = []
    fields: list[TemplateField] = []

    @field_validator("fields")
    @classmethod
    def root_fields_need_selector(cls, v):
        # nested fields may omit `find` (= the parent element), root ones have no parent
        for field in v:
            if isinstance(field.read, FieldReadConstant):
                continue
            if field.find is None or (isinstance(field.find, FieldFindCss) and not field.find.css):
                raise ValueError(f"root field '{field.name}' requires a 'find' selector")
        return v

    @field_validator("setup", "fields", mode="before")
    @classmethod
    def none_to_empty_list(cls, v):
        return [] if v is None else v

    @field_validator("fields")
    @classmethod
    def unique_names(cls, v):
        return _check_unique(v)