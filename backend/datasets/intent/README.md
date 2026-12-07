# AMI Intent Development Dataset

## Purpose

This is a hand-labelled development dataset for training and evaluating the sentence-level meeting intent classification module. It contains utterances from the AMI Meeting Corpus, annotated by hand from the utterance text using transparent label definitions.

## Licensing and Provenance

- **Source**: [AMI Meeting Corpus](https://huggingface.co/datasets/edinburghcstr/ami) (edinburghcstr/ami, CC BY 4.0)
- **License**: Creative Commons Attribution 4.0 International (CC BY 4.0)
- **Configuration**: `ihm` (informational headway)
- **Access**: Public (not gated)

The original corpus is released under CC BY 4.0, permitting reuse with attribution. This derivative dataset is project-owned labels applied to the same text.

## Dataset Structure

Format: JSON Lines (`.jsonl`)

Each row contains:

| Field | Type | Description |
|-------|------|-------------|
| `text` | string | The utterance text (cleaned, uppercase ASR output) |
| `label` | string | One of the four intent classes |
| `meeting_id` | string | AMI meeting identifier (e.g., `EN2001a`, `ES2011d`) |
| `source` | string | Always `"ami"` for this dataset |
| `example_id` | string | Unique identifier (`<meeting_id>:<row_idx>`) pointing back to the candidate TSV row |

## Intent Labels

### ACTION_ITEM
A commitment, assignment, or responsibility: a person takes on or is given a concrete task.

**Examples:**
- "I will send the report tomorrow."
- "Sarah will set up the weekly status meetings."
- "Please update the documentation with these changes."

### KEY_DECISION
A decision or agreement that has actually been made (not a proposal still under discussion).

**Examples:**
- "We agreed to use the new template for all documents."
- "The team agreed that we should ship version 2.0."
- "We decided to go with the blue color scheme."

### QUESTION_BLOCKER
A question, obstacle, risk, or issue that is not resolved yet.

**Examples:**
- "Can we get the budget numbers from finance?"
- "Who is responsible for the client onboarding?"
- "What's the status on the database upgrade?"

### GENERAL_DISCUSSION
Ordinary conversational content: opinions, background, chit-chat and anything that carries no task, decision, or open problem.

**Examples:**
- "The weather has been terrible this week."
- "I watched a movie last night."
- "That was a long meeting yesterday."

## Annotation Guidelines

1. **Listen to the context**: Labels should reflect the actual meeting discussion, not just isolated phrases.

2. **ACTION_ITEM vs QUESTION_BLOCKER**: 
   - Action items are commitments ("I will...", "Please...", "[Name] will...")
   - Questions express uncertainty or missing information ("Can we...?", "What's the...?")

3. **KEY_DECISION vs GENERAL_DISCUSSION**:
   - Key decisions are confirmed agreements ("We agreed to...", "We settled on...", "The committee approved...")
   - General discussion includes opinions, status updates, personal remarks

4. **QUESTION_BLOCKER vs GENERAL_DISCUSSION**:
   - A question blocker is an explicit question, or an explicitly stated
     unresolved obstacle, risk, problem or uncertainty ("Can we...?",
     "It's not going to fit the requirements", "I don't know if it works")
   - A statement of belief, an assumption, a rationale, a proposal still under
     discussion, or a truncated fragment that states no open issue is general
     discussion

5. **When in doubt**: Choose GENERAL_DISCUSSION over more specific labels; a fragment with no question, task or decision is general discussion.

## Dataset Statistics

- **Size**: 636 hand-labelled utterances
- **Source meetings**: 46 AMI meetings (EN/ES/IN/IS/IB/TS series)
- **Class distribution**: not balanced — the labels follow how often each intent
  actually occurs in the candidate pool:
  GENERAL_DISCUSSION 471, QUESTION_BLOCKER 91, ACTION_ITEM 50, KEY_DECISION 24
- **Meetings per class**: GENERAL_DISCUSSION 46, QUESTION_BLOCKER 44,
  ACTION_ITEM 29, KEY_DECISION 17 (every class spans at least five meetings, so
  the seed-42 group split keeps all four classes in the training partition)

## Limitations

1. **Size**: This is a development dataset. For production models, larger labelled datasets are recommended.

2. **Speaker attribution lost**: The original speaker IDs are not included in the labelled dataset.

3. **ASR artifacts**: Texts are from automatic speech recognition; occasional errors or unnatural phrasing may occur.

4. **No keyword auto-labelling**: Labels are assigned by hand from the meaning of the utterance, not by matching keywords. This ensures the model learns semantic patterns, not brittle keyword triggers.

5. **Isolated utterances**: Each row is a single ASR utterance. Labels were
   assigned from the utterance text, using a short window of neighbouring
   utterances from the same meeting as context but not the full transcript or
   the audio. Many AMI utterances are disfluent fragments ("YEAH IT'S UH YEAH"),
   so a label is still the annotator's best reading of the isolated sentence,
   which is noisier than a context-aware judgement.

6. **Not class-balanced**: The corpus contains far more ordinary discussion than
   explicit decisions, so the labelled distribution is heavily skewed towards
   GENERAL_DISCUSSION. KEY_DECISION in particular is rare; per-class metrics for
   that label are unstable.

7. **Only 46 of the corpus's meetings**: The candidate pool is a sample (up to 14
   utterances per meeting, taken from the `train`, `validation` and `test` splits of
   the `ihm` configuration), so it is not a representative sample of the full AMI
   corpus and results should not be read as AMI-wide accuracy figures.

