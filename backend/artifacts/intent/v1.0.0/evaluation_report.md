# Intent classification - evaluation report

- Model version: `v1.0.0`
- Backend: `tfidf_logreg`
- Created: 2026-12-03T12:33:45.458096+00:00
- Test accuracy: 0.7895
- Test macro F1: 0.2913

## Validation set

Samples: 95 | accuracy: 0.8

### Per-class metrics

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| ACTION_ITEM | 0.5 | 0.125 | 0.2 | 8 |
| KEY_DECISION | 0.0 | 0.0 | 0.0 | 2 |
| QUESTION_BLOCKER | 0.8 | 0.5333 | 0.64 | 15 |
| GENERAL_DISCUSSION | 0.8072 | 0.9571 | 0.8758 | 70 |

### Aggregates

| Average | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| macro | 0.5268 | 0.4039 | 0.429 | 95 |
| weighted | 0.7632 | 0.8 | 0.7632 | 95 |

### Confusion matrix

Rows are the true label, columns the predicted label.

| actual \ predicted | ACTION_ITEM | KEY_DECISION | QUESTION_BLOCKER | GENERAL_DISCUSSION |
|---|---|---|---|---|
| ACTION_ITEM | 1 | 0 | 0 | 7 |
| KEY_DECISION | 0 | 0 | 0 | 2 |
| QUESTION_BLOCKER | 0 | 0 | 8 | 7 |
| GENERAL_DISCUSSION | 1 | 0 | 2 | 67 |

## Test set

Samples: 95 | accuracy: 0.7895

### Per-class metrics

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| ACTION_ITEM | 0.0 | 0.0 | 0.0 | 5 |
| KEY_DECISION | 0.0 | 0.0 | 0.0 | 4 |
| QUESTION_BLOCKER | 0.3333 | 0.25 | 0.2857 | 8 |
| GENERAL_DISCUSSION | 0.8295 | 0.9359 | 0.8795 | 78 |

### Aggregates

| Average | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| macro | 0.2907 | 0.2965 | 0.2913 | 95 |
| weighted | 0.7092 | 0.7895 | 0.7462 | 95 |

### Confusion matrix

Rows are the true label, columns the predicted label.

| actual \ predicted | ACTION_ITEM | KEY_DECISION | QUESTION_BLOCKER | GENERAL_DISCUSSION |
|---|---|---|---|---|
| ACTION_ITEM | 0 | 0 | 0 | 5 |
| KEY_DECISION | 0 | 0 | 0 | 4 |
| QUESTION_BLOCKER | 0 | 0 | 2 | 6 |
| GENERAL_DISCUSSION | 1 | 0 | 4 | 73 |

## Class definitions

- **ACTION_ITEM**: Task commitment, assignment or responsibility: a person takes on or is given a concrete task (e.g. 'I will send the report tomorrow').
- **KEY_DECISION**: A confirmed decision or agreement that has been made (e.g. 'We agreed to go with the second option').
- **QUESTION_BLOCKER**: A question, obstacle, risk or unresolved issue (e.g. 'Who owns the migration, and can we finish before Friday?').
- **GENERAL_DISCUSSION**: Ordinary conversational content without a task, a settled decision or an open problem (e.g. 'The weather has been awful this week').

## Dataset

- path: datasets\intent\ami_intent_dev.jsonl
- source: AMI Meeting Corpus (edinburghcstr/ami, CC BY 4.0), hand-annotated for this project
- annotation: manual, project-owned labels; no keyword auto-labelling
- sample_count: 636
- class_distribution: {'ACTION_ITEM': 48, 'KEY_DECISION': 24, 'QUESTION_BLOCKER': 86, 'GENERAL_DISCUSSION': 478}
- split_seed: 42
- split_counts: {'train': 446, 'validation': 95, 'test': 95}
- split_meeting_counts: {'train': 32, 'validation': 7, 'test': 7}
- split_strategy: grouped by meeting_id (no meeting in two splits)
