"""
Soil report analysis (indicative only).

Rules used
----------
* Soil pH is classified using the widely used general pH classes
  (strongly acidic / acidic / near-neutral / alkaline).
* N, P, K, temperature, humidity and rainfall are compared against the
  typical range of the best-matching crop (ML training data, or the demo ranges when no model is installed).
  We deliberately do NOT label N/P/K as absolute "low/high" because
  laboratory thresholds depend on the test method, soil type and crop.
* No fertilizer quantities are prescribed.
"""
from recommender import recommend, FEATURES, FEATURE_LABELS, FEATURE_UNITS


def classify_ph(ph):
    if ph < 5.5:
        return "Strongly acidic", "warn", "Many crops struggle below about pH 5.5."
    if ph < 6.0:
        return "Moderately acidic", "info", "Suitable for acid-tolerant crops; others may need correction."
    if ph <= 7.5:
        return "Slightly acidic to near-neutral", "ok", "This range suits a wide variety of crops."
    if ph <= 8.5:
        return "Alkaline", "info", "Some nutrients can become less available in alkaline soil."
    return "Strongly alkaline", "warn", "Very high pH can limit nutrient availability."


NEXT_STEPS = {
    "below": {
        "N": "Nitrogen is below the typical range for the matched crop. A laboratory test can confirm this; options such as compost or legume rotation may help.",
        "P": "Phosphorus is below the typical range for the matched crop. Confirm with a laboratory test before adding any amendment.",
        "K": "Potassium is below the typical range for the matched crop. Confirm with a laboratory test before adding any amendment.",
        "ph": "pH is below the crop's range. Ask a local agricultural expert about suitable acidity correction.",
        "temperature": "Temperature is below the crop's comfortable range; consider sowing time or a cooler-season crop.",
        "humidity": "Humidity is below the crop's range; moisture management such as mulching may help.",
        "rainfall": "Rainfall is below the crop's range; supplementary irrigation may be needed.",
    },
    "above": {
        "N": "Nitrogen is above the typical range for the matched crop. Avoid adding more until a laboratory test confirms the need.",
        "P": "Phosphorus is above the typical range for the matched crop. Avoid adding more until a laboratory test confirms the need.",
        "K": "Potassium is above the typical range for the matched crop. Avoid adding more until a laboratory test confirms the need.",
        "ph": "pH is above the crop's range. Ask a local agricultural expert about options for alkaline soil.",
        "temperature": "Temperature is above the crop's comfortable range; heat stress is possible.",
        "humidity": "Humidity is above the crop's range; watch for fungal disease and ensure good drainage.",
        "rainfall": "Rainfall is above the crop's range; ensure good field drainage.",
    },
}


def analyze(values):
    """values: validated dict of floats. Returns structured analysis."""
    rec = recommend(values)
    ph_label, ph_level, ph_text = classify_ph(values["ph"])

    findings, steps = [], []
    for f in rec["factors"]:
        if f["status"] != "within" and f["range"][0] is not None:
            findings.append({
                "label": f["label"], "value": f["value"], "unit": f["unit"],
                "status": f["status"], "range": f["range"],
            })
            steps.append(NEXT_STEPS[f["status"]][f["feature"]])

    if not findings:
        summary = (f"All entered values fall inside the approximate range used for {rec['crop']}. "
                   "Conditions look broadly suitable.")
        level = "ok"
    elif len(findings) <= 2:
        summary = (f"Most values suit {rec['crop']}, but {len(findings)} value(s) fall outside its approximate range.")
        level = "info"
    else:
        summary = (f"{len(findings)} of 7 values fall outside the approximate range of the closest-matching crop "
                   f"({rec['crop']}). Conditions may need attention.")
        level = "warn"

    steps.append("Confirm these results with a laboratory soil report or a local agricultural expert.")

    return {
        "values": [
            {"key": k, "label": FEATURE_LABELS[k], "unit": FEATURE_UNITS[k], "value": values[k]}
            for k in FEATURES
        ],
        "summary": summary,
        "summary_level": level,
        "ph": {"label": ph_label, "level": ph_level, "text": ph_text},
        "findings": findings,
        "next_steps": steps,
        "recommendation": {
            "crop": rec["crop"], "score": rec["score"], "ranking": rec["ranking"],
            "image_key": rec["image_key"], "engine": rec.get("engine"), "warnings": rec.get("warnings", []),
        },
        "factors": rec["factors"],
        "how": (
            "pH is classified with general pH classes. The other values are compared with the typical range of the "
            "best-matching crop in the training data of the crop model."
            if rec.get("engine") == "ml" else
            "pH is classified with general pH classes. The other values are compared with approximate "
            "demo reference ranges for the best-matching crop, chosen by a rule-based scoring method "
            "(not a trained ML model)."
        ),
        "disclaimer": (
            "Results are indicative only. They are not laboratory-level and should be checked against "
            "a laboratory report or a local agricultural expert. No fertilizer quantities are prescribed."
        ),
    }
