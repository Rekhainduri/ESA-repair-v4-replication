"""Reproduces within-project CV, LOPO (unseen app), LOLO (unseen LLM),
simple/compile-first baselines, and feature importances on EXPERIMENTAL_DATASET.csv.
Requires NO Java runtime, NO target apps, and NO API key.
"""
from __future__ import annotations

import pathlib
import warnings
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    balanced_accuracy_score,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC
from sklearn.tree import DecisionTreeClassifier
from xgboost import XGBClassifier

warnings.filterwarnings("ignore")

ROOT = pathlib.Path(__file__).resolve().parent
DATA_CSV = ROOT / "data" / "EXPERIMENTAL_DATASET.csv"
OUT_DIR = ROOT / "results" / "ml_lopo_audit"
OUT_DIR.mkdir(parents=True, exist_ok=True)

FEATURES = [
    "code_char_length",
    "code_line_count",
    "assertion_count",
    "ui_open_count",
    "click_count",
    "setvalue_count",
    "sendkeys_count",
    "selector_id_count",
    "selector_xpath_count",
    "selector_css_count",
    "text_assertion_count",
    "selenide_usage_count",
    "selenium_usage_count",
    "junit_usage_count",
]

THREE_CLASSES = [
    "Runtime / Locator Error",
    "Compilation Error",
    "Runtime / Driver Error",
]


def make_binary_models(pos_weight: float):
    pre_scaled = ColumnTransformer(
        [("num", Pipeline([("imp", SimpleImputer(strategy="median")), ("sc", StandardScaler())]), FEATURES)]
    )
    pre_raw = ColumnTransformer([("num", SimpleImputer(strategy="median"), FEATURES)])
    return {
        "MajorityBaseline": DummyClassifier(strategy="most_frequent"),
        "LogisticRegression": Pipeline([("pre", pre_scaled), ("clf", LogisticRegression(max_iter=2000, class_weight="balanced", random_state=42))]),
        "DecisionTree": Pipeline([("pre", pre_raw), ("clf", DecisionTreeClassifier(class_weight="balanced", random_state=42))]),
        "SVM_RBF": Pipeline([("pre", pre_scaled), ("clf", SVC(kernel="rbf", probability=True, class_weight="balanced", random_state=42))]),
        "RandomForest": Pipeline([("pre", pre_raw), ("clf", RandomForestClassifier(n_estimators=300, class_weight="balanced", random_state=42, n_jobs=-1))]),
        "XGBoost": Pipeline([("pre", pre_raw), ("clf", XGBClassifier(n_estimators=250, max_depth=5, learning_rate=0.05, scale_pos_weight=pos_weight, eval_metric="logloss", random_state=42, n_jobs=-1))]),
    }


def make_multi_models():
    pre_scaled = ColumnTransformer(
        [("num", Pipeline([("imp", SimpleImputer(strategy="median")), ("sc", StandardScaler())]), FEATURES)]
    )
    pre_raw = ColumnTransformer([("num", SimpleImputer(strategy="median"), FEATURES)])
    return {
        "MajorityBaseline": DummyClassifier(strategy="most_frequent"),
        "LogisticRegression": Pipeline([("pre", pre_scaled), ("clf", LogisticRegression(max_iter=2000, class_weight="balanced", random_state=42))]),
        "DecisionTree": Pipeline([("pre", pre_raw), ("clf", DecisionTreeClassifier(class_weight="balanced", random_state=42))]),
        "SVM_RBF": Pipeline([("pre", pre_scaled), ("clf", SVC(kernel="rbf", class_weight="balanced", random_state=42))]),
        "RandomForest": Pipeline([("pre", pre_raw), ("clf", RandomForestClassifier(n_estimators=300, class_weight="balanced", random_state=42, n_jobs=-1))]),
        "XGBoost": Pipeline([("pre", pre_raw), ("clf", XGBClassifier(n_estimators=250, max_depth=5, learning_rate=0.05, eval_metric="mlogloss", random_state=42, n_jobs=-1))]),
    }


def eval_binary_split(df: pd.DataFrame, splits, split_names: list[str], tag: str) -> pd.DataFrame:
    rows = []
    neg = int((df["binary_label"] == 0).sum())
    pos = max(1, int((df["binary_label"] == 1).sum()))
    pos_weight = neg / pos
    X = df[FEATURES]
    y = df["binary_label"].astype(int).values

    for name in make_binary_models(pos_weight).keys():
        fold_metrics = []
        for sname, (tr, te) in zip(split_names, splits):
            y_tr, y_te = y[tr], y[te]
            if len(np.unique(y_te)) < 2:
                # e.g., BookStore has 0 positive tests in test fold
                roc, pr = np.nan, np.nan
            else:
                roc, pr = None, None
            clf = make_binary_models(pos_weight)[name]
            clf.fit(X.iloc[tr], y_tr)
            pred = clf.predict(X.iloc[te])
            if hasattr(clf, "predict_proba"):
                prob = clf.predict_proba(X.iloc[te])
                prob1 = prob[:, 1] if prob.shape[1] > 1 else np.zeros(len(te))
            else:
                prob1 = pred.astype(float)
            if roc is None:
                roc = roc_auc_score(y_te, prob1)
                pr = average_precision_score(y_te, prob1)
            fold_metrics.append({
                "fold": sname,
                "bal_acc": balanced_accuracy_score(y_te, pred),
                "precision": precision_score(y_te, pred, zero_division=0),
                "recall": recall_score(y_te, pred, zero_division=0),
                "f1": f1_score(y_te, pred, zero_division=0),
                "roc_auc": roc,
                "pr_auc": pr,
            })
        fm = pd.DataFrame(fold_metrics)
        rows.append({
            "regime": tag,
            "model": name,
            "balanced_accuracy_mean": round(float(fm["bal_acc"].mean()), 4),
            "precision_mean": round(float(fm["precision"].mean()), 4),
            "recall_mean": round(float(fm["recall"].mean()), 4),
            "f1_mean": round(float(fm["f1"].mean()), 4),
            "roc_auc_mean": round(float(fm["roc_auc"].mean(skipna=True)), 4),
            "pr_auc_mean": round(float(fm["pr_auc"].mean(skipna=True)), 4),
        })
    return pd.DataFrame(rows)