## Candidate Pool Provenance

- `ami_candidates.tsv` holds the 636 fetched AMI utterances (row index, corpus
  split, meeting id, speaker id, text) that were labelled by hand.
- `fetch_ami_candidates.py` queries the public HuggingFace datasets-server
  (`edinburghcstr/ami`, configuration `ihm`) and writes that TSV.
- `ami_intent_dev.jsonl` is generated from those rows and the hand-written label
  map (see below); the `example_id` field (`<meeting_id>:<row_idx>`) points back
  to the source row in `ami_candidates.tsv`, so every label can be checked
  against the fetched text.

## Label Map and Regeneration

The hand-assigned labels are tracked as data, not as throw-away script state:

- `ami_intent_labels.tsv` is the label map: one row per utterance,
  `example_id<TAB>label`, in candidate-pool order (636 rows plus a header).
- `build_ami_intent_dev.py` joins that map with `ami_candidates.tsv` and writes
  `ami_intent_dev.jsonl`. It is deterministic: running it on an unchanged label
  map reproduces the JSONL file byte for byte.
- The builder refuses to write unless every candidate row is labelled exactly
  once and every label is one of the four classes defined in
  `../../app/domain/intent.py`, so the map cannot drift away from the classes
  the model is trained on.

```bash
cd backend && ./.venv/Scripts/python.exe datasets/intent/build_ami_intent_dev.py
```

To change a label, edit the row in `ami_intent_labels.tsv` and re-run the
script above; never edit `ami_intent_dev.jsonl` by hand.

### Label review pass

The KEY_DECISION, ACTION_ITEM and QUESTION_BLOCKER labels were reviewed one by
one against the utterance text and its neighbouring rows in the candidate pool.
29 rows were re-labelled as GENERAL_DISCUSSION:

- 6 KEY_DECISION rows that were tentative proposals still under discussion
  ("MAYBE WE COULD DO..."), rationales or design statements rather than
  decisions, or explicitly deferred decisions.
- 12 ACTION_ITEM rows that carry no task or commitment (agenda statements,
  design suggestions, hedged "I propose" items still under discussion).
- 11 QUESTION_BLOCKER rows that are statements, truncated fragments or
  discarded speculations, with no question and no unresolved obstacle.

All 478 GENERAL_DISCUSSION rows were then reviewed the same way; 7 were
re-labelled:

- 5 as QUESTION_BLOCKER: an explicit question or a stated lack, uncertainty or
  limitation ("WE DON'T HAVE A PRODUCT NAME", "WE'RE NOT ACTUALLY SURE WHAT THE
  USER WANTS WITH IT", "WE CAN ONLY REALLY JUDGE THAT ONCE WE HAVE SOUND
  FILES").
- 2 as ACTION_ITEM: a concrete instruction or obligation ("PRINT IT ON BOTH BOTH
  PANES...", "YOU HAVE TO KEEP IT UNDER TWELVE EUROS").

The remaining QUESTION_BLOCKER rows each contain an explicit question or an
explicitly stated unresolved obstacle, risk or uncertainty, so they stay in
that class.

## Usage

```python
# run from backend/
from app.ml.intent_dataset import load_intent_dataset, split_intent_dataset

# Load the dataset
examples = load_intent_dataset("datasets/intent/ami_intent_dev.jsonl")

# Split by meeting (no leakage)
splits = split_intent_dataset(examples, seed=42)

# train_examples = splits.train
# validation_examples = splits.validation  
# test_examples = splits.test
```

## Model Training

Training is performed via CLI:

```bash
cd backend && ./.venv/Scripts/python.exe -m app.cli.train_intent \
    --dataset datasets/intent/ami_intent_dev.jsonl \
    --version v1.0.0 \
    --output-dir artifacts/intent
```

## Related Files

- `ami_intent_dev.jsonl` - This labelled dataset (generated, do not edit by hand)
- `ami_intent_labels.tsv` - The tracked hand-label map that generates it
- `build_ami_intent_dev.py` - Script that rebuilds the JSONL from the label map
- `ami_candidates.tsv` - The fetched candidate pool that was hand-labelled
- `fetch_ami_candidates.py` - Script that generated the candidate pool
- `../../app/ml/intent_dataset.py` - Dataset loading and validation
- `../../app/ml/intent_model.py` - Model training and evaluation
- `../../app/services/intent.py` - Inference service