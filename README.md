# dataset-card-validator

Offline Python checks for Hugging Face dataset card declarations, file coverage and reproducible YAML and Markdown rendering.

This package compares a local dataset card declaration with its existing `README.md` and a local release inventory. It reports added and missing fields, field type changes, stale `data_files` globs, and inconsistent split counts in text and stable JSON. It has no runtime dependencies and makes no network calls.

## Quick start

Run from a checkout without installing:

```sh
PYTHONPATH=src python -m dataset_card_validator check \
  --declaration examples/passing-card/config/card-schemas/tutor-dialogues.json \
  --readme examples/passing-card/README.md \
  --inventory examples/passing-card/inventory.json
```

Or install the package and use the `dataset-card-validator` console script:

```sh
python -m pip install .
dataset-card-validator check --help
```

Requirements: Python 3.11 or newer. There are no third-party runtime dependencies.

## Commands

### `check`

Compare a declaration, an existing README and a release inventory.

```sh
dataset-card-validator check \
  --declaration config/card-schemas/tutor-dialogues.json \
  --readme README.md \
  --inventory release-inventory.json \
  --format json \
  --output card-drift.json
```

- `--format text|json` selects the report format (default: `text`).
- `--output PATH` writes the report to a file instead of stdout.
- JSON output is sorted and stable: identical inputs produce identical bytes.

### `render`

Update the generated parts of an existing `README.md` from a declaration.

```sh
dataset-card-validator render --declaration config/card-schemas/tutor-dialogues.json --readme README.md
dataset-card-validator render --declaration config/card-schemas/tutor-dialogues.json --readme README.md --check
```

`render` rewrites only generated regions:

- the YAML block between `# dataset-card:generated:start` and `# dataset-card:generated:end` in the front matter;
- the Markdown block between `<!-- dataset-card:generated:start -->` and `<!-- dataset-card:generated:end -->`.

User-written front matter keys and all Markdown before, between and after generated sections are preserved byte-for-byte. Existing cards without markers are handled by replacing only top-level `configs` and `dataset_info` blocks in the front matter and the `## Dataset viewer schema` section in the body. Running `render` on an already up-to-date card reports `unchanged` and leaves the file byte-identical. With `--check`, nothing is written and the exit status reports whether the card is up to date.

### `inventory`

Build a stable inventory JSON from local release JSONL files.

```sh
dataset-card-validator inventory \
  --root . \
  --dataset tutor-dialogues \
  --split train \
  --pattern 'data/raw/*.jsonl' \
  --output release-inventory.json
```

`--pattern` is repeatable; the default is `data/raw/*.jsonl`. Patterns use Hub-style glob semantics: `*` and `?` stay within one path segment and `**` matches whole path segments. Symlinks are ignored and paths that escape `--root` are rejected. Every matched file is assigned to `--split`.

## Exit statuses

| Status | Meaning |
|---:|---|
| `0` | `check` found no drift; `render` or `render --check` found the README up to date (and wrote it when needed); `inventory` wrote the inventory. |
| `1` | `check` found one or more drift findings; `render --check` found the README out of date. |
| `2` | Invalid input or usage: unreadable or invalid declaration, inventory, or README, or a command-line error. Errors are written to stderr with an `error:` prefix. |

## What is checked

### Card scope (declaration vs existing README)

The declaration's rendered `dataset_info` features are compared with the features parsed from the existing README front matter.

| Code | Meaning |
|---|---|
| `field_added` | A field is declared but missing from `README.md` (re-render to add it). |
| `field_missing` | A field is present in `README.md` but missing from the declaration. |
| `field_type_changed` | A field has a different type in the declaration and `README.md`. |
| `card_out_of_date` | The generated sections differ from the declaration render even though the schema matches (for example a note or glob changed). |

### Release scope (declaration vs inventory)

When the declaration has `features`, the declared schema is compared with the union of field schemas observed in the inventory files.

| Code | Meaning |
|---|---|
| `field_added` | A field appears in release files but is not declared. |
| `field_missing` | A declared field does not appear in any release file. |
| `field_type_changed` | An observed type is not accepted by the declared type. The finding includes `expected`, `actual` and the offending `files` with their observed types. |
| `stale_glob` | A declared `data_files` pattern matches no inventory file. |
| `unmatched_file` | An inventory file is matched by no declared `data_files` pattern. |
| `split_count_mismatch` | A split's inventory file count differs from the number of inventory files covered by the declaration's `data_files` patterns for the declared split, or an inventory split is not declared. |

A declared `json` field accepts any observed object, list or scalar union, so key-bags and heterogeneous columns do not produce false type changes. Nested `struct` and `list` fields are compared recursively. Disclosures-only declarations (no `features`) skip release schema, glob and split checks because they do not declare a viewer schema; card-scope checks still run.

Split counts are based on file (shard) counts, not record counts. The declaration's `split` field names the single declared split, and every inventory file matched by any declared `data_files` pattern is expected to belong to it.

### Stable JSON report

