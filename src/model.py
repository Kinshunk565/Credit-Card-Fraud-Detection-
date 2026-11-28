"""
Machine Learning Model module for Credit Card Fraud Detection.

This module handles:
1. Realistic synthetic transaction data generation mimicking Kaggle credit card fraud rates (~0.2%).
2. Feature engineering for payment risk factors (temporal, spatial, category, amount scaling).
3. Supervised classification with explicit class imbalance handling (class_weight='balanced_subsample').
4. Comprehensive model evaluation (ROC-AUC, Precision, Recall, PR-AUC).
5. Model persistence and inference pipeline.
"""

import json
import logging
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    average_precision_score,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

import config

logger = logging.getLogger(__name__)

# Known high-risk merchant categories in payment systems
HIGH_RISK_CATEGORIES = {"electronics", "crypto_giftcards", "jewelry", "wire_transfer", "gambling"}
LOW_RISK_CATEGORIES = {"grocery", "pharmacy", "utility", "transit", "bookstore"}

# Inferred merchant categories from common brand names
MERCHANT_CATEGORY_MAPPING = {
    "amazon": "ecommerce_general",
    "apple": "electronics",
    "best buy": "electronics",
    "steam": "digital_gaming",
    "walmart": "grocery",
    "target": "retail",
    "uber": "rideshare",
    "starbucks": "food_beverage",
    "binance": "crypto_giftcards",
    "coinbase": "crypto_giftcards",
    "shell": "gas_station",
    "chevron": "gas_station",
    "rolex boutique": "jewelry",
    "western union": "wire_transfer",
    "pharmacy": "pharmacy",
    "cvs": "pharmacy",
}

# Known location risk classifications
HIGH_RISK_REGIONS = {"NG", "RU", "RO", "UA", "VN", "UNKNOWN"}
STANDARD_INTL_REGIONS = {"GB", "CA", "FR", "DE", "JP", "AU"}


def infer_merchant_category(merchant_name: str) -> str:
    """Infer merchant category from merchant name."""
    if not merchant_name:
        return "other"
    m_lower = merchant_name.lower().strip()
    for key, cat in MERCHANT_CATEGORY_MAPPING.items():
        if key in m_lower:
            return cat
    if any(k in m_lower for k in ["tech", "gadget", "pc", "mobile"]):
        return "electronics"
    if any(k in m_lower for k in ["cafe", "coffee", "restaurant", "grill", "bistro", "diner"]):
        return "food_beverage"
    if any(k in m_lower for k in ["market", "supermarket", "grocer", "foods"]):
        return "grocery"
    if any(k in m_lower for k in ["jewel", "gold", "diamond", "luxury"]):
        return "jewelry"
    if any(k in m_lower for k in ["air", "flight", "hotel", "resort", "travel"]):
        return "travel"
    return "general_retail"


def classify_location(location_str: str) -> str:
    """Classify location into risk tier using word boundaries to prevent substring collisions."""
    if not location_str:
        return "DOMESTIC_LOW_RISK"
    loc_upper = location_str.upper().strip()
    
    # Check for known high-risk codes using word boundaries
    import re
    for high in HIGH_RISK_REGIONS:
        if re.search(rf"\b{high}\b", loc_upper):
            return "INTERNATIONAL_HIGH_RISK"
    for standard in STANDARD_INTL_REGIONS:
        if re.search(rf"\b{standard}\b", loc_upper):
            return "INTERNATIONAL_STANDARD"
    if re.search(r"\b(US|USA|DOMESTIC)\b", loc_upper):
        if any(metro in loc_upper for metro in ["NEW YORK", "LOS ANGELES", "CHICAGO", "MIAMI", "LAS VEGAS"]):
            return "DOMESTIC_METRO"
        return "DOMESTIC_LOW_RISK"
    return "INTERNATIONAL_STANDARD"


