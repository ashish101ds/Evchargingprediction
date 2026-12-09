"""Flask API for the AI Data Blind Spot Detector."""

from __future__ import annotations

import random
from io import BytesIO
from pathlib import Path
from typing import Any

import pandas as pd
from flask import Flask, jsonify, render_template, request
from pandas.api.types import is_numeric_dtype
from werkzeug.exceptions import RequestEntityTooLarge

app = Flask(__name__, template_folder=".")
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024

MAX_COLUMNS = 80
SENSITIVE_NAME_PARTS = (
    "age",
    "gender",
    "race",
    "ethnic",
    "sex",
    "region",
    "disab",
    "relig",
    "national",
    "language",
)
LEAKAGE_NAME_PARTS = (
    "leak",
    "future",
    "post_",
    "after_",
    "outcome",
    "result",
    "approved",
    "defaulted",
)


def _validate_frame(frame: pd.DataFrame) -> None:
    if frame.empty or len(frame) < 2:
        raise ValueError("The CSV must contain at least two data rows.")
    if len(frame.columns) < 2:
        raise ValueError("The CSV must contain at least two columns.")
    if len(frame.columns) > MAX_COLUMNS:
        raise ValueError(f"The CSV can contain at most {MAX_COLUMNS} columns.")
    if any(not str(column).strip() for column in frame.columns):
        raise ValueError("Every column must have a name.")


def _read_uploaded_csv() -> pd.DataFrame:
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        raise ValueError("Choose a CSV file to analyze.")
    if Path(uploaded.filename).suffix.lower() != ".csv":
        raise ValueError("Upload a .csv file.")
    try:
        frame = pd.read_csv(BytesIO(uploaded.read()))
    except (pd.errors.ParserError, UnicodeDecodeError, pd.errors.EmptyDataError) as error:
        raise ValueError("We couldn't read this CSV. Check its encoding and column structure.") from error
    _validate_frame(frame)
    return frame


def _json_value(value: Any) -> Any:
    if pd.isna(value):
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _positive_label(classes: list[str], counts: pd.Series) -> str:
    preferred = {"yes", "true", "1", "approved", "pass", "positive", "success"}
    for label in classes:
        if label.strip().lower() in preferred:
            return label
    return str(counts.idxmax())


