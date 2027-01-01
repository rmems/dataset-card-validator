---
configs:
  - config_name: "default"
    data_files:
      - split: "train"
        path: "datasets/derivatives-pilot/train.jsonl"
      - split: "validation"
        path: "datasets/derivatives-pilot/validation.jsonl"
dataset_info:
  features:
    - name: "row_id"
      dtype: "string"
    - name: "row_type"
      dtype: "string"
    - name: "topic"
      dtype: "string"
    - name: "split"
      dtype: "string"
    - name: "messages"
      list:
        - name: "role"
          dtype: "string"
        - name: "content"
          dtype: "string"
    - name: "provenance"
      struct:
        - name: "problem_id"
          dtype: "string"
        - name: "source"
          dtype: "string"
        - name: "row_generator"
          struct:
            - name: "name"
              dtype: "string"
            - name: "version"
              dtype: "int64"
        - name: "problem_generator"
          struct:
            - name: "name"
              dtype: "string"
            - name: "version"
              dtype: "int64"
        - name: "seed"
          dtype: "int64"
        - name: "parameters"
          dtype: "json"
        - name: "taxonomy_id"
          dtype: "string"
        - name: "teacher_id"
          dtype: "string"
        - name: "rights_entry"
          dtype: "string"
        - name: "teacher_source"
          dtype: "json"
        - name: "verification"
          struct:
            - name: "method"
              dtype: "string"
            - name: "verifier"
              dtype: "string"
            - name: "verifier_version"
              dtype: "string"
            - name: "result"
              dtype: "string"
        - name: "qa_status"
          dtype: "string"
---

# synthetic-tutor

Original example of the Synthetic Tutor export row: chat messages plus provenance, split into separate train and validation files.

Tracking issues: [#8](https://github.com/rmems/synthetic-tutor/issues/8)

## Fields

| Field | Type | Optional | Note |
| --- | --- | --- | --- |
| `row_id` | string |  |  |
| `row_type` | string |  | correction or confirmation |
| `topic` | string |  |  |
| `split` | string |  |  |
| `messages` | list of struct |  |  |
| `messages[].role` | string |  | system, user or assistant |
| `messages[].content` | string |  |  |
| `provenance` | struct |  |  |
| `provenance.problem_id` | string |  |  |
| `provenance.source` | string |  | hand\_written or generated |
| `provenance.row_generator` | struct | yes | Generator that produced the row; null for hand\_written rows |
| `provenance.row_generator.name` | string |  |  |
| `provenance.row_generator.version` | int64 |  |  |
| `provenance.problem_generator` | struct | yes | Generator that produced the grounding problem, when matched |
| `provenance.problem_generator.name` | string |  |  |
| `provenance.problem_generator.version` | int64 |  |  |
| `provenance.seed` | int64 | yes | Problem generator seed when a verified problem matched |
| `provenance.parameters` | json | yes | Structured problem parameters; shape varies by generator |
| `provenance.taxonomy_id` | string |  | Primary misconception ID, or none for confirmation rows |
| `provenance.teacher_id` | string |  | Teacher model ID, or none when no teacher contributed |
| `provenance.rights_entry` | string |  | Rights registry entry, or none when no teacher contributed |
| `provenance.teacher_source` | json | yes | Channel, model and artifact evidence when a teacher contributed |
| `provenance.verification` | struct |  |  |
| `provenance.verification.method` | string |  |  |
| `provenance.verification.verifier` | string |  |  |
| `provenance.verification.verifier_version` | string | yes |  |
| `provenance.verification.result` | string |  |  |
| `provenance.qa_status` | string |  | unreviewed, sampled\_and\_passed or human\_reviewed |

## Disclosures

- Schema example only; no Synthetic Tutor rows are included in this repository.
