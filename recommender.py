"""
Crop recommendation module.

Two engines, chosen automatically and always LABELLED in the response (`engine` / `method`):
  * "ml"    - Random Forest trained by tools/train_crop_model.py (services/crop_model.py), used when
              models_store/crop_model.joblib exists.
  * "rules" - the original rule-based demonstration scoring below. NOT machine learning.
`recommend()` keeps the original return shape so the pages and tests keep working.

--- original notes on the rule-based demo engine ---

How it works
------------
Each crop has an approximate "comfortable range" for N, P, K, pH, temperature,
humidity and rainfall. For a set of user inputs we score every crop by how many
inputs fall inside its range (with partial credit for values close to the range)
and recommend the best-scoring crop.

IMPORTANT
---------
* The ranges below are rough, simplified values for demonstration only. They are
  NOT authoritative agronomic recommendations and have not been validated
  against a dataset. Replace them with a trained model for real use.
* To plug in a real ML model later (e.g. scikit-learn Random Forest trained on
  a crop-recommendation dataset), keep the function signature of `recommend()`
  and return the same dictionary shape.
"""

METHOD_NAME = "Rule-based demo scoring (not a trained ML model)"

from services import crop_model  # noqa: E402

FEATURES = ["N", "P", "K", "ph", "temperature", "humidity", "rainfall"]

FEATURE_LABELS = {
    "N": "Nitrogen (N)",
    "P": "Phosphorus (P)",
    "K": "Potassium (K)",
    "ph": "Soil pH",
    "temperature": "Temperature",
    "humidity": "Humidity",
    "rainfall": "Rainfall",
}

FEATURE_UNITS = {
    "N": "mg/kg",
    "P": "mg/kg",
    "K": "mg/kg",
    "ph": "",
    "temperature": "°C",
    "humidity": "%",
    "rainfall": "mm",
}

# Valid input limits (used for validation on both client and server)
LIMITS = {
    "N": (0, 300),
    "P": (0, 300),
    "K": (0, 300),
    "ph": (0, 14),
    "temperature": (-5, 55),
    "humidity": (0, 100),
    "rainfall": (0, 5000),
}

# Approximate demo ranges: feature -> (low, high)
CROPS = {
    "Wheat": {
        "N": (60, 140), "P": (30, 70), "K": (20, 60), "ph": (6.0, 7.5),
        "temperature": (12, 25), "humidity": (40, 70), "rainfall": (400, 900),
        "note": "A cool-season cereal that prefers moderate rainfall and near-neutral soil.",
    },
    "Rice": {
        "N": (60, 120), "P": (30, 70), "K": (30, 60), "ph": (5.5, 7.0),
        "temperature": (22, 32), "humidity": (70, 95), "rainfall": (1000, 2500),
        "note": "A warm-season crop that thrives in humid conditions with plenty of water.",
    },
    "Maize": {
        "N": (60, 120), "P": (30, 70), "K": (30, 60), "ph": (5.8, 7.2),
        "temperature": (18, 30), "humidity": (50, 80), "rainfall": (500, 1100),
        "note": "A versatile warm-season cereal that needs good nitrogen and moderate rain.",
    },
    "Soybean": {
        "N": (10, 60), "P": (30, 70), "K": (30, 80), "ph": (6.0, 7.0),
        "temperature": (20, 30), "humidity": (50, 80), "rainfall": (500, 1000),
        "note": "A legume that fixes some of its own nitrogen and likes near-neutral soil.",
    },
    "Chickpea": {
        "N": (10, 50), "P": (40, 80), "K": (30, 70), "ph": (6.0, 8.0),
        "temperature": (15, 28), "humidity": (30, 60), "rainfall": (300, 700),
        "note": "A hardy, drought-tolerant legume suited to drier, cooler conditions.",
    },
    "Cotton": {
        "N": (80, 140), "P": (30, 70), "K": (30, 70), "ph": (5.8, 8.0),
        "temperature": (21, 35), "humidity": (40, 75), "rainfall": (600, 1200),
        "note": "A heat-loving fibre crop that needs a long warm growing season.",
    },
}

# Photograph per crop is configured in static/js or templates via IMAGE_KEYS.
IMAGE_KEYS = {
    "Wheat": "crop_wheat", "Rice": "crop_rice", "Maize": "crop_maize",
    "Soybean": "crop_soybean", "Chickpea": "crop_chickpea", "Cotton": "crop_cotton",
}


def validate(values):
    """Return (clean_values, errors). Values must be numeric and within LIMITS."""
    clean, errors = {}, {}
    for key in FEATURES:
        raw = values.get(key)
        if raw is None or str(raw).strip() == "":
            errors[key] = f"{FEATURE_LABELS[key]} is required."
            continue
        try:
            num = float(raw)
        except (TypeError, ValueError):
            errors[key] = f"{FEATURE_LABELS[key]} must be a number."
            continue
        if num != num or num in (float("inf"), float("-inf")):
            errors[key] = f"{FEATURE_LABELS[key]} must be a valid number."
            continue
        lo, hi = LIMITS[key]
        if not (lo <= num <= hi):
            errors[key] = f"{FEATURE_LABELS[key]} must be between {lo} and {hi}."
            continue
        clean[key] = num
    return clean, errors


