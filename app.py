"""
FastAPI Application for Credit Card Fraud Detection.

Exposes RESTful endpoints for real-time transaction scoring,
explainable risk evaluation, review workflow status management,
and static frontend serving.
"""

import json
import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import config
from src.database import (
    get_dashboard_summary,
    get_recent_transactions,
    get_transaction_by_id,
    init_db,
    update_transaction_status,
)
from src.schemas import (
    DashboardSummaryResponse,
    StatusUpdateRequest,
    TransactionResponse,
    TransactionSubmissionRequest,
)
from src.service import scoring_service

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("fraud_api")


# Initialize database tables safely at import time
try:
    init_db()
except Exception as e:
    logger.warning(f"Initial DB setup deferred: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup & shutdown events for local/container runs."""
    logger.info("Initializing SQLite database...")
    init_db()
    logger.info("Verifying ML model pipeline...")
    _ = scoring_service.model  # Preload model into memory
    logger.info("Fraud Detection Service is ready to score transactions.")
    yield
    logger.info("Shutting down Fraud Detection Service.")


# On Vercel, omit ASGI lifespan to prevent serverless invocation failures
app = FastAPI(
    title=config.APP_NAME,
    description="Real-time Credit Card Fraud Detection and Explainability Engine",
    version="1.0.0",
    lifespan=None if config.IS_VERCEL else lifespan,
)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static files setup
STATIC_DIR = PROJECT_ROOT / "static"
try:
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    pass
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Provide clean, structured error responses for malformed transaction inputs."""
    errors = []
    for err in exc.errors():
        loc = " -> ".join(str(p) for p in err.get("loc", []))
        errors.append({
            "field": loc,
            "message": err.get("msg", "Invalid input"),
            "type": err.get("type", "value_error"),
        })
    logger.warning(f"Malformed transaction request from {request.client}: {errors}")
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "error": "Malformed Transaction Payload",
            "message": "Input validation failed. Please check field types, required attributes, and value bounds.",
            "details": errors,
        },
    )


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    """Return empty 204 for favicon to prevent 404 noise."""
    from fastapi import Response
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def serve_index():
    """Serve the single-page frontend application."""
    candidates = [
        STATIC_DIR / "index.html",
        PROJECT_ROOT / "static" / "index.html",
        Path(__file__).resolve().parent / "static" / "index.html",
        Path.cwd() / "static" / "index.html",
    ]
    for p in candidates:
        if p and p.exists():
            return HTMLResponse(content=p.read_text(encoding="utf-8"))
    raise HTTPException(status_code=404, detail="Frontend index.html not found")


@app.post(
    "/api/v1/score",
    response_model=TransactionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Score a Credit Card Transaction",
    description="Scores a transaction for fraud risk, returns risk score, verdict, explanation reasons, and stores it in SQLite."
)
async def score_transaction_endpoint(payload: TransactionSubmissionRequest):
    """
    Submits a transaction for fraud evaluation.
    Evaluates amount, channel, timestamp, and location anomalies.
    """
    try:
        scored_tx = scoring_service.score_transaction(payload)
        return scored_tx
    except Exception as e:
        logger.exception(f"Unexpected error scoring transaction: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"An error occurred while evaluating the transaction: {str(e)}"
        )


@app.get(
    "/api/v1/transactions",
    response_model=List[TransactionResponse],
    summary="List Scored Transactions",
    description="Retrieves transaction audit ledger with optional status and risk level filters."
)
async def list_transactions_endpoint(
    limit: int = Query(50, ge=1, le=200, description="Number of transactions to return"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    status: Optional[str] = Query(None, description="Filter by status (e.g. FLAGGED_FOR_REVIEW, BLOCKED, AUTO_APPROVED)"),
    risk_level: Optional[str] = Query(None, description="Filter by risk level (LOW, MEDIUM, HIGH)")
):
    txs = get_recent_transactions(limit=limit, offset=offset, status=status, risk_level=risk_level)
    return txs


@app.get(
    "/api/v1/transactions/{transaction_id}",
    response_model=TransactionResponse,
    summary="Get Transaction by ID"
)
async def get_transaction_endpoint(transaction_id: str):
    tx = get_transaction_by_id(transaction_id)
    if not tx:
        raise HTTPException(status_code=404, detail=f"Transaction with ID '{transaction_id}' not found.")
    return tx


@app.patch(
    "/api/v1/transactions/{transaction_id}/status",
    response_model=TransactionResponse,
    summary="Update Transaction Review Status",
    description="Allows fraud operations analysts to flag a transaction for review or resolve it."
)
async def update_status_endpoint(transaction_id: str, payload: StatusUpdateRequest):
    updated = update_transaction_status(
        tx_id=transaction_id,
        new_status=payload.status,
        reviewer_notes=payload.reviewer_notes
    )
    if not updated:
        raise HTTPException(status_code=404, detail=f"Transaction with ID '{transaction_id}' not found.")
    return updated


@app.get(
    "/api/v1/dashboard/summary",
    response_model=DashboardSummaryResponse,
    summary="Fraud Operations Dashboard Summary Statistics"
)
async def get_summary_endpoint():
    summary = get_dashboard_summary()
    return summary


@app.get(
    "/api/v1/model/info",
    summary="Model Architecture and Training Evaluation Metadata"
)
async def get_model_info_endpoint():
    """Return model evaluation metrics including ROC-AUC, PR-AUC, and class imbalance configuration."""
    candidates = [
        config.METADATA_PATH,
        PROJECT_ROOT / "models" / "model_metadata.json",
        Path(__file__).resolve().parent / "models" / "model_metadata.json",
        Path.cwd() / "models" / "model_metadata.json",
    ]
    for p in candidates:
        if p and p.exists():
            with open(p, "r") as f:
                return json.load(f)
    return {
        "status": "trained_in_memory",
        "message": "Metadata file not found on disk, running loaded model pipeline."
    }


if __name__ == "__main__":
    uvicorn.run("app:app", host=config.HOST, port=config.PORT, reload=config.DEBUG)
