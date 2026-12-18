"""Small explainable Naive Bayes baseline trained from verified report labels.

This uses no fabricated training examples. It returns an unavailable result until
the live database contains enough human-reviewed descriptions and categories.
It classifies report text, not image pixels; an image model needs a labeled image
dataset and a separately validated model artifact.
"""

import math
import re
from collections import Counter, defaultdict

TOKEN_RE = re.compile(r"[a-z0-9]{2,}", re.IGNORECASE)
MIN_TRAINING_REPORTS = 20
MIN_PER_CATEGORY = 3


def _tokens(text):
    return TOKEN_RE.findall((text or "").casefold())


def classify_report_text(connection, text):
    tokens = _tokens(text)
    if len(tokens) < 2:
        return {"status": "insufficient_input", "method": "naive_bayes_text_v1"}

    rows = connection.execute(
        """SELECT w.description, w.category_id, c.name, c.recyclable
             FROM waste_records w JOIN waste_categories c ON c.id = w.category_id
            WHERE w.status IN ('verified', 'collected')
              AND w.description IS NOT NULL AND trim(w.description) != ''"""
    ).fetchall()
    class_docs = Counter()
    word_counts = defaultdict(Counter)
    class_tokens = Counter()
    category_meta = {}
    for row in rows:
        category_id = int(row["category_id"])
        words = _tokens(row["description"])
        if not words:
            continue
        class_docs[category_id] += 1
        word_counts[category_id].update(words)
        class_tokens[category_id] += len(words)
        category_meta[category_id] = {"name": row["name"], "recyclable": bool(row["recyclable"])}

    categories = [cid for cid, count in class_docs.items() if count >= MIN_PER_CATEGORY]
    trained_docs = sum(class_docs[cid] for cid in categories)
    if trained_docs < MIN_TRAINING_REPORTS or len(categories) < 2:
        return {
            "status": "insufficient_training_data",
            "method": "naive_bayes_text_v1",
            "training_reports": trained_docs,
            "minimum_training_reports": MIN_TRAINING_REPORTS,
            "minimum_categories": 2,
        }

    vocabulary = set()
    for cid in categories:
        vocabulary.update(word_counts[cid].keys())
    vocab_size = max(1, len(vocabulary))
    log_scores = {}
    for cid in categories:
        log_prob = math.log(class_docs[cid] / trained_docs)
        denominator = class_tokens[cid] + vocab_size
        for token in tokens:
            log_prob += math.log((word_counts[cid][token] + 1) / denominator)
        log_scores[cid] = log_prob

    max_score = max(log_scores.values())
    exp_scores = {cid: math.exp(score - max_score) for cid, score in log_scores.items()}
    total = sum(exp_scores.values())
    best_id = max(exp_scores, key=exp_scores.get)
    confidence = exp_scores[best_id] / total
    return {
        "status": "classified",
        "category_id": best_id,
        "category": category_meta[best_id]["name"],
        "recyclable": category_meta[best_id]["recyclable"],
        "confidence": round(confidence, 4),
        "training_reports": trained_docs,
        "method": "naive_bayes_text_v1",
    }
