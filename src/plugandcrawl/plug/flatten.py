from typing import Any

from .template import FieldReadFields, Template, TemplateField


def _is_nested(field: TemplateField) -> bool:
    return isinstance(field.read, FieldReadFields)


def _process(
    fields: list[TemplateField],
    node: dict,
    idx_prefix: str,
    source_key: str,
) -> dict | list[dict]:
    """
    Turn a scraped node into a dict, or into a list of dicts (rows) when it
    contains nested fields marked with `flat: true`.
    """
    base: dict[str, Any] = {}
    exploders: list[tuple[TemplateField, list]] = []

    for field in fields:
        if field.name not in node:
            continue
        value = node[field.name]

        # plain value, or nested block that was not found
        if not _is_nested(field) or value is None:
            base[field.name] = value
            continue

        multiple = field.options.multiple
        items = value if multiple else [value]
        nested_fields = field.read.fields

        results = [_process(nested_fields, item, idx_prefix, source_key) for item in items]

        if field.options.flat:
            exploders.append((field, results))
        else:
            base[field.name] = results if multiple else results[0]

    if not exploders:
        return base

    multiple_flat = len(exploders) > 1  # several flat siblings -> rows have mixed shapes
    rows: list[dict] = []

    for field, results in exploders:
        o = field.options
        add_idx = o.add_index
        add_src = multiple_flat if o.add_source is None else o.add_source

        for pos, res in enumerate(results, start=1):
            for r in (res if isinstance(res, list) else [res]):
                inner_src = r.get(source_key)  # set by a deeper flat level
                rest = {k: v for k, v in r.items() if k != source_key}

                src = inner_src
                if add_src:
                    src = f"{field.name}.{inner_src}" if inner_src else field.name

                row = dict(base)
                if add_idx:
                    row[f"{idx_prefix}{field.name}"] = pos
                if src:
                    row[source_key] = src
                row.update(rest)
                rows.append(row)

    # nothing to explode (flat blocks matched no elements) -> keep the parent data
    return rows or base


def flatten_output(
    template: Template,
    data: dict,
    idx_prefix: str = "_idx_",
    source_key: str = "_source",
) -> dict | list[dict]:
    return _process(template.fields, data, idx_prefix, source_key)