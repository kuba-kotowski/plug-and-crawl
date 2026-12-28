import inspect
import json
import re
from collections.abc import Callable, Sequence
from datetime import date, datetime
from typing import Any

from .checks import check_arguments
from .template import FieldParseStep

_FALSE_STRINGS = {"", "0", "false", "no", "none", "null"}

# The first number in the text, a currency symbol may stand after the minus: -$5
_NUMBER = re.compile(r"""
    (?P<sign>(?<![\w.,)])[-−](?=[^\w\s]?\d|\.\d))?  # not a range or a code: 10-20, SKU-5
    [^\w\s.,]?
    (?P<number>
        \d{1,3}(?:[ \u00a0\u202f\u2009'’]\d{3})+(?!\d)(?:[.,]\d+)?  # 1 299,99
        | \d+(?:[.,]\d+)*                                           # 1,299.99
        | (?<![\w.,])\.\d+                                          # .5
    )
""", re.VERBOSE)


def _find_number(text: str, decimal: str | None = None) -> str | None:
    """
    The first number in the text, written as `-1299.99`. None if there isn't any or its separators make no sense.
    Without `decimal` a single separator followed by three digits separates thousands: 1,299 is 1299, but 0,125 is 0.125.
    """
    if decimal not in (None, ".", ","):
        raise ValueError(f"'decimal' must be '.' or ',', got '{decimal}'")
    match = _NUMBER.search(text)
    if not match:
        return None

    number = re.sub(r"[^\d.,]", "", match["number"])
    spaced = number != re.sub(r"[^\d.,]", " ", match["number"])  # thousands are already separated by spaces
    if decimal is None:
        separators = re.findall(r"[.,]", number)
        if len(set(separators)) == 2:
            decimal = separators[-1]
        elif len(separators) == 1 and (spaced or not re.fullmatch(r"[1-9]\d{0,2}[.,]\d{3}", number)):
            decimal = separators[0]

    whole, _, fraction = number.partition(decimal) if decimal else (number, "", "")
    if re.search(r"[.,]", fraction):
        return None
    if re.search(r"[.,]", whole):
        if spaced or not re.fullmatch(r"\d{1,3}(?:[.,]\d{2,3})*[.,]\d{3}", whole):  # 2 digits: 1,00,000 in India
            return None
        whole = re.sub(r"[.,]", "", whole)
    return f"{'-' if match['sign'] else ''}{whole or '0'}.{fraction or '0'}"


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class DefaultParser:
    """
    Every method is a function available as `parse` in the template, under the same name:
    `parse: to_float` calls `to_float(value)`, `parse: {to_date: "%d.%m.%Y"}` calls `to_date(value, "%d.%m.%Y")`.
    Add own methods (sync or async) in a subclass. They get a single value, never None.
    Methods starting with `_` are private, templates can't use them.
    One parser is shared by all pipelines and urls, so it shouldn't keep any state between calls.
    """

    def to_str(self, v: Any) -> str:
        return str(v).strip()

    def to_int(self, v: Any, decimal: str | None = None) -> int | None:
        """The first number in the text without its fraction, see `to_float`"""
        if _is_number(v):
            return int(v)
        number = _find_number(str(v), decimal)
        return int(number.partition(".")[0]) if number else None

    def to_float(self, v: Any, decimal: str | None = None) -> float | None:
        """
        The first number in the text: 1,299.99 / 1.299,99 / 1 299,99 / -5
        1,299 and 1.299 are read as 1299, use `decimal` ("." or ",") if the site writes fractions this way.
        """
        if _is_number(v):
            return float(v)
        number = _find_number(str(v), decimal)
        return float(number) if number else None

    def to_bool(self, v: Any) -> bool:
        if isinstance(v, str):
            return v.strip().lower() not in _FALSE_STRINGS
        return bool(v)

    def to_date(self, v: Any, formats: str | Sequence[str] = ('%Y-%m-%d', '%d.%m.%Y', '%d/%m/%Y')) -> date | None:
        result = self.to_datetime(v, formats)
        return result.date() if result else None

    def to_datetime(self, v: Any, formats: str | Sequence[str] = '%d.%m.%Y %H:%M') -> datetime | None:
        """The first matching format is used"""
        for fmt in [formats] if isinstance(formats, str) else formats:
            try:
                return datetime.strptime(str(v).strip(), fmt)
            except ValueError:
                continue
        return None

    def to_json(self, v: Any) -> Any:
        if isinstance(v, (dict, list)):  # own constant value from the template
            return v
        try:
            return json.loads(v)
        except (TypeError, json.JSONDecodeError):
            return None

    def regex(self, v: Any, pattern: str, group: int | str | None = None) -> str | None:
        """Part of the text matched by the pattern: the given group, by default the first one or the whole match"""
        match = re.search(pattern, str(v))
        if not match:
            return None
        if group is None:
            group = 1 if match.re.groups else 0
        return match[group]

    def single_line(self, v: Any) -> str:
        """Without line breaks and repeated spaces"""
        return " ".join(str(v).split())

    def replace(self, v, old, new):
        if not isinstance(v, str):
            v = str(v)
        try:
            return v.replace(old, new)
        except:
            return None

    def add_suffix(self, v, suffix: str):
        return f"{v}{suffix}"

    def add_prefix(self, v, prefix: str):
        return f"{prefix}{v}"


def _get_function(parser: DefaultParser, name: str) -> Callable:
    func = None if name.startswith("_") else getattr(parser, name, None)
    if not callable(func):
        raise ValueError(f"unknown parse function '{name}', {type(parser).__name__} has no such public method")
    return func


def check_steps(parser: DefaultParser, steps: list[FieldParseStep]) -> None:
    """Raise ValueError if a function doesn't exist or doesn't accept the arguments from the template."""
    for step in steps:
        func = _get_function(parser, step.name)
        try:
            check_arguments(func, "value", *step.args, **step.kwargs)
        except ValueError as e:
            raise ValueError(f"wrong arguments of the parse function '{step.name}': {e}") from e


async def run_steps(parser: DefaultParser, steps: list[FieldParseStep], value: Any, multiple: bool = False) -> Any:
    """
    Pass the value through all steps, stop when there is nothing left to parse (None).
    `multiple` tells a list of scraped values (parsed one by one) from a single value that is a list.
    """
    if multiple and isinstance(value, list):
        return [await run_steps(parser, steps, v) for v in value]

    for step in steps:
        if value is None:
            break
        func = _get_function(parser, step.name)
        try:
            value = func(value, *step.args, **step.kwargs)
            if inspect.isawaitable(value):
                value = await value
        except Exception as e:
            raise ValueError(f"parse function '{step.name}' failed: {e}") from e
    return value
