"""
Loads the trained crop model (models_store/crop_model.joblib) if it exists.

The model is replaceable: re-run tools/train_crop_model.py (same file names) or drop in your own
joblib with {"model": <sklearn classifier with predict_proba>, "features": [...]}.
If the file or scikit-learn is missing, available() is False and recommender.py falls back to the
labelled rule-based demo method. Nothing here pretends to be more than what was trained.
"""
import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODEL_FILE = ROOT / "models_store" / "crop_model.joblib"
METRICS_FILE = ROOT / "models_store" / "crop_model_metrics.json"

DISPLAY = {"kidneybeans": "Kidney beans", "mothbeans": "Moth beans", "mungbean": "Mung bean",
           "blackgram": "Black gram", "pigeonpeas": "Pigeon peas"}


def display_name(label):
    return DISPLAY.get(label, label.capitalize())


@lru_cache(maxsize=1)
def _load():
    try:
        import joblib
        bundle = joblib.load(MODEL_FILE)
        metrics = json.loads(METRICS_FILE.read_text()) if METRICS_FILE.exists() else {}
        return bundle["model"], bundle["features"], metrics
    except Exception:  # noqa: BLE001 - missing file, missing sklearn, corrupt file: fall back
        return None


def available():
    return _load() is not None


def metrics():
    loaded = _load()
    return loaded[2] if loaded else {}


def predict(values, top=5):
    """Return (ranking[(label, prob)], out_of_range[feature,...])."""
    model, features, m = _load()
    row = [[float(values[f]) for f in features]]
    proba = model.predict_proba(row)[0]
    order = sorted(range(len(proba)), key=lambda i: proba[i], reverse=True)[:top]
    ranking = [(str(model.classes_[i]), float(proba[i])) for i in order]
    ranges = m.get("training_ranges", {})
    outside = [f for f in features if f in ranges and not (ranges[f][0] <= values[f] <= ranges[f][1])]
    return ranking, outside