def _fit(value, low, high):
    """1.0 inside the range, decaying to 0 within one range-width outside it."""
    if low <= value <= high:
        return 1.0
    width = max(high - low, 1e-9)
    dist = (low - value) if value < low else (value - high)
    return max(0.0, 1.0 - dist / width)


def feature_status(value, low, high):
    if low <= value <= high:
        return "within"
    return "below" if value < low else "above"


def recommend_rules(values):
    """
    Rule-based demo engine. values: dict with keys N, P, K, ph, temperature, humidity, rainfall (floats).
    Returns a dict:
      crop, score (0-100), explanation, method, ranking [...], factors [...]
    """
    scored = []
    for name, spec in CROPS.items():
        fits = {f: _fit(values[f], *spec[f]) for f in FEATURES}
        total = sum(fits.values()) / len(FEATURES)
        scored.append((name, total, fits))
    scored.sort(key=lambda t: t[1], reverse=True)

    best_name, best_score, best_fits = scored[0]
    spec = CROPS[best_name]

    factors = []
    for f in FEATURES:
        low, high = spec[f]
        factors.append({
            "feature": f,
            "label": FEATURE_LABELS[f],
            "unit": FEATURE_UNITS[f],
            "value": values[f],
            "range": [low, high],
            "status": feature_status(values[f], low, high),
            "fit": round(best_fits[f], 2),
        })

    matched = [x["label"] for x in factors if x["status"] == "within"]
    off = [x["label"] for x in factors if x["status"] != "within"]
    explanation = f"{spec['note']} "
    if matched:
        explanation += "Inputs inside its approximate range: " + ", ".join(matched) + ". "
    if off:
        explanation += "Inputs outside its range: " + ", ".join(off) + "."

    return {
        "engine": "rules",
        "crop": best_name,
        "score": round(best_score * 100),
        "explanation": explanation.strip(),
        "method": METHOD_NAME,
        "image_key": IMAGE_KEYS[best_name],
        "ranking": [{"crop": n, "score": round(s * 100)} for n, s, _ in scored],
        "factors": factors,
        "disclaimer": (
            "Demonstration method using simplified reference ranges. "
            "Not a trained model and not a substitute for local agricultural advice."
        ),
    }


# --------------------------------------------------------------------------- ML engine + dispatcher
ML_IMAGE_KEYS = {"rice": "crop_rice", "maize": "crop_maize", "chickpea": "crop_chickpea", "cotton": "crop_cotton"}


def recommend_ml(values):
    ranking, outside = crop_model.predict(values)
    m = crop_model.metrics()
    label, prob = ranking[0]
    prof = m.get("crop_profiles", {}).get(label, {})
    factors = []
    for f in FEATURES:
        low, high = prof.get(f, [None, None])
        status = "within" if low is None else feature_status(values[f], low, high)
        factors.append({"feature": f, "label": FEATURE_LABELS[f], "unit": FEATURE_UNITS[f], "value": values[f],
                        "range": [low, high], "status": status, "fit": 1.0 if status == "within" else 0.0})
    name = crop_model.display_name(label)
    warnings = [f"{FEATURE_LABELS[f]} is outside the range the model was trained on "
                f"({m['training_ranges'][f][0]:g} to {m['training_ranges'][f][1]:g}); treat this result with caution."
                for f in outside]
    off = [x["label"] for x in factors if x["status"] != "within"]
    expl = (f"The model rates {name} as the best match for these values. "
            "The ranges shown are the typical values (5th to 95th percentile) of this crop in the training data.")
    if off:
        expl += " Inputs outside that typical range: " + ", ".join(off) + "."
    acc = m.get("holdout_accuracy")
    return {
        "engine": "ml",
        "crop": name,
        "score": round(prob * 100),
        "explanation": expl,
        "method": (f"{m.get('algorithm', 'Machine-learning classifier')} trained on {m.get('rows', '?')} samples of a public "
                   f"crop dataset ({len(m.get('classes', []))} crops). Hold-out accuracy on that dataset: "
                   f"{acc * 100:.1f}%" if acc else "Machine-learning classifier"),
        "image_key": ML_IMAGE_KEYS.get(label),
        "ranking": [{"crop": crop_model.display_name(c), "score": round(p * 100)} for c, p in ranking],
        "factors": factors,
        "warnings": warnings,
        "disclaimer": ("The score is the model's confidence, not a guarantee. The training data is a public dataset and may "
                       "not reflect your local soil, season or market. Confirm with a local agricultural expert."),
    }


def recommend(values):
    """Dispatcher: ML model when available, otherwise the labelled rule-based demo."""
    if crop_model.available():
        return recommend_ml(values)
    return recommend_rules(values)
