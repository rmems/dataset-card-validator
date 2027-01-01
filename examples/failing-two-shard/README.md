---
license: apache-2.0
pretty_name: Synthetic Tutor Dialogues (drift fixture)
# dataset-card:generated:start
configs:
- config_name: default
  data_files:
  - split: train
    path: "data/raw/train-*.jsonl"
dataset_info:
  features:
  - name: id
    dtype: string
  - name: prompt
    dtype: string
  - name: messages
    list:
    - name: role
      dtype: string
    - name: content
      dtype: string
  - name: provenance
    dtype: string
  - name: rubric
    dtype: string
# dataset-card:generated:end
---

# Synthetic Tutor Dialogues (drift fixture)

An original local fixture that demonstrates two-shard schema drift.

## Intended use

Offline validation examples only.

<!-- dataset-card:generated:start -->
## Dataset viewer schema

The viewer schema is declared by hand because messages and provenance can change shape between batches. Tracked in [#12](https://github.com/rmems/synthetic-factory/issues/12).

The `configs` / `dataset_info` metadata above declares config `default`, split `train`, over `data/raw/train-*.jsonl`. It is written by hand rather than inferred from the first shard, so the datasets-server can build a parquet index without any historical raw record being rewritten.

Field notes. An optional field is absent on some records; every declared field is nullable, so it reads back as `null` there instead of breaking the cast.

| Field | Status | Note |
|---|---|---|
| `rubric` | optional | declared but not present in any release file |

### Known payload disclosures

- Original local examples for the two-shard drift fixture; no real student data is included.
<!-- dataset-card:generated:end -->

## License

Apache License 2.0. The fixture records are original synthetic examples.
