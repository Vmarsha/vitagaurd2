"""
VitaGuard — Random Forest vs NEWS2 benchmark
===========================================

Compares the trained Random Forest with NEWS2 (the standard UK early-warning
score) on the SAME held-out test split used in train_expanded_model.py
(seed 42, 80/20 stratified), so no test sample was seen during training.

Task: detect a clinically abnormal patient (any class other than 0 "Normal").

Three scenarios are reported:
  A. Full vitals       — all 7 features measured (manual entry / bedside monitor)
  B. Hardware only     — what the ESP32 actually measures (HR, SpO2, temp).
                         BP/RR are replaced with the defaults the backend uses
                         (120/80, RR 16); NEWS2 is scored on the measured
                         parameters only.
  C. RF + rule guards  — scenario A, plus the false-alarm suppression rules in
                         ml_service.predict_risk (shows what the guards cost in
                         sensitivity).

Run from the backend folder:
    python evaluate_news2_vs_ml.py

Outputs (in results/news2_benchmark/):
    news2_vs_ml_metrics.csv, news2_vs_ml_metrics.md, roc_news2_vs_ml.png

IMPORTANT for the paper: the labels come from the same synthetic generator
the Random Forest was trained on, so the RF has a built-in advantage. NEWS2 was
never fitted to these labels. Report this as a limitation, and treat the
comparison as a sanity check rather than proof of clinical superiority.
"""
from pathlib import Path
import warnings

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import (roc_auc_score, average_precision_score, roc_curve,
                             confusion_matrix)
from sklearn.model_selection import train_test_split

from train_expanded_model import generate_comprehensive_dataset, FEATURE_COLS
from news2 import calculate_news2, f_to_c

warnings.filterwarnings("ignore")
HERE = Path(__file__).parent
OUT = HERE / "results" / "news2_benchmark"
HW_DEFAULTS = {"respiratory_rate": 16.0, "blood_pressure_systolic": 120.0,
               "blood_pressure_diastolic": 80.0}


def news2_scores(df: pd.DataFrame, hardware_only: bool = False) -> np.ndarray:
    out = []
    for r in df.itertuples(index=False):
        out.append(calculate_news2(
            respiratory_rate=None if hardware_only else r.respiratory_rate,
            spo2=r.spo2,
            systolic_bp=None if hardware_only else r.blood_pressure_systolic,
            heart_rate=r.heart_rate,
            temperature_c=f_to_c(r.temperature),
        )["score"])
    return np.array(out)


def news2_any_red(df: pd.DataFrame, hardware_only: bool = False) -> np.ndarray:
    """NEWS2 trigger: total >= 5 OR any single parameter scoring 3."""
    out = []
    for r in df.itertuples(index=False):
        res = calculate_news2(
            respiratory_rate=None if hardware_only else r.respiratory_rate,
            spo2=r.spo2,
            systolic_bp=None if hardware_only else r.blood_pressure_systolic,
            heart_rate=r.heart_rate,
            temperature_c=f_to_c(r.temperature))
        out.append(res["risk"] != "LOW")
    return np.array(out)


def binary_metrics(name, y_true, y_pred, y_score=None):
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    sens = tp / (tp + fn) if tp + fn else 0
    spec = tn / (tn + fp) if tn + fp else 0
    ppv = tp / (tp + fp) if tp + fp else 0
    f1 = 2 * ppv * sens / (ppv + sens) if ppv + sens else 0
    row = {"method": name, "sensitivity": sens, "specificity": spec, "ppv": ppv,
           "f1": f1, "missed_abnormal (FN)": int(fn), "false_alarms (FP)": int(fp)}
    if y_score is not None:
        row["auroc"] = roc_auc_score(y_true, y_score)
        row["auprc"] = average_precision_score(y_true, y_score)
    return row


