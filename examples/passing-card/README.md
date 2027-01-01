---
license: apache-2.0
pretty_name: Synthetic Tutor Dialogues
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
    dtype: json
  - name: tags
    list: string
# dataset-card:generated:end
---

# Synthetic Tutor Dialogues

An original offline fixture for the dataset card validator.

## Intended use

Tutor-training experiments only. Do not treat these examples as real student data.

<!-- dataset-card:generated:start -->
## Dataset viewer schema

The viewer schema is declared by hand because raw message and provenance keys vary between batches. Tracked in [#12](https://github.com/rmems/synthetic-factory/issues/12).

The `configs` / `dataset_info` metadata above declares config `default`, split `train`, over `data/raw/train-*.jsonl`. It is written by hand rather than inferred from the first shard, so the datasets-server can build a parquet index without any historical raw record being rewritten.

Columns declared as `json` may differ in object keys or value types from record to record; they load without an Arrow cast error: `provenance`.

Field notes. An optional field is absent on some records; every declared field is nullable, so it reads back as `null` there instead of breaking the cast.

| Field | Status | Note |
|---|---|---|
| `provenance` | present on every record | key-bag: source and license on every record; seed on some |
| `tags` | optional | present on 1 of 2 records |

### Known payload disclosures

- One record is a tutorial transcript published with its original student-facing wording.
<!-- dataset-card:generated:end -->

## License

Apache License 2.0. The fixture records are original synthetic examples.
