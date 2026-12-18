import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import tensorflow as tf
from PIL import Image

from backend.database import db_connection


BASE_DIR = Path(__file__).resolve().parents[1]
MODEL_PATH = BASE_DIR / "ml" / "waste_classifier_finetuned.keras"
CLASS_NAMES_PATH = BASE_DIR / "ml" / "class_names.json"

IMAGE_SIZE = (160, 160)
MODEL_VERSION = "waste_classifier_finetuned_v1"
METHOD = "mobilenetv2_finetuned"


@lru_cache(maxsize=1)
def load_classifier():
    if not MODEL_PATH.is_file():
        raise FileNotFoundError("Waste classification model not found.")

    if not CLASS_NAMES_PATH.is_file():
        raise FileNotFoundError("Model class names file not found.")

    model = tf.keras.models.load_model(MODEL_PATH)

    with CLASS_NAMES_PATH.open("r", encoding="utf-8") as file:
        class_names = json.load(file)

    if not isinstance(class_names, list) or not class_names:
        raise ValueError("Invalid model class names.")

    if model.output_shape[-1] != len(class_names):
        raise ValueError("Model output does not match class names.")

    return model, class_names


def classify_image(image_path):
    model, class_names = load_classifier()

    with Image.open(image_path) as image:
        image = image.convert("RGB")
        image = image.resize(IMAGE_SIZE)

        image_array = np.asarray(image, dtype=np.float32)

    predictions = model.predict(
        np.expand_dims(image_array, axis=0),
        verbose=0
    )[0]

    predicted_index = int(np.argmax(predictions))
    predicted_name = class_names[predicted_index].strip().casefold()
    confidence = float(predictions[predicted_index])

    # Map model labels to the actual database categories.
    with db_connection() as connection:
        categories = connection.execute(
            "SELECT id, name FROM waste_categories"
        ).fetchall()

    category_lookup = {
        row["name"].strip().casefold(): row["id"]
        for row in categories
    }

    if predicted_name not in category_lookup:
        raise ValueError(
            f"Predicted category '{predicted_name}' "
            "does not exist in the database."
        )

    return {
        "category_id": category_lookup[predicted_name],
        "confidence": confidence,
        "method": METHOD,
        "model_version": MODEL_VERSION,
    }