def eval_multi_split(df: pd.DataFrame, splits, split_names: list[str], tag: str) -> pd.DataFrame:
    rows = []
    label_map = {c: i for i, c in enumerate(THREE_CLASSES)}
    X = df[FEATURES]
    y = df["failure_taxonomy_label"].map(label_map).astype(int).values

    for name in make_multi_models().keys():
        fold_metrics = []
        for sname, (tr, te) in zip(split_names, splits):
            clf = make_multi_models()[name]
            clf.fit(X.iloc[tr], y[tr])
            pred = clf.predict(X.iloc[te])
            fold_metrics.append({
                "fold": sname,
                "accuracy": float((pred == y[te]).mean()),
                "bal_acc": balanced_accuracy_score(y[te], pred),
                "macro_f1": f1_score(y[te], pred, average="macro", zero_division=0),
                "weighted_f1": f1_score(y[te], pred, average="weighted", zero_division=0),
            })
        fm = pd.DataFrame(fold_metrics)
        rows.append({
            "regime": tag,
            "model": name,
            "accuracy_mean": round(float(fm["accuracy"].mean()), 4),
            "balanced_accuracy_mean": round(float(fm["bal_acc"].mean()), 4),
            "macro_f1_mean": round(float(fm["macro_f1"].mean()), 4),
            "weighted_f1_mean": round(float(fm["weighted_f1"].mean()), 4),
        })
    return pd.DataFrame(rows)


def main():
    df = pd.read_csv(DATA_CSV, low_memory=False)
    df["wf_group"] = df["project"].astype(str) + "::" + df["workflow_id"].astype(str)

    # 1. Binary task splits
    cv5 = StratifiedGroupKFold(n_splits=5)
    splits_wf = list(cv5.split(df, df["binary_label"], df["wf_group"]))
    names_wf = [f"fold_{i}" for i in range(5)]

    projects = sorted(df["project"].unique())
    splits_lopo = [(np.where(df["project"] != p)[0], np.where(df["project"] == p)[0]) for p in projects]

    llms = sorted(df["model_provider"].unique())
    splits_lolo = [(np.where(df["model_provider"] != m)[0], np.where(df["model_provider"] == m)[0]) for m in llms]

    # Compile-first realistic baseline: exclude Compilation Error rows
    df_compilable = df[df["failure_taxonomy_label"] != "Compilation Error"].reset_index(drop=True)
    splits_cf = list(cv5.split(df_compilable, df_compilable["binary_label"], df_compilable["wf_group"]))

    bin_all = pd.concat([
        eval_binary_split(df, splits_wf, names_wf, "within_project_5fold_wf_grouped"),
        eval_binary_split(df, splits_lopo, projects, "LOPO_unseen_project"),
        eval_binary_split(df, splits_lolo, llms, "LOLO_unseen_llm"),
        eval_binary_split(df_compilable, splits_cf, names_wf, "compile_first_5fold"),
    ], ignore_index=True)
    bin_all.to_csv(OUT_DIR / "binary_ml_benchmarks.csv", index=False)

    # 2. Multiclass 3-class task splits
    df3 = df[(df["binary_label"] == 0) & (df["failure_taxonomy_label"].isin(THREE_CLASSES))].reset_index(drop=True)
    m_splits_wf = list(cv5.split(df3, df3["failure_taxonomy_label"], df3["wf_group"]))
    m_splits_lopo = [(np.where(df3["project"] != p)[0], np.where(df3["project"] == p)[0]) for p in projects]
    m_splits_lolo = [(np.where(df3["model_provider"] != m)[0], np.where(df3["model_provider"] == m)[0]) for m in llms]

    multi_all = pd.concat([
        eval_multi_split(df3, m_splits_wf, names_wf, "within_project_5fold_wf_grouped"),
        eval_multi_split(df3, m_splits_lopo, projects, "LOPO_unseen_project"),
        eval_multi_split(df3, m_splits_lolo, llms, "LOLO_unseen_llm"),
    ], ignore_index=True)
    multi_all.to_csv(OUT_DIR / "multiclass_ml_benchmarks.csv", index=False)

    # 3. Feature importances (Random Forest)
    rf_bin = RandomForestClassifier(n_estimators=300, class_weight="balanced", random_state=42, n_jobs=-1)
    rf_bin.fit(df[FEATURES].fillna(0), df["binary_label"].astype(int))
    rf_mul = RandomForestClassifier(n_estimators=300, class_weight="balanced", random_state=42, n_jobs=-1)
    rf_mul.fit(df3[FEATURES].fillna(0), df3["failure_taxonomy_label"])
    fi = pd.DataFrame({
        "feature": FEATURES,
        "binary_rf_importance": np.round(rf_bin.feature_importances_, 4),
        "multiclass_rf_importance": np.round(rf_mul.feature_importances_, 4),
    }).sort_values("binary_rf_importance", ascending=False)
    fi.to_csv(OUT_DIR / "feature_importance.csv", index=False)

    print("Saved results to:", OUT_DIR)
    print("\n=== BINARY SUMMARY ===")
    print(bin_all.to_string(index=False))
    print("\n=== MULTICLASS SUMMARY ===")
    print(multi_all.to_string(index=False))


if __name__ == "__main__":
    main()
