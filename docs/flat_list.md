# Flattening scraped output

The extractor returns data shaped like the template's fields (nested dicts and lists).
`flatten_output()` turns that into table-like rows, controlled **per field** by options in the template. `Pipeline.run()` calls it for you.

```python
rows = flatten_output(template, output)
```

## Options

They only apply to fields that return many records: `multiple: true` **and** `read` with nested `fields`.

| Option | Default | Meaning |
|---|---|---|
| `flat` | `false` | `true`: explode the list into rows of the parent level. `false`: keep it as a key holding one entry per item. |
| `add_index` | `true` | Add an `_idx_<field name>` column (1-based position in its own list). Only with `flat: true`. |
| `add_source` | `null` (auto) | Add a `_source` column naming the flat list a row came from. `null` = only when a level has more than one flat sibling. `true` / `false` force it. |

## Approach

1. Walk the fields recursively. Plain fields (no nested `fields`) and blocks that are not `multiple` become columns of the current level.
2. Every block of nested `fields` is **always processed recursively**, so a `flat: true` deeper down is never skipped, even if its parent is not flat.
3. If `flat: true`, each item becomes a row: `parent columns` + `_idx_<name>` + `_source` (if enabled) + the item's own fields.
4. If `flat: false`, the field stays a key, and its value is the list of per-item results (dicts, or lists of rows if something inside is flat).
5. A level with no flat field returns a **dict**. A level with at least one returns a **list of rows**.
6. Several flat fields at the same level are **concatenated** (not cross-joined). Their rows have different columns, so `_source` is added automatically to tell them apart.

The root behaves like any other level. The url and other input data are not part of the rows, they are in `result.url` and `result.input`.

## Examples

Template (shortened):

```yaml
fields:
  - name: periods
    options: { multiple: true, flat: ??? }
    find: { css: ".smv__period-list" }
    read:
      fields:
        - name: period
          read: { attribute: "aria-label" }
        - name: events
          options: { multiple: true, flat: ??? }
          find: { css: "> li" }
          read: { fields: [...] }   # side, time, player
```

`side` is omitted from the outputs below for brevity.

### 1. `periods: flat false`, `events: flat true`

One entry per period, each holding already-flat event rows.

```json
{
  "periods": [
    [
      {"period": "1st Half", "_idx_events": 1, "time": "Minute 8",  "player": "Mbangula S."},
      {"period": "1st Half", "_idx_events": 2, "time": "Minute 14", "player": "Cisse A."}
    ],
    [
      {"period": "2nd Half", "_idx_events": 1, "time": "Minute 46", "player": "Modric L."}
    ]
  ]
}
```

### 2. `periods: flat true`, `events: flat true`

Fully flat table.

```json
[
  {"_idx_periods": 1, "period": "1st Half", "_idx_events": 1, "time": "Minute 8",  "player": "Mbangula S."},
  {"_idx_periods": 1, "period": "1st Half", "_idx_events": 2, "time": "Minute 14", "player": "Cisse A."},
  {"_idx_periods": 2, "period": "2nd Half", "_idx_events": 1, "time": "Minute 46", "player": "Modric L."}
]
```

### 3. `periods: flat true`, `events: flat false`

One row per period, events stay nested. Scalar root-level fields are repeated on every row.

```json
[
  {
    "other_root_level_field": "some_value",
    "_idx_periods": 1,
    "period": "1st Half",
    "events": [
      {"time": "Minute 8",  "player": "Mbangula S."},
      {"time": "Minute 14", "player": "Cisse A."}
    ]
  },
  {
    "other_root_level_field": "some_value",
    "_idx_periods": 2,
    "period": "2nd Half",
    "events": [{"time": "Minute 46", "player": "Modric L."}]
  }
]
```

### 4. Two flat siblings at the same level

`periods` and `substitutions` both `flat: true`. Rows are concatenated and `_source` is added automatically.

```json
[
  {"_idx_periods": 1, "_source": "periods", "period": "1st Half"},
  {"_idx_periods": 2, "_source": "periods", "period": "2nd Half"},
  {"_idx_substitutions": 1, "_source": "substitutions", "player_in": "X", "player_out": "Y"}
]
```

### 5. Turning options off

```yaml
- name: periods
  options: { multiple: true, flat: true, add_index: false }   # no _idx_periods column
```

With `add_source: true` on a nested level, `_source` becomes a path such as `"periods.events"`.

## Things to be aware of

- **Return type depends on the config:** `dict` if nothing at the root is flat, `list` otherwise. If a flat field matches nothing, its parent level is a `dict` too. `Pipeline.run()` evens it out at the root: a template with a flat root field always returns a list.
- **Indexes count extracted items.** If items are dropped later (e.g. `required`), positions are no longer contiguous.
- **Dropping every index** loses row identity: identical rows (same minute, same player) become indistinguishable.
- **Name collisions:** don't name a field `_source` or `_idx_<other field>`. It would overwrite, or be overwritten by, the generated column.
- **Validation:** `flat: true` without `multiple: true` or nested `fields` is rejected when the template is loaded. `add_index` and `add_source` are ignored without `flat: true`.
