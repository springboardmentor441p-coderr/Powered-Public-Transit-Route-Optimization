
# ============================================================
# 10. RETRAIN SELECTED MODEL
# ============================================================

print("\nRETRAINING SELECTED MODEL")
print("-" * 70)

final_model = Pipeline([
    ("preprocessor", create_preprocessor()),
    ("model", create_models()[best_model_name])
])

final_model.fit(
    X_combined,
    y_combined
)


# ============================================================
# 10A. SAVE FINAL TRAINED MODEL
# ============================================================

import joblib
from pathlib import Path

MODEL_DIR = Path("models")
MODEL_DIR.mkdir(parents=True, exist_ok=True)

MODEL_FILE = MODEL_DIR / "extra_trees_demand_model.joblib"

joblib.dump(final_model, MODEL_FILE)

print("Saved trained model:", MODEL_FILE)


# ============================================================
# 11. TEST EVALUATION
# ============================================================

X_test = test[FEATURES]
y_test = test[TARGET]

test_predictions = pd.Series(
    final_model.predict(X_test),
    index=test.index
)

# Baseline uses the exact same latest eligible observation
# that is supplied to the model.
baseline_predictions = test["demand_latest_available"]

model_metrics = calculate_metrics(
    y_test,
    test_predictions
)

baseline_metrics = calculate_metrics(
    y_test,
    baseline_predictions
)
