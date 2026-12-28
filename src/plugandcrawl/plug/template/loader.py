import json
from pathlib import Path

import yaml

from .models import Template


def load_template(source: str | Path | dict) -> Template:
    """Read (from a JSON / YAML file or a dictionary) and validate the template."""
    if isinstance(source, (str, Path)):
        source = _read_file(Path(source))
    elif not isinstance(source, dict):
        raise TypeError(f"Template must be a file path or a dictionary, got {type(source).__name__}")
    return Template.model_validate(source)


def _read_file(path: Path) -> dict:
    if path.suffix not in (".json", ".yaml", ".yml"):
        raise ValueError(f"Template '{path}' must be a .json, .yaml or .yml file")

    with open(path, encoding="utf-8") as file:
        return json.load(file) if path.suffix == ".json" else yaml.safe_load(file)
