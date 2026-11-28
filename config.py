"""
Configuration module for Fraud Detection Engine.
Reads from environment variables with safe defaults.
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# Base directory of the repository
BASE_DIR = Path(__file__).resolve().parent

# Load .env if present
env_file = BASE_DIR / ".env"
if env_file.exists():
    load_dotenv(env_file)
else:
    load_dotenv(BASE_DIR / ".env.example")

APP_NAME = os.getenv("APP_NAME", "Fraud Detection")
APP_ENV = os.getenv("APP_ENV", "development")
DEBUG = os.getenv("DEBUG", "false").lower() in ("true", "1", "yes")
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8000"))

# Vercel / Serverless Detection
IS_VERCEL = bool(os.getenv("VERCEL")) or os.getenv("AWS_LAMBDA_FUNCTION_NAME") is not None

if IS_VERCEL:
    # Serverless runtime has read-only filesystem except /tmp
    DATABASE_PATH = Path(os.getenv("DATABASE_PATH", "/tmp/fraud_detection.db"))
else:
    DATABASE_PATH = Path(os.getenv("DATABASE_PATH", str(BASE_DIR / "data" / "fraud_detection.db")))

MODEL_PATH = Path(os.getenv("MODEL_PATH", str(BASE_DIR / "models" / "fraud_detector.joblib")))
METADATA_PATH = Path(os.getenv("METADATA_PATH", str(BASE_DIR / "models" / "model_metadata.json")))

# Ensure directories exist safely without raising on read-only environments
try:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
except OSError:
    pass

try:
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
except OSError:
    pass

# Risk Thresholds
RISK_THRESHOLD_MEDIUM = float(os.getenv("RISK_THRESHOLD_MEDIUM", "0.35"))
RISK_THRESHOLD_HIGH = float(os.getenv("RISK_THRESHOLD_HIGH", "0.70"))

# PCI DSS Salt for masked token lookup
TOKENIZATION_SALT = os.getenv("TOKENIZATION_SALT", "fallback-static-salt-for-dev")