def generate_synthetic_transactions(
    n_samples: int = 50000,
    fraud_rate: float = 0.0025,
    random_state: int = 42,
) -> pd.DataFrame:
    """
    Generate a realistic synthetic credit card transaction dataset.
    
    NOTE ON DATASET:
    This dataset is synthetically generated with realistic payment fraud distributions
    mimicking the Kaggle credit card fraud dataset (~0.2% - 0.25% fraud rate), since
    an external Kaggle CSV is not bundled with the application.
    
    Realistic properties:
    - Highly imbalanced (fraud_rate defaults to 0.25%).
    - Legitimate amounts follow a log-normal distribution ($10 to $150 typical, median ~$45).
    - Fraudulent amounts have bimodal distribution: micro-auth checks ($1 - $3) or high-ticket items ($400 - $3000+).
    - Card-Not-Present (CNP) transactions account for majority of fraud attempts.
    - Fraud spikes between 00:00 - 05:00 hours.
    - Elevated fraud in high-risk categories (electronics, jewelry, crypto/giftcards) and cross-border locations.
    """
    rng = np.random.RandomState(random_state)
    n_fraud = int(n_samples * fraud_rate)
    n_legit = n_samples - n_fraud

    # Legit merchants can include electronics, travel, etc. (realistic overlap)
    merchants_legit = [
        ("Amazon Online", "ecommerce_general"),
        ("Walmart Supercenter", "grocery"),
        ("Target Retail", "retail"),
        ("Starbucks Store", "food_beverage"),
        ("Shell Gas Station", "gas_station"),
        ("Uber Trip", "rideshare"),
        ("CVS Pharmacy", "pharmacy"),
        ("Best Buy Tech", "electronics"),
        ("United Airlines", "travel"),
        ("Apple Store POS", "electronics"),
        ("Local Bakery", "food_beverage"),
        ("City Transit", "transit"),
        ("Costco Wholesale", "grocery"),
    ]

    merchants_fraud = [
        ("Best Buy Electronics Online", "electronics"),
        ("Apple Online Store", "electronics"),
        ("Binance Crypto Voucher", "crypto_giftcards"),
        ("Rolex Boutique", "jewelry"),
        ("Western Union QuickPay", "wire_transfer"),
        ("Steam Gaming Store", "digital_gaming"),
        ("Unknown Overseas Electronics", "electronics"),
        ("Luxury Brand Online", "jewelry"),
        ("Walmart Supercenter Online", "grocery"),
        ("Amazon Online", "ecommerce_general"),
    ]

    locations_legit = [
        "New York, US",
        "San Francisco, US",
        "Chicago, US",
        "Austin, US",
        "Seattle, US",
        "Boston, US",
        "Toronto, CA",
        "London, GB",
        "Miami, US",
        "Paris, FR",
    ]

    locations_fraud = [
        "Lagos, NG",
        "Kyiv, UA",
        "Moscow, RU",
        "Bucharest, RO",
        "Miami, US",
        "Las Vegas, US",
        "New York, US",
        "Unknown Overseas, UNKNOWN",
    ]

    # Generate Legitimate Transactions
    legit_amounts = rng.lognormal(mean=3.7, sigma=0.8, size=n_legit)  # median ~$40, rare $300+
    legit_amounts = np.clip(legit_amounts, 1.50, 450.00).round(2)

    p_legit_hours = np.array([
        0.01, 0.01, 0.005, 0.005, 0.01, 0.02, # 0-5 (night low)
        0.03, 0.05, 0.07, 0.08, 0.08, 0.09,   # 6-11 (morning)
        0.10, 0.08, 0.07, 0.07, 0.08, 0.08,   # 12-17 (afternoon)
        0.05, 0.04, 0.03, 0.01, 0.005, 0.005  # 18-23 (evening)
    ])
    p_legit_hours = p_legit_hours / p_legit_hours.sum()
    legit_hours = rng.choice(range(24), size=n_legit, p=p_legit_hours)

    legit_days = rng.choice(range(7), size=n_legit)
    # 70% Card Present for legit transactions
    legit_cp = rng.choice([True, False], size=n_legit, p=[0.70, 0.30])
    legit_merch_idx = rng.choice(len(merchants_legit), size=n_legit)
    legit_merchants = [merchants_legit[i][0] for i in legit_merch_idx]
    legit_cats = [merchants_legit[i][1] for i in legit_merch_idx]
    legit_locs = rng.choice(locations_legit, size=n_legit)

    base_time = datetime(2026, 1, 1, 0, 0, 0)
    legit_timestamps = [
        base_time + timedelta(days=int(d), hours=int(h), minutes=int(rng.randint(0, 60)), seconds=int(rng.randint(0, 60)))
        for d, h in zip(legit_days, legit_hours)
    ]

    # Generate Fraudulent Transactions
    # Bimodal fraud amounts: 20% micro-testing ($1 - $4) + 80% large siphon ($450 - $3500)
    fraud_micro = rng.uniform(0.99, 3.50, size=int(n_fraud * 0.2))
    fraud_large = rng.uniform(450.00, 3200.00, size=n_fraud - len(fraud_micro))
    fraud_amounts = np.concatenate([fraud_micro, fraud_large])
    rng.shuffle(fraud_amounts)
    fraud_amounts = fraud_amounts.round(2)

    # Fraud spikes heavily late at night (00:00 - 05:00)
    p_fraud_hours = np.array([
        0.14, 0.15, 0.13, 0.12, 0.10, 0.06,  # 0-5 night peak (70%)
        0.02, 0.02, 0.02, 0.02, 0.02, 0.02,
        0.02, 0.02, 0.02, 0.02, 0.02, 0.02,
        0.02, 0.03, 0.03, 0.04, 0.03, 0.02
    ])
    p_fraud_hours = p_fraud_hours / p_fraud_hours.sum()
    fraud_hours = rng.choice(range(24), size=n_fraud, p=p_fraud_hours)
    fraud_days = rng.choice(range(7), size=n_fraud)
    # Fraud is 92% Card-Not-Present (e-commerce, stolen credentials)
    fraud_cp = rng.choice([True, False], size=n_fraud, p=[0.08, 0.92])
    fraud_merch_idx = rng.choice(len(merchants_fraud), size=n_fraud)
    fraud_merchants = [merchants_fraud[i][0] for i in fraud_merch_idx]
    fraud_cats = [merchants_fraud[i][1] for i in fraud_merch_idx]
    p_fraud_locs = np.array([0.25, 0.15, 0.15, 0.15, 0.10, 0.05, 0.10, 0.05])
    p_fraud_locs = p_fraud_locs / p_fraud_locs.sum()
    fraud_locs = rng.choice(locations_fraud, size=n_fraud, p=p_fraud_locs)

    fraud_timestamps = [
        base_time + timedelta(days=int(d), hours=int(h), minutes=int(rng.randint(0, 60)), seconds=int(rng.randint(0, 60)))
        for d, h in zip(fraud_days, fraud_hours)
    ]

    # Combine into DataFrame
    df_legit = pd.DataFrame({
        "amount": legit_amounts,
        "merchant": legit_merchants,
        "merchant_category": legit_cats,
        "timestamp": legit_timestamps,
        "location": legit_locs,
        "card_present": legit_cp,
        "is_fraud": 0,
    })

    df_fraud = pd.DataFrame({
        "amount": fraud_amounts,
        "merchant": fraud_merchants,
        "merchant_category": fraud_cats,
        "timestamp": fraud_timestamps,
        "location": fraud_locs,
        "card_present": fraud_cp,
        "is_fraud": 1,
    })

    df = pd.concat([df_legit, df_fraud], ignore_index=True)
    df = df.sample(frac=1.0, random_state=random_state).reset_index(drop=True)
    return df


