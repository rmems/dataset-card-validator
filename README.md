# dataset-card-validator

Validate a [Factory v1 declaration](https://github.com/rmems/synthetic-factory/blob/94f7a20a1a437fe615a89a53b3aed39b3e8902cc/pipelines/card_schema.py)
against a local inventory and print a dataset card. Requires Python 3.13+
for case-sensitive, segment-aware glob matching. No runtime dependencies,
Factory checkout, network access or Hub credentials are needed.

## Offline quick start

With uv 0.13.1 and a local Python, run from the repository root in PowerShell.

```powershell
uv venv --offline .venv
uv build --offline --wheel
uv pip install --offline --no-deps --python .venv dist/dataset_card_validator-0.1.0-py3-none-any.whl
.venv/Scripts/dataset-card-validator examples/night-shift.json examples/inventory.txt
.venv/Scripts/dataset-card-validator examples/night-shift.json examples/inventory.txt --format yaml
.venv/Scripts/dataset-card-validator examples/night-shift.json examples/inventory.txt --format markdown
.venv/Scripts/python -I -m unittest discover -s tests -v
```

On Unix use `.venv/bin/` in place of `.venv/Scripts/`. Compare the
[nested dialogue declaration](examples/night-shift.json) with the
[rendered card](examples/night-shift.md). With Ruff installed, run
`ruff check src tests` and `ruff format --check src tests`; the vendored
fixtures under `tests/fixtures` are excluded from Ruff.

## Factory compatibility check

`tests/test_factory_compat.py` compares this package against a local copy
of all 35 card schema declarations and the renderer pinned from
[rmems/synthetic-factory](https://github.com/rmems/synthetic-factory/tree/94f7a20a1a437fe615a89a53b3aed39b3e8902cc/config/card-schemas)
at revision `94f7a20a1a437fe615a89a53b3aed39b3e8902cc`. The copies live
under `tests/fixtures/factory/` (`card-schemas/` and `pipelines/`);
`SOURCE.json` records the size and SHA-256 of every pinned file, and
`.gitattributes` keeps those fixture bytes at LF on Windows checkouts. Factory
files are never modified, the check needs no network access, and fixture
contents are not part of the built wheel.

For each named declaration the check compares the normalized schema, the
parsed YAML block and the rendered Markdown facts (note, tracking issues,
field annotations, JSON columns and disclosures) with the upstream renderer,
reporting any difference by declaration file and field. It repeats the check
with permuted inventory order and verifies both checkers agree on unmatched
files, empty patterns, unmatched patterns and a nested file that a single
`*` cannot cover.

Verified versions: dataset-card-validator 0.1.0, Python 3.13.18 (the package
requires Python 3.13+), uv 0.13.1 and uv_build 0.13.17. Pinned source
revision: `94f7a20a1a437fe615a89a53b3aed39b3e8902cc` of
`rmems/synthetic-factory` (`config/card-schemas/*.json` and
`pipelines/card_schema*.py`).

From a clean checkout with uv 0.13.1 and Python 3.13+, the single offline
verification command builds the wheel, installs it into `.venv` and runs
every check, including the pinned Factory comparison:

```bash
uv venv --offline .venv && uv build --offline --wheel && uv pip install --offline --no-deps --python .venv dist/dataset_card_validator-0.1.0-py3-none-any.whl && .venv/bin/python -I -m unittest discover -s tests -v
```

On Windows PowerShell 7 run the same `&&` command with
`.venv/Scripts/python` in place of `.venv/bin/python`; in Windows
PowerShell 5.1 run the quick-start commands one per line and stop on the first
non-zero exit. To run only the compatibility checks after installing, use
`.venv/bin/python -I -m unittest discover -s tests -p 'test_factory_compat.py' -v`.

## Declaration and inventory rules

The inventory is UTF-8 text with one repository-relative payload path
per line, such as `data/raw/batch-01.jsonl`. The inventory is authoritative.
The checker reads only these two inputs and never opens shards or publishes
anything. A missing file means a declared pattern matched no inventory line.
Each path must match exactly one pattern to avoid loading a shard twice.
Globs must explicitly request dot-prefixed components and double-underscore
directories, following the Datasets resolver's component counts.
Name `README.md`, `config.json`, `dataset_info.json`, `dataset_infos.json`,
`dummy_data.zip` and `dataset_dict.json` explicitly in the final segment.
Matching is case-sensitive. Use
`*` or `?` inside a segment and `**` for zero or more whole segments.

The default check is silent on success. Rendering writes UTF-8 to stdout.
Exit codes are 0 for success, 1 for invalid declarations or coverage, and
2 for usage or file access errors. Diagnostics go to stderr.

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
Factory v1 declares one split per config. Use lowercase ASCII letters and
digits for splits so both Factory and Datasets accept the name.
Datasets reserves `all` for the union of all splits. Feature
nesting is limited to 64 levels including the top-level fields. The defaults are `train`, config
`default`, and pattern `data/raw/batch-*.jsonl`. Fields take one of `dtype`,
`struct` or `list`. Scalar types are string, bool, int32, int64, float32,
float64 and json. Optional flags and notes appear only in Markdown.

Omit features or use an empty list for disclosures alone. Supply an empty
inventory file if needed. Coverage is skipped, YAML is empty and Markdown
contains no viewer configuration.
