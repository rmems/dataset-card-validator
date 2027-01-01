# dataset-card-validator

Validate a [Factory v1 declaration](https://github.com/rmems/synthetic-factory/blob/94f7a20a1a437fe615a89a53b3aed39b3e8902cc/pipelines/card_schema.py)
or a portable producer declaration against a local inventory and print a dataset
card. Requires Python 3.13+ for case-sensitive, segment-aware glob matching. No
runtime dependencies, Factory checkout, network access or Hub credentials are
needed.

## Offline quick start

With uv 0.13.1 and a local Python, run from the repository root in PowerShell.

```powershell
uv venv --offline .venv
uv build --offline --wheel
uv pip install --offline --no-deps dist/dataset_card_validator-0.1.0-py3-none-any.whl
.venv/Scripts/dataset-card-validator examples/night-shift.json examples/inventory.txt
.venv/Scripts/dataset-card-validator examples/synthetic-tutor.json examples/synthetic-tutor-inventory.txt
.venv/Scripts/dataset-card-validator examples/night-shift.json examples/inventory.txt --format yaml
.venv/Scripts/dataset-card-validator examples/night-shift.json examples/inventory.txt --format markdown
.venv/Scripts/python -I -m unittest discover -s tests -v
```

On Unix use `.venv/bin/` in place of `.venv/Scripts/`. Compare the
[nested dialogue declaration](examples/night-shift.json) with the
[rendered card](examples/night-shift.md), and the
[Synthetic Tutor export declaration](examples/synthetic-tutor.json) with the
[rendered card](examples/synthetic-tutor.md). With Ruff installed, run
`ruff check src tests` and `ruff format --check src tests`.

## Declarations, profiles and paths

Every declaration is a JSON file named `<dataset>.json` with integer version 1,
`dataset` matching the filename stem, a nonempty `note`, optional `issues`,
optional `config_name` (default `default`), `features` and `disclosures`.
Set `profile` to choose defaults:

- `factory` (default) keeps the Factory v1 compatibility profile: root
  `data/raw/`, default split `train`, default pattern
  `data/raw/batch-*.jsonl`, and issue links to
  `https://github.com/rmems/synthetic-factory/issues`.
- `portable` uses no path root and no default data files; declare `data_files`
  or `splits`. It has no default issue URL.

### Splits and paths

Declare one split with `split` and `data_files`, or several with a `splits`
object mapping a split name to a pattern or list of patterns. Order is preserved
in the rendered YAML. `splits` cannot be combined with `split` or
`data_files`.

```json
"splits": {
  "train": "datasets/derivatives-pilot/train.jsonl",
  "validation": "datasets/derivatives-pilot/validation.jsonl"
}
```

Split names use lowercase ASCII letters and digits. Datasets reserves `all` for
the union of all splits. Patterns and inventory paths must be repository-relative
with forward slashes: absolute paths, parent traversal (`..`), `.` or empty
segments, backslashes and NUL are rejected. Use `*` or `?` inside a segment and
`**` for zero or more whole segments. Under the `factory` profile patterns and
inventory lines must stay under `data/raw/`; `portable` declarations may
reference any repository-relative location.

### Source links

`issues_url` sets the base URL for issue references and must be an https URL
without a query string or trailing slash. References render as
`[#4](<issues_url>/4)`. When the profile has no default issue URL and
`issues_url` is omitted, references render as `#4`.

### Coverage

The inventory is UTF-8 text with one repository-relative payload path per line,
such as `data/raw/batch-01.jsonl` or
`datasets/derivatives-pilot/train.jsonl`. The inventory is authoritative. The
checker reads only these two inputs and never opens shards or publishes anything.

Coverage runs when features are declared:

- Every declared pattern must match at least one inventory line. A missing file
  means a declared pattern matched no inventory line.
- Every inventory line must match at least one pattern, so a new shard cannot be
  silently omitted.
- Each path must match exactly one pattern and one split; ambiguous split
  assignments are rejected to avoid loading a shard twice.
- Globs must explicitly request dot-prefixed components and double-underscore
  directories, following the Datasets resolver's component counts.
- Name `README.md`, `config.json`, `dataset_info.json`,
  `dataset_infos.json`, `dummy_data.zip` and `dataset_dict.json` explicitly
  in the final segment.
- Matching is case-sensitive.

## Read-only comparison with fixtures from two layouts

The repository ships fixtures from two producer layouts. Both commands are
read-only: they read one declaration and one inventory and render to stdout.
Compare the result with the checked-in expected card without writing files:

```sh
.venv/bin/dataset-card-validator examples/night-shift.json examples/inventory.txt --format markdown | diff -u examples/night-shift.md -
.venv/bin/dataset-card-validator examples/synthetic-tutor.json examples/synthetic-tutor-inventory.txt --format markdown | diff -u examples/synthetic-tutor.md -
```

On Windows use `.venv/Scripts/` in place of `.venv/bin/`.

- `examples/night-shift.json` uses the Factory compatibility profile: one
  `train` split over `data/raw/batch-*.jsonl`.
- `examples/synthetic-tutor.json` uses the `portable` profile with separate
  train and validation paths, nested `messages` and `provenance` features, and
  issue links to the Synthetic Tutor repository.

Both fixtures are original local examples; no producer rows or Hub publication
are involved.

## Limits of offline checks for hosted viewers

Offline checks validate declaration structure, path safety and inventory
coverage, then render stable YAML and Markdown. They do not open shard contents,
infer or validate record schemas, contact the Hugging Face Hub or datasets-server,
check repository permissions or confirm that a hosted viewer can build a parquet
index or support preview, search, filter or statistics. A passing check means the
declaration and local path inventory agree offline; hosted viewer behavior still
depends on the actual payload and publishing configuration.

The default check is silent on success. Rendering writes UTF-8 to stdout. Exit
codes are 0 for success, 1 for invalid declarations or coverage, and 2 for usage
or file access errors. Diagnostics go to stderr.

## Python API

```python
from pathlib import Path
from dataset_card_validator import validate, metadata_yaml, markdown

files = Path("examples/inventory.txt").read_text(encoding="utf-8").splitlines()
card = validate("examples/night-shift.json", files)
print(metadata_yaml(card))
print(markdown(card))
```

`validate` returns a normalized dictionary or raises `CardError` for invalid
input. File access errors propagate as `OSError`. Supply a JSON file named
`<dataset>.json` with integer version 1, matching dataset and a nonempty note.
Factory v1 declares one split per config; the `splits` form declares one config
with multiple splits. Feature nesting is limited to 64 levels including the
top-level fields. Fields take one of `dtype`, `struct` or `list`. Scalar
types are string, bool, int32, int64, float32, float64 and json. Optional flags
and notes appear only in Markdown.

Omit features or use an empty list for disclosures alone. Supply an empty
inventory file if needed. Coverage is skipped, YAML is empty and Markdown
contains no viewer configuration.