def extract_features(df: pd.DataFrame) -> pd.DataFrame:
    """
    Extract engineered features from raw transaction attributes.
    Transforms raw inputs into payment risk features:
    - log_amount: log1p of transaction amount
    - hour: hour of day (0-23)
    - day_of_week: day of week (0-6)
    - is_night: 1 if between 23:00 and 05:00
    - is_weekend: 1 if Saturday or Sunday
    - card_present_int: 1 for Card Present, 0 for Card Not Present
    - location_tier: Domestic / International / High-risk flag
    - merchant_category: category of merchant
    """
    X = pd.DataFrame()
    X["amount"] = df["amount"].astype(float)
    X["log_amount"] = np.log1p(X["amount"])

    # Timestamps
    ts = pd.to_datetime(df["timestamp"])
    X["hour"] = ts.dt.hour
    X["day_of_week"] = ts.dt.dayofweek
    X["is_night"] = ((X["hour"] >= 23) | (X["hour"] <= 5)).astype(int)
    X["is_weekend"] = (X["day_of_week"] >= 5).astype(int)

    # Card present
    X["card_present_int"] = df["card_present"].astype(bool).astype(int)

    # Merchant Category
    if "merchant_category" in df.columns:
        X["merchant_category"] = df["merchant_category"].fillna("other")
    else:
        X["merchant_category"] = df["merchant"].apply(infer_merchant_category)

    # Location Risk Tier
    X["location_tier"] = df["location"].apply(classify_location)

    return X


