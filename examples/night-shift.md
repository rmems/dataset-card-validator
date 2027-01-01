---
configs:
  - config_name: "default"
    data_files:
      - split: "train"
        path: "data/raw/batch-*.jsonl"
dataset_info:
  features:
    - name: "session"
      dtype: "string"
    - name: "turns"
      list:
        - name: "speaker"
          dtype: "string"
        - name: "message"
          dtype: "string"
        - name: "correction"
          struct:
            - name: "east"
              dtype: "float64"
            - name: "north"
              dtype: "float64"
---

# night-shift

Fictional observatory handoffs include a pointing correction only when a speaker requests one.

## Fields

| Field | Type | Optional | Note |
| --- | --- | --- | --- |
| `session` | string |  |  |
| `turns` | list of struct |  |  |
| `turns[].speaker` | string |  |  |
| `turns[].message` | string |  |  |
| `turns[].correction` | struct | yes | Offsets in arcseconds. |
| `turns[].correction.east` | float64 |  |  |
| `turns[].correction.north` | float64 |  |  |

## Disclosures

- All exchanges are invented for this example.