def _analyze(frame: pd.DataFrame, target: str | None) -> dict[str, Any]:
    _validate_frame(frame)
    if target and target not in frame.columns:
        raise ValueError("The selected target column isn't in this dataset.")

    issues: list[dict[str, str]] = []

    def add_issue(severity: str, title: str, detail: str, metric: str) -> None:
        issues.append(
            {"severity": severity, "title": title, "detail": detail, "metric": metric}
        )

    rows, columns = frame.shape
    missing_by_column = frame.isna().sum()
    missing_cells = int(missing_by_column.sum())
    duplicate_rows = int(frame.duplicated().sum())
    features: list[dict[str, Any]] = []

    for name in frame.columns:
        series = frame[name]
        missing = int(missing_by_column[name])
        feature: dict[str, Any] = {
            "name": str(name),
            "type": "numeric" if is_numeric_dtype(series) else "categorical",
            "missing": missing,
            "missing_pct": round(missing / rows * 100, 1),
            "unique": int(series.nunique(dropna=True)),
        }
        if is_numeric_dtype(series):
            clean = series.dropna()
            feature["mean"] = round(float(clean.mean()), 2) if not clean.empty else None
            feature["min"] = round(float(clean.min()), 2) if not clean.empty else None
            feature["max"] = round(float(clean.max()), 2) if not clean.empty else None
        else:
            top = series.dropna().astype(str).value_counts().head(3)
            feature["top_values"] = [
                {"value": str(value), "count": int(count)}
                for value, count in top.items()
            ]
        features.append(feature)

        if missing:
            percentage = missing / rows * 100
            severity = "high" if percentage >= 20 else "medium" if percentage >= 5 else "low"
            add_issue(
                severity,
                f"Missing values in {name}",
                f"{missing:,} of {rows:,} rows ({percentage:.1f}%) have no value. "
                "Check whether missingness is concentrated in a particular group before choosing an imputation strategy.",
                f"{percentage:.1f}% missing",
            )
        identifier_name = any(
            token in str(name).lower()
            for token in ("_id", "uuid", "identifier", "record", "_key")
        )
        identifier_like = not is_numeric_dtype(series) or identifier_name
        if name != target and identifier_like and rows >= 20 and series.nunique(dropna=True) / rows >= 0.9:
            add_issue(
                "low",
                f"Possible identifier: {name}",
                "This column is almost unique per row. Identifiers can inflate model performance without helping it generalize.",
                f"{series.nunique(dropna=True) / rows * 100:.0f}% unique",
            )
        if name != target and any(part in str(name).lower() for part in LEAKAGE_NAME_PARTS):
            add_issue(
                "medium",
                f"Review possible target leakage: {name}",
                "The column name suggests it may contain a post-outcome or label-related value. Confirm it is available at prediction time.",
                "Review feature",
            )

    if missing_cells:
        add_issue(
            "medium" if missing_cells / (rows * columns) >= 0.05 else "low",
            "Incomplete dataset coverage",
            "Missing values across columns can make the analyzed population differ from the rows your model actually uses.",
            f"{missing_cells:,} empty cells",
        )
    if duplicate_rows:
        add_issue(
            "medium",
            "Duplicate records detected",
            f"{duplicate_rows:,} rows are exact duplicates. Duplicates may overweight repeated examples or leak across train/test splits.",
            f"{duplicate_rows:,} rows",
        )

    selected_target = target
    if not selected_target:
        selected_target = next(
            (
                str(column)
                for column in frame.columns
                if str(column).lower() in {"target", "label", "outcome", "approved", "class"}
            ),
            str(frame.columns[-1]),
        )

    target_series = frame[selected_target]
    target_counts = target_series.dropna().astype(str).value_counts()
    classes = list(target_counts.index)
    classification = 1 < len(classes) <= 12
    target_summary: dict[str, Any] = {
        "name": selected_target,
        "kind": "classification" if classification else "regression",
        "classes": [],
        "positive_label": None,
    }

    if classification:
        target_summary["classes"] = [
            {"label": str(label), "count": int(count), "share": round(count / max(1, int(target_counts.sum())) * 100, 1)}
            for label, count in target_counts.items()
        ]
        largest_share = float(target_counts.max() / target_counts.sum())
        positive_label = _positive_label(classes, target_counts)
        target_summary["positive_label"] = positive_label
        if largest_share >= 0.8:
            add_issue(
                "high" if largest_share >= 0.9 else "medium",
                "Target class imbalance",
                f"{largest_share:.1f}% of labeled rows belong to “{target_counts.idxmax()}”. "
                "Compare per-class recall and consider stratified splits or class-aware evaluation.",
                f"{largest_share * 100:.1f}% majority",
            )
        if int(target_counts.min()) < 20:
            add_issue(
                "medium",
                "Limited examples for a target class",
                f"The least represented target class has only {int(target_counts.min())} labeled rows, which can make evaluation unstable.",
                f"{int(target_counts.min())} rows",
            )
    elif target_series.dropna().nunique() <= 1:
        add_issue(
            "high",
            "Target has no usable variation",
            "The selected target has fewer than two distinct non-empty values, so it cannot support a meaningful prediction task.",
            "1 class",
        )

    numeric_columns = [
        str(column)
        for column in frame.select_dtypes(include="number").columns
        if column != selected_target
    ]
    for name in numeric_columns:
        series = frame[name].dropna()
        if len(series) < 8:
            continue
        q1, q3 = series.quantile([0.25, 0.75])
        spread = q3 - q1
        if spread <= 0:
            continue
        outlier_count = int(((series < q1 - 1.5 * spread) | (series > q3 + 1.5 * spread)).sum())
        outlier_share = outlier_count / len(series)
        if outlier_share >= 0.05:
            add_issue(
                "low" if outlier_share < 0.1 else "medium",
                f"Unusual values in {name}",
                f"{outlier_count:,} values ({outlier_share * 100:.1f}%) fall outside the 1.5× IQR range. "
                "Review these observations; statistical outliers are not automatically errors.",
                f"{outlier_share * 100:.1f}% outliers",
            )

    if len(numeric_columns) > 1:
        correlations = frame[numeric_columns].corr().abs()
        for left_index, left in enumerate(numeric_columns):
            for right in numeric_columns[left_index + 1 :]:
                correlation = correlations.loc[left, right]
                if pd.notna(correlation) and correlation >= 0.95:
                    add_issue(
                        "low",
                        f"Highly correlated features: {left} and {right}",
                        "These numeric features move together strongly. Check for redundant signals or duplicated measurements.",
                        f"r = {correlation:.2f}",
                    )

    group_dimensions: list[dict[str, Any]] = []
    positive_label = target_summary["positive_label"]
    for column in frame.columns:
        name = str(column)
        if name == selected_target:
            continue
        series = frame[name]
        is_sensitive_name = any(part in name.lower() for part in SENSITIVE_NAME_PARTS)
        unique_values = series.nunique(dropna=True)
        binned = is_sensitive_name and is_numeric_dtype(series)
        if binned and unique_values > 1:
            group_values = pd.qcut(series, q=min(4, unique_values), duplicates="drop")
        elif unique_values <= 12:
            group_values = series
        else:
            continue
        is_categorical = not is_numeric_dtype(series) or is_sensitive_name
        if not is_categorical:
            continue

        groups: list[dict[str, Any]] = []
        valid = pd.DataFrame(
            {"group": group_values, "target": frame[selected_target]}
        ).dropna()
        counts = valid["group"].astype(str).value_counts()
        rates: list[tuple[str, float, int]] = []
        for label, count in counts.items():
            subset = valid.loc[valid["group"].astype(str) == label, "target"]
            group: dict[str, Any] = {
                "label": str(label),
                "count": int(count),
                "share": round(count / max(1, len(valid)) * 100, 1),
                "positive_rate": None,
            }
            if classification and positive_label is not None:
                rate = float((subset.astype(str) == positive_label).mean())
                group["positive_rate"] = round(rate * 100, 1)
                rates.append((str(label), rate, int(count)))
            groups.append(group)

        group_dimensions.append(
            {
                "name": name,
                "sensitive_name": is_sensitive_name,
                "binned": binned,
                "groups": groups[:12],
            }
        )
        eligible_rates = [rate for _, rate, count in rates if count >= 10]
        if len(eligible_rates) >= 2:
            gap = max(eligible_rates) - min(eligible_rates)
            if gap >= 0.2:
                add_issue(
                    "high" if gap >= 0.35 else "medium",
                    f"Target outcome gap across {name}",
                    f"The largest difference in the observed positive-target rate is {gap * 100:.1f} percentage points "
                    "among groups with at least 10 rows. This is a screening signal, not proof of unfairness or causation.",
                    f"{gap * 100:.1f} pp gap",
                )

    group_dimensions.sort(key=lambda item: (not item["sensitive_name"], item["name"].lower()))

    severity_points = {"high": 18, "medium": 10, "low": 4}
    risk_score = min(100, sum(severity_points[issue["severity"]] for issue in issues))
    health_score = 100 - risk_score
    if health_score >= 85:
        risk_label = "Low blind-spot risk"
    elif health_score >= 65:
        risk_label = "Moderate blind-spot risk"
    else:
        risk_label = "Elevated blind-spot risk"

    preview = [
        {
            str(column): _json_value(value)
            for column, value in row.items()
        }
        for row in frame.head(8).to_dict(orient="records")
    ]
    return {
        "dataset": {"rows": rows, "columns": columns, "name": "Uploaded dataset"},
        "target": target_summary,
        "health_score": health_score,
        "risk_label": risk_label,
        "metrics": {
            "missing_cells": missing_cells,
            "missing_pct": round(missing_cells / (rows * columns) * 100, 1),
            "duplicate_rows": duplicate_rows,
            "issue_count": len(issues),
        },
        "issues": sorted(
            issues,
            key=lambda issue: ({"high": 0, "medium": 1, "low": 2}[issue["severity"]], issue["title"]),
        ),
        "features": features,
        "groups": group_dimensions[:8],
        "preview": preview,
    }