def build_pipeline() -> Pipeline:
    """
    Construct scikit-learn Pipeline with preprocessing and balanced classifier.
    Explicitly handles class imbalance using class_weight='balanced_subsample'
    in a RandomForestClassifier.
    """
    numeric_features = ["amount", "log_amount", "hour", "day_of_week", "is_night", "is_weekend", "card_present_int"]
    categorical_features = ["merchant_category", "location_tier"]

    preprocessor = ColumnTransformer(
        transformers=[
            ("num", StandardScaler(), numeric_features),
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), categorical_features),
        ]
    )

    classifier = RandomForestClassifier(
        n_estimators=100,
        max_depth=12,
        class_weight="balanced_subsample",  # Crucial for severe class imbalance (~0.2% fraud)
        random_state=42,
        n_jobs=-1,
    )

    pipeline = Pipeline(
        steps=[
            ("preprocessor", preprocessor),
            ("classifier", classifier),
        ]
    )
    return pipeline


def train_and_evaluate(
    df: Optional[pd.DataFrame] = None,
    save_artifacts: bool = True,
) -> Tuple[Pipeline, Dict[str, Any]]:
    """
    Train model, calculate imbalanced metrics (Precision, Recall, ROC-AUC, PR-AUC),
    and save pipeline and metadata.
    """
    if df is None:
        logger.info("Generating synthetic Kaggle-style transaction dataset...")
        df = generate_synthetic_transactions(n_samples=50000, fraud_rate=0.0025, random_state=42)

    total_samples = len(df)
    fraud_count = int(df["is_fraud"].sum())
    fraud_rate = fraud_count / total_samples

    logger.info(f"Dataset size: {total_samples} transactions | Fraud: {fraud_count} ({fraud_rate:.4%})")

    X = extract_features(df)
    y = df["is_fraud"].values

    # Stratified train/test split to preserve rare fraud occurrences in both sets
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.25, random_state=42, stratify=y
    )

    pipeline = build_pipeline()
    pipeline.fit(X_train, y_train)

    # Probability predictions on test set
    y_pred_proba = pipeline.predict_proba(X_test)[:, 1]
    y_pred_default = (y_pred_proba >= 0.50).astype(int)

    # In fraud detection, decision threshold is often calibrated. Let's evaluate at threshold 0.35 and 0.50
    y_pred_tuned = (y_pred_proba >= config.RISK_THRESHOLD_MEDIUM).astype(int)

    # Imbalanced classification metrics
    roc_auc = float(roc_auc_score(y_test, y_pred_proba))
    pr_auc = float(average_precision_score(y_test, y_pred_proba))
    precision_default = float(precision_score(y_test, y_pred_default, zero_division=0))
    recall_default = float(recall_score(y_test, y_pred_default, zero_division=0))
    f1_default = float(f1_score(y_test, y_pred_default, zero_division=0))

    precision_tuned = float(precision_score(y_test, y_pred_tuned, zero_division=0))
    recall_tuned = float(recall_score(y_test, y_pred_tuned, zero_division=0))
    f1_tuned = float(f1_score(y_test, y_pred_tuned, zero_division=0))

    tn, fp, fn, tp = confusion_matrix(y_test, y_pred_tuned).ravel()

    metadata = {
        "dataset": {
            "type": "Realistic Synthetic Payment Transactions (Kaggle distribution mimic)",
            "total_samples": total_samples,
            "train_samples": len(X_train),
            "test_samples": len(X_test),
            "fraud_count": fraud_count,
            "fraud_rate": round(fraud_rate, 6),
        },
        "model": {
            "algorithm": "RandomForestClassifier",
            "class_weight": "balanced_subsample",
            "n_estimators": 100,
            "max_depth": 12,
        },
        "evaluation_metrics": {
            "roc_auc": round(roc_auc, 4),
            "pr_auc": round(pr_auc, 4),
            "tuned_threshold": config.RISK_THRESHOLD_MEDIUM,
            "precision_at_tuned_threshold": round(precision_tuned, 4),
            "recall_at_tuned_threshold": round(recall_tuned, 4),
            "f1_at_tuned_threshold": round(f1_tuned, 4),
            "confusion_matrix_at_tuned_threshold": {
                "true_negatives": int(tn),
                "false_positives": int(fp),
                "false_negatives": int(fn),
                "true_positives": int(tp),
            },
            "default_threshold_0_5": {
                "precision": round(precision_default, 4),
                "recall": round(recall_default, 4),
                "f1": round(f1_default, 4),
            },
        },
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }

    if save_artifacts:
        config.MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(pipeline, config.MODEL_PATH)
        with open(config.METADATA_PATH, "w") as f:
            json.dump(metadata, f, indent=2)
        logger.info(f"Saved model to {config.MODEL_PATH} and metadata to {config.METADATA_PATH}")

    return pipeline, metadata


