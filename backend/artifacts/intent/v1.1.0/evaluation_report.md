# Intent classification - evaluation report

- Model version: `v1.1.0`
- Backend: `hybrid`
- Created: 2026-12-06T09:58:39.020512+00:00
- Test accuracy: 0.8316
- Test macro F1: 0.5099

## Validation set

Samples: 95 | accuracy: 0.9895

### Per-class metrics

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| ACTION_ITEM | 1.0 | 1.0 | 1.0 | 9 |
| KEY_DECISION | 0.6667 | 1.0 | 0.8 | 2 |
| QUESTION_BLOCKER | 1.0 | 1.0 | 1.0 | 16 |
| GENERAL_DISCUSSION | 1.0 | 0.9853 | 0.9926 | 68 |

### Aggregates

| Average | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| macro | 0.9167 | 0.9963 | 0.9481 | 95 |
| weighted | 0.993 | 0.9895 | 0.9905 | 95 |

### Confusion matrix

Rows are the true label, columns the predicted label.

| actual \ predicted | ACTION_ITEM | KEY_DECISION | QUESTION_BLOCKER | GENERAL_DISCUSSION |
|---|---|---|---|---|
| ACTION_ITEM | 9 | 0 | 0 | 0 |
| KEY_DECISION | 0 | 2 | 0 | 0 |
| QUESTION_BLOCKER | 0 | 0 | 16 | 0 |
| GENERAL_DISCUSSION | 0 | 1 | 0 | 67 |

## Test set

Samples: 95 | accuracy: 0.8316

### Per-class metrics

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| ACTION_ITEM | 0.6667 | 0.4 | 0.5 | 5 |
| KEY_DECISION | 0.0 | 0.0 | 0.0 | 4 |
| QUESTION_BLOCKER | 0.5 | 0.875 | 0.6364 | 8 |
| GENERAL_DISCUSSION | 0.9091 | 0.8974 | 0.9032 | 78 |

### Aggregates

| Average | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| macro | 0.5189 | 0.5431 | 0.5099 | 95 |
| weighted | 0.8236 | 0.8316 | 0.8215 | 95 |

### Confusion matrix

Rows are the true label, columns the predicted label.

| actual \ predicted | ACTION_ITEM | KEY_DECISION | QUESTION_BLOCKER | GENERAL_DISCUSSION |
|---|---|---|---|---|
| ACTION_ITEM | 2 | 0 | 0 | 3 |
| KEY_DECISION | 0 | 0 | 1 | 3 |
| QUESTION_BLOCKER | 0 | 0 | 7 | 1 |
| GENERAL_DISCUSSION | 1 | 1 | 6 | 70 |

## Class definitions

- **ACTION_ITEM**: Task commitment, assignment or responsibility: a person takes on or is given a concrete task (e.g. 'I will send the report tomorrow').
- **KEY_DECISION**: A confirmed decision or agreement that has been made (e.g. 'We agreed to go with the second option').
- **QUESTION_BLOCKER**: A question, obstacle, risk or unresolved issue (e.g. 'Who owns the migration, and can we finish before Friday?').
- **GENERAL_DISCUSSION**: Ordinary conversational content without a task, a settled decision or an open problem (e.g. 'The weather has been awful this week').

## Dataset

- path: C:\Projects\Smart_Audio_Meeting_Intelligence\backend\datasets\intent\ami_intent_dev.jsonl
- source: AMI Meeting Corpus (edinburghcstr/ami, CC BY 4.0), hand-annotated for this project
- annotation: manual, project-owned labels; no keyword auto-labelling
- sample_count: 636
- class_distribution: {'ACTION_ITEM': 50, 'KEY_DECISION': 24, 'QUESTION_BLOCKER': 91, 'GENERAL_DISCUSSION': 471}
- split_seed: 42
- split_counts: {'train': 446, 'validation': 95, 'test': 95}
- split_meeting_counts: {'train': 32, 'validation': 7, 'test': 7}
- split_strategy: grouped by meeting_id (no meeting in two splits)
- fit_split: train+validation
- fit_sample_count: 541
- fit_note: the model was fitted on train+validation, so the validation metrics are in-sample; the test split is the only out-of-sample measurement
