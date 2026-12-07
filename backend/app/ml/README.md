# Machine Learning Models

This directory contains ML model implementations for the Smart Audio Meeting Intelligence Engine.

## Available Models

### Intent Classification (`intent_*.py`)
- **Purpose**: Sentence-level meeting intent classification
- **Labels**: ACTION_ITEM, KEY_DECISION, QUESTION_BLOCKER, GENERAL_DISCUSSION
- **Default backend**: TF-IDF + LogisticRegression
- **Optional backend**: Fine-tuned DistilBERT
- **Dataset**: AMI Meeting Corpus (CC BY 4.0)

### Sentiment Analysis (`sentiment_*.py`)
- **Purpose**: Speaker-level sentiment and engagement analysis
- **Sentiment classes**: positive, neutral, negative
- **Model**: cardiffnlp/twitter-roberta-base-sentiment-latest
- **Engagement metrics**: Speaking time, turn count, talk-time percentage
- **Documentation**: https://huggingface.co/cardiffnlp/twitter-roberta-base-sentiment-latest

## Model Documentation

### Label Mapping (cardiffnlp/twitter-roberta-base-sentiment-latest)

| Model Output | Sentiment |
|--------------|-----------|
| LABEL_0      | negative  |
| LABEL_1      | neutral   |
| LABEL_2      | positive  |

### Engagement Metrics

Each speaker receives:
- `total_speaking_time_ms`: Cumulative speaking duration
- `total_talk_time_percent`: Percentage of meeting time spoken
- `turn_count`: Number of speaking turns
- `avg_turn_duration_ms`: Average duration per turn
- `sentiment_distribution`: Count of positive/neutral/negative predictions
- `sentiment_timeline`: Chronological list of predictions

### Important Notes

1. **Not psychological diagnosis**: Sentiment is an approximate NLP signal, not a verified psychological or emotional diagnosis.

2. **Speaking time ≠ engagement**: Do not claim that speaking time alone proves engagement.

3. **Silence is not negative**: Missing segments (silence/pauses) are not treated as negative sentiment.

4. **Unknown speakers**: When speaker identity cannot be determined, they are assigned generic IDs.

5. **Configurable model**: The model name and device can be changed via configuration.

## Configuration

Model settings are in `app/core/config.py`:

- `sentiment_model_name`: HuggingFace model identifier
- `sentiment_device`: "auto", "cpu", or "cuda"
- `sentiment_confidence_threshold`: Minimum confidence for inclusion
- `sentiment_cache_dir`: Optional local cache directory