def rf_with_guards(model, X: pd.DataFrame) -> np.ndarray:
    """Model prediction + the false-alarm guards from ml_service."""
    from ml_service import CONDITION_MAP, apply_false_alarm_guards
    preds = model.predict(X)
    abnormal = []
    for cls, r in zip(preds, X.to_dict("records")):
        condition, risk, dept = CONDITION_MAP.get(int(cls), ("Unknown", "UNKNOWN", "General Medicine"))
        _, risk, _, _, _ = apply_false_alarm_guards(condition, risk, dept, r)
        abnormal.append(risk != "LOW")
    return np.array(abnormal)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    X, y, cohorts = generate_comprehensive_dataset()
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.20, random_state=42, stratify=y)
    X_test = X_test.reset_index(drop=True)
    y_bin = (y_test != 0).astype(int)

    model = joblib.load(HERE / "models" / "model.pkl")
    classes = list(model.classes_)
    normal_idx = classes.index(0)

    print(f"Test set: {len(X_test)} samples, {y_bin.sum()} abnormal / {(1 - y_bin).sum()} normal")
    multi_acc = (model.predict(X_test[FEATURE_COLS]) == y_test).mean()
    print(f"RF 5-class accuracy on test split: {multi_acc * 100:.2f}% "
          "(should match model_metadata.json)")

    rows = []
    curves = {}

    # ---- Scenario A: full vitals -------------------------------------------
    p_abn = 1 - model.predict_proba(X_test[FEATURE_COLS])[:, normal_idx]
    rf_pred = (model.predict(X_test[FEATURE_COLS]) != 0).astype(int)
    n2 = news2_scores(X_test)
    rows.append({"scenario": "A. Full vitals", **binary_metrics("Random Forest", y_bin, rf_pred, p_abn)})
    rows.append({"scenario": "A. Full vitals", **binary_metrics("NEWS2 >= 5", y_bin, (n2 >= 5).astype(int), n2)})
    rows.append({"scenario": "A. Full vitals", **binary_metrics("NEWS2 >= 5 or any 3", y_bin, news2_any_red(X_test).astype(int), n2)})
    curves["RF (full vitals)"] = roc_curve(y_bin, p_abn)
    curves["NEWS2 (full vitals)"] = roc_curve(y_bin, n2)

    # ---- Scenario B: hardware only -----------------------------------------
    X_hw = X_test.copy()
    for k, v in HW_DEFAULTS.items():
        X_hw[k] = v
    p_hw = 1 - model.predict_proba(X_hw[FEATURE_COLS])[:, normal_idx]
    rf_hw = (model.predict(X_hw[FEATURE_COLS]) != 0).astype(int)
    n2_hw = news2_scores(X_test, hardware_only=True)
    rows.append({"scenario": "B. Hardware only (HR, SpO2, temp)", **binary_metrics("Random Forest (BP/RR defaulted)", y_bin, rf_hw, p_hw)})
    rows.append({"scenario": "B. Hardware only (HR, SpO2, temp)", **binary_metrics("Partial NEWS2 >= 5 or any 3", y_bin, news2_any_red(X_test, True).astype(int), n2_hw)})
    curves["RF (hardware only)"] = roc_curve(y_bin, p_hw)
    curves["Partial NEWS2 (hardware only)"] = roc_curve(y_bin, n2_hw)

    # ---- Scenario C: RF + guards -------------------------------------------
    guarded = rf_with_guards(model, X_test[FEATURE_COLS]).astype(int)
    rows.append({"scenario": "C. RF + false-alarm guards", **binary_metrics("RF + guards", y_bin, guarded)})

    # ---- Emergency class: are the sickest patients caught? -----------------
    emerg = y_test == 4
    rf_classes = model.predict(X_test[FEATURE_COLS])
    print("\nSickest class (4: Critical Multi-Organ Risk), n =", int(emerg.sum()))
    print(f"  RF flags as abnormal : {(rf_classes[emerg] != 0).mean() * 100:.1f}%")
    print(f"  RF + guards abnormal : {guarded[emerg].mean() * 100:.1f}%")
    print(f"  NEWS2 >= 7 (high)    : {(n2[emerg] >= 7).mean() * 100:.1f}%")
    print(f"  NEWS2 >= 5           : {(n2[emerg] >= 5).mean() * 100:.1f}%")

    df = pd.DataFrame(rows)
    num = df.select_dtypes("number").columns
    df[num] = df[num].round(4)
    df.to_csv(OUT / "news2_vs_ml_metrics.csv", index=False)
    (OUT / "news2_vs_ml_metrics.md").write_text(df.to_markdown(index=False) if hasattr(df, "to_markdown") else df.to_string(index=False))
    print("\n" + df.to_string(index=False))

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(6, 5))
        styles = {"RF (full vitals)": ("#2563eb", "-"), "NEWS2 (full vitals)": ("#dc2626", "-"),
                  "RF (hardware only)": ("#2563eb", "--"), "Partial NEWS2 (hardware only)": ("#dc2626", "--")}
        scores = {"RF (full vitals)": p_abn, "NEWS2 (full vitals)": n2,
                  "RF (hardware only)": p_hw, "Partial NEWS2 (hardware only)": n2_hw}
        for name, (fpr, tpr, _) in curves.items():
            c, ls = styles[name]
            ax.plot(fpr, tpr, color=c, linestyle=ls,
                    label=f"{name} (AUC {roc_auc_score(y_bin, scores[name]):.3f})")
        ax.plot([0, 1], [0, 1], color="#9ca3af", linewidth=0.8)
        ax.set_xlabel("False positive rate (1 - specificity)")
        ax.set_ylabel("True positive rate (sensitivity)")
        ax.set_title("Detecting abnormal patients: Random Forest vs NEWS2")
        ax.legend(fontsize=8, loc="lower right")
        fig.tight_layout()
        fig.savefig(OUT / "roc_news2_vs_ml.png", dpi=200)
        print(f"\nSaved ROC plot -> {OUT / 'roc_news2_vs_ml.png'}")
    except ImportError:
        print("matplotlib not installed; skipped ROC plot")

    print(f"Saved metrics -> {OUT}")


if __name__ == "__main__":
    main()
