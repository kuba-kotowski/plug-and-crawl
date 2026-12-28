from dataclasses import dataclass, field
from typing import Any


@dataclass
class PageResult:
    """Everything scraped from a single url."""

    url: str
    input: dict[str, Any]
    data: dict[str, dict | list] = field(default_factory=dict)  # pipeline's name -> its output
    errors: dict[str, Exception] = field(default_factory=dict)  # pipeline's name, or "page" if the url didn't load

    def to_dict(self) -> dict[str, Any]:
        """Plain dictionary, with errors as text."""
        return {
            "url": self.url,
            "input": self.input,
            "data": self.data,
            "errors": {name: str(error) for name, error in self.errors.items()},
        }