```json
{
  "dataset": "tutor-dialogues-drift",
  "findings": [
    {
      "actual": "list<struct> | string",
      "code": "field_type_changed",
      "expected": "list<struct>",
      "files": {
        "data/raw/train-r02.jsonl": "string"
      },
      "message": "field `messages` is declared list<struct> but observed list<struct> | string in release files (data/raw/train-r02.jsonl: string)",
      "path": "messages",
      "scope": "release"
    }
  ],
  "ok": false,
  "version": 1
}
```

Findings are sorted by `scope`, `code`, `path` and `message`, and JSON keys are sorted. The top-level fields are `version` (always `1`), `dataset`, `ok` and `findings`. Finding fields are `code`, `scope`, `path`, `message` plus `expected`/`actual` for type and split findings and `files` for release type changes.

## File formats

### Declaration

The declaration format follows the Factory v1 format from [`pipelines/card_schema.py`](https://github.com/rmems/synthetic-factory/blob/94f7a20a1a437fe615a89a53b3aed39b3e8902cc/pipelines/card_schema.py) at the pinned revision `94f7a20a1a437fe615a89a53b3aed39b3e8902cc`. A declaration is a JSON file named `<dataset>.json`:

```json
{
  "version": 1,
  "dataset": "tutor-dialogues",
  "issues": [12],
  "note": "Why the viewer schema is declared by hand.",
  "config_name": "default",
  "split": "train",
  "data_files": ["data/raw/train-*.jsonl"],
  "features": [
    {"name": "id", "dtype": "string"},
    {"name": "messages", "list": [{"name": "role", "dtype": "string"}]},
    {"name": "provenance", "dtype": "json", "note": "key-bag column"}
  ],
  "disclosures": ["A known payload caveat."]
}
```

`features` may be omitted for a disclosure-only card. Supported scalar dtypes are `string`, `bool`, `int32`, `int64`, `float32`, `float64` and `json`; nested fields use `struct` or `list`. The `dataset` value must match the file stem, `data_files` patterns must be repo-relative `data/raw/` paths, and unknown keys are rejected.

### Inventory

An inventory is a JSON file with version `1`, the dataset name, and one entry per release file:

```json
{
  "version": 1,
  "dataset": "tutor-dialogues",
  "files": [
    {
      "path": "data/raw/train-r01.jsonl",
      "split": "train",
      "records": 1,
      "fields": {
        "id": "string",
        "messages": "list<struct>",
        "messages[]": "struct",
        "messages[].role": "string"
      }
    }
  ]
}
```

`fields` maps dotted field paths to type expressions. List elements use `[]` (for example `messages[].role`). Type expressions support unions with `|` (for example `list<struct> | string`) and `list<...>`. The `inventory` command produces this format from local JSONL files. The inventory dataset must match the declaration dataset.

## Examples

### Passing card

`examples/passing-card` is a small original two-shard dataset whose declaration, README and inventory agree. It includes user-written Markdown before and after the generated viewer-schema section.

```sh
dataset-card-validator check \
  --declaration examples/passing-card/config/card-schemas/tutor-dialogues.json \
  --readme examples/passing-card/README.md \
  --inventory examples/passing-card/inventory.json
# tutor-dialogues: no schema drift found
# exit status 0
```

`dataset-card-validator render --check` against the same declaration and README also exits `0`.

### Failing two-shard card

`examples/failing-two-shard` demonstrates a card whose second shard changes `messages` from a list of message objects to a plain string, along with a stale glob, inconsistent split counts, a field added to the declaration but not the README, a field observed only in the release, and a declared field absent from the release.

```sh
dataset-card-validator check \
  --declaration examples/failing-two-shard/config/card-schemas/tutor-dialogues-drift.json \
  --readme examples/failing-two-shard/README.md \
  --inventory examples/failing-two-shard/inventory.json
# tutor-dialogues-drift: 7 drift finding(s)
# ...
# - [release] field_type_changed: field `messages` is declared list<struct> but observed list<struct> | string in release files (data/raw/train-r02.jsonl: string)
# ...
# exit status 1
```

Running `render` on that README updates the generated sections while keeping its user-written Markdown before and after them unchanged.

## Clean CI example

```yaml
name: dataset-card-drift

on:
  push:
  pull_request:

jobs:
  drift:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.13"
      - name: Install the offline validator
        run: python -m pip install .
      - name: Check the card and release inventory for drift
        run: |
          dataset-card-validator check \
            --declaration config/card-schemas/tutor-dialogues.json \
            --readme README.md \
            --inventory release-inventory.json \
            --format json \
            --output card-drift.json
```

The job succeeds when the command exits `0` and fails on `1` (drift) or `2` (invalid input). The `check` command itself only reads local files; no credentials, network access or hosted viewer calls are required.

## Offline scope and limits

The checker compares local files only. It does not upload releases, manage Hub repository permissions or visibility, decide licensing or dataset rights, or verify how a hosted viewer behaves. Those decisions stay with the producer. Offline checks can catch schema, glob and split bookkeeping drift before publication; they cannot prove that a hosted viewer will index a dataset successfully.

## Tests

```sh
PYTHONPATH=src python -m unittest discover -s tests -t . -v
```

The suite runs offline with the standard library only. It covers the passing and failing examples, added and missing fields, type changes across two shards, stale globs, unmatched files, split count mismatches, byte-identical reruns on identical inputs, preservation of user-written Markdown, exit statuses and a socket-blocked run proving no network calls are made.