def _demo_frame() -> pd.DataFrame:
    rng = random.Random(2026)
    records: list[dict[str, Any]] = []
    for _ in range(480):
        region = rng.choices(
            ["North", "South", "East", "West", "Remote"],
            weights=[25, 25, 23, 22, 5],
        )[0]
        gender = rng.choices(["Woman", "Man", "Non-binary"], weights=[47, 49, 4])[0]
        age = rng.randint(21, 69)
        income = round(rng.gauss(68000, 22000), 2)
        credit_score = max(300, min(850, round(rng.gauss(675, 72))))
        requested_amount = round(rng.uniform(3000, 42000), 2)
        probability = 0.2 + (credit_score - 300) / 550 * 0.38 + min(income, 120000) / 120000 * 0.16
        probability -= 0.16 if region == "Remote" else 0
        probability -= 0.2 if gender == "Non-binary" else 0
        probability = min(0.94, max(0.04, probability))
        record: dict[str, Any] = {
            "age": age,
            "gender": gender,
            "region": region,
            "annual_income": income,
            "credit_score": credit_score,
            "requested_amount": requested_amount,
            "approved": "yes" if rng.random() < probability else "no",
        }
        for field in ("annual_income", "region", "gender"):
            if rng.random() < 0.035:
                record[field] = None
        records.append(record)

    frame = pd.DataFrame(records)
    return pd.concat([frame, frame.iloc[:8]], ignore_index=True)


@app.get("/")
def home():
    return render_template("index.html")


@app.get("/api/health")
def health():
    return jsonify({"status": "online"})


@app.post("/api/inspect")
def inspect_dataset():
    try:
        frame = _read_uploaded_csv()
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    columns = [str(column) for column in frame.columns]
    suggested_target = next(
        (
            column
            for column in columns
            if column.lower() in {"target", "label", "outcome", "approved", "class"}
        ),
        columns[-1],
    )
    return jsonify({"columns": columns, "suggested_target": suggested_target})


@app.post("/api/analyze")
def analyze_dataset():
    try:
        frame = _read_uploaded_csv()
        target = request.form.get("target") or None
        report = _analyze(frame, target)
        report["dataset"]["name"] = Path(request.files["file"].filename or "Uploaded dataset").name
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    return jsonify(report)


@app.get("/api/demo")
def analyze_demo():
    report = _analyze(_demo_frame(), "approved")
    report["dataset"]["name"] = "Credit approvals · synthetic demo"
    return jsonify(report)


@app.errorhandler(RequestEntityTooLarge)
def file_too_large(_error):
    return jsonify({"error": "This file is larger than 8 MB. Try a smaller CSV."}), 413


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