def get_or_load_model() -> Pipeline:
    """Load model from disk or train if missing, resilient to serverless read-only paths."""
    candidate_paths = [
        config.MODEL_PATH,
        PROJECT_ROOT / "models" / "fraud_detector.joblib",
        Path(__file__).resolve().parent.parent / "models" / "fraud_detector.joblib",
        Path.cwd() / "models" / "fraud_detector.joblib",
    ]
    for p in candidate_paths:
        if p and p.exists():
            try:
                return joblib.load(p)
            except Exception as e:
                logger.warning(f"Could not load model from candidate path {p}: {e}")

    # Retrain if model is missing, with save_artifacts=False on serverless
    save_art = not config.IS_VERCEL
    try:
        pipeline, _ = train_and_evaluate(save_artifacts=save_art)
    except Exception:
        pipeline, _ = train_and_evaluate(save_artifacts=False)
    return pipeline


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print("=" * 60)
    print("Training Credit Card Fraud Detection Model with Class Imbalance Handling...")
    print("=" * 60)
    pipe, meta = train_and_evaluate(save_artifacts=True)
    print("\n--- Model Training & Evaluation Complete ---")
    print(f"ROC-AUC:               {meta['evaluation_metrics']['roc_auc']}")
    print(f"Precision-Recall AUC:  {meta['evaluation_metrics']['pr_auc']}")
    print(f"Recall (tuned @0.35):  {meta['evaluation_metrics']['recall_at_tuned_threshold']}")
    print(f"Precision (tuned @0.35): {meta['evaluation_metrics']['precision_at_tuned_threshold']}")
    print(f"F1-Score (tuned @0.35): {meta['evaluation_metrics']['f1_at_tuned_threshold']}")
    print(f"Confusion Matrix:      {meta['evaluation_metrics']['confusion_matrix_at_tuned_threshold']}")
    print("=" * 60)
