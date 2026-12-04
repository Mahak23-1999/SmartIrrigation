"""
Train the crop recommendation model.

    python tools/train_crop_model.py            # uses data/crop_recommendation.csv

Writes models_store/crop_model.joblib and models_store/crop_model_metrics.json.
The metrics (hold-out accuracy and 5-fold cross-validation) are what the app displays: nothing else
is claimed about accuracy. Replace the CSV with your own data and re-run to retrain.
"""
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score
from sklearn.model_selection import StratifiedKFold, cross_val_score, train_test_split

ROOT = Path(__file__).resolve().parent.parent
FEATURES = ["N", "P", "K", "ph", "temperature", "humidity", "rainfall"]
csv = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "crop_recommendation.csv"

df = pd.read_csv(csv)
df.columns = [c.strip() for c in df.columns]
missing = [c for c in FEATURES + ["label"] if c not in df.columns]
if missing:
    raise SystemExit(f"CSV is missing columns: {missing}")
df = df.dropna(subset=FEATURES + ["label"])
X, y = df[FEATURES].values, df["label"].str.strip().str.lower().values

X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, stratify=y, random_state=42)
clf = RandomForestClassifier(n_estimators=300, random_state=42, n_jobs=-1)
clf.fit(X_tr, y_tr)
holdout = accuracy_score(y_te, clf.predict(X_te))
cv = cross_val_score(RandomForestClassifier(n_estimators=150, random_state=42, n_jobs=-1), X, y,
                     cv=StratifiedKFold(5, shuffle=True, random_state=42))
final = RandomForestClassifier(n_estimators=300, random_state=42, n_jobs=-1).fit(X, y)

profiles = {}
for crop, g in df.assign(label=df["label"].str.strip().str.lower()).groupby("label"):
    profiles[crop] = {f: [round(float(np.percentile(g[f], 5)), 1), round(float(np.percentile(g[f], 95)), 1)] for f in FEATURES}

out = ROOT / "models_store"
out.mkdir(exist_ok=True)
joblib.dump({"model": final, "features": FEATURES}, out / "crop_model.joblib", compress=3)
metrics = {
    "algorithm": "RandomForestClassifier (300 trees)",
    "dataset_file": csv.name, "rows": int(len(df)), "classes": sorted(profiles),
    "holdout_accuracy": round(float(holdout), 4), "cv_accuracy_mean": round(float(cv.mean()), 4),
    "cv_accuracy_std": round(float(cv.std()), 4),
    "training_ranges": {f: [float(df[f].min()), float(df[f].max())] for f in FEATURES},
    "crop_profiles": profiles,
    "feature_importance": {f: round(float(v), 4) for f, v in zip(FEATURES, final.feature_importances_)},
    "notes": "Public crop-recommendation dataset (7 features, 22 crops). Scores are model confidence, not real-world yield accuracy.",
}
(out / "crop_model_metrics.json").write_text(json.dumps(metrics, indent=2))
print(f"rows={len(df)} classes={len(profiles)} holdout={holdout:.3f} cv={cv.mean():.3f}+-{cv.std():.3f}")
