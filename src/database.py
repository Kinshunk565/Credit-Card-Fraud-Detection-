"""
Database management module using SQLite with WAL (Write-Ahead-Logging).

Stores scored transactions, audit histories, and review flag statuses
without persisting raw Primary Account Numbers (PCI-DSS compliance).
"""

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional
import config

logger = logging.getLogger(__name__)


def get_db_path() -> Path:
    try:
        config.DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return config.DATABASE_PATH


_tables_verified = False

@contextmanager
def get_db_connection() -> Generator[sqlite3.Connection, None, None]:
    """Context manager for SQLite connections with thread safety and dictionary row access."""
    global _tables_verified
    db_p = get_db_path()
    conn = sqlite3.connect(
        db_p,
        timeout=20.0,
        check_same_thread=False
    )
    conn.row_factory = sqlite3.Row
    try:
        # Avoid WAL mode errors on serverless shared-memory filesystems
        if config.IS_VERCEL:
            conn.execute("PRAGMA journal_mode=MEMORY;")
        else:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
        
        # Ensure schema tables exist on cold start
        if not _tables_verified:
            _create_tables(conn)
            _tables_verified = True

        yield conn
        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"Database error: {e}")
        raise e
    finally:
        conn.close()


def _create_tables(conn: sqlite3.Connection) -> None:
    """Helper to create tables and indexes on a connection."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id TEXT PRIMARY KEY,
            amount REAL NOT NULL,
            currency TEXT NOT NULL DEFAULT 'USD',
            merchant TEXT NOT NULL,
            merchant_category TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            location TEXT NOT NULL,
            card_present INTEGER NOT NULL,
            masked_card TEXT NOT NULL,
            card_hash TEXT NOT NULL,
            risk_score REAL NOT NULL,
            risk_percentage INTEGER NOT NULL,
            risk_level TEXT NOT NULL,
            verdict TEXT NOT NULL,
            recommended_action TEXT NOT NULL,
            reasons_json TEXT NOT NULL,
            factors_json TEXT NOT NULL,
            status TEXT NOT NULL,
            reviewer_notes TEXT,
            created_at TEXT NOT NULL
        );
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_transactions_created_at ON transactions(created_at DESC);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_transactions_status ON transactions(status);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_transactions_risk_level ON transactions(risk_level);")


def init_db() -> None:
    """Initialize SQLite tables and indexes."""
    with get_db_connection() as conn:
        _create_tables(conn)


def insert_transaction(tx_data: Dict[str, Any]) -> Dict[str, Any]:
    """Insert a scored transaction into the database."""
    query = """
        INSERT INTO transactions (
            id, amount, currency, merchant, merchant_category, timestamp,
            location, card_present, masked_card, card_hash, risk_score,
            risk_percentage, risk_level, verdict, recommended_action,
            reasons_json, factors_json, status, reviewer_notes, created_at
        ) VALUES (
            :id, :amount, :currency, :merchant, :merchant_category, :timestamp,
            :location, :card_present, :masked_card, :card_hash, :risk_score,
            :risk_percentage, :risk_level, :verdict, :recommended_action,
            :reasons_json, :factors_json, :status, :reviewer_notes, :created_at
        );
    """
    row_dict = {
        "id": tx_data["id"],
        "amount": float(tx_data["amount"]),
        "currency": tx_data.get("currency", "USD"),
        "merchant": tx_data["merchant"],
        "merchant_category": tx_data["merchant_category"],
        "timestamp": tx_data["timestamp"],
        "location": tx_data["location"],
        "card_present": 1 if tx_data["card_present"] else 0,
        "masked_card": tx_data["masked_card"],
        "card_hash": tx_data.get("card_hash", ""),
        "risk_score": float(tx_data["risk_score"]),
        "risk_percentage": int(tx_data["risk_percentage"]),
        "risk_level": tx_data["risk_level"],
        "verdict": tx_data["verdict"],
        "recommended_action": tx_data["recommended_action"],
        "reasons_json": json.dumps(tx_data["reasons"]),
        "factors_json": json.dumps(tx_data["risk_factors"]),
        "status": tx_data["status"],
        "reviewer_notes": tx_data.get("reviewer_notes", None),
        "created_at": tx_data.get("created_at") or datetime.now(timezone.utc).isoformat(),
    }

    with get_db_connection() as conn:
        conn.execute(query, row_dict)
    return row_dict


def row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    """Convert SQLite row to dictionary and deserialize JSON fields."""
    d = dict(row)
    d["card_present"] = bool(d["card_present"])
    try:
        d["reasons"] = json.loads(d.pop("reasons_json", "[]"))
    except Exception:
        d["reasons"] = []
    try:
        d["risk_factors"] = json.loads(d.pop("factors_json", "[]"))
    except Exception:
        d["risk_factors"] = []
    # Drop internal card hash from public API representation
    d.pop("card_hash", None)

    # Populate credit score and remediation guidance fields for schema validation
    from src.explainer import calculate_credit_score, generate_decline_and_remediation_guidance
    raw_tx = {
        "amount": d.get("amount", 0.0),
        "card_present": d.get("card_present", False),
        "location": d.get("location", ""),
        "merchant": d.get("merchant", ""),
        "merchant_category": d.get("merchant_category", "retail"),
        "timestamp": d.get("timestamp", ""),
    }
    score, rating = calculate_credit_score(raw_tx, float(d.get("risk_score", 0.0)))
    d["credit_score"] = score
    d["credit_rating"] = rating

    guidance = generate_decline_and_remediation_guidance(raw_tx, float(d.get("risk_score", 0.0)), d.get("verdict", ""))
    d["decline_code"] = guidance["decline_code"]
    d["decline_reason"] = guidance["decline_reason"]
    d["how_to_improve"] = guidance["how_to_improve"]
    d["merchant_recommendations"] = guidance["merchant_recommendations"]

    return d


def get_recent_transactions(
    limit: int = 50,
    offset: int = 0,
    status: Optional[str] = None,
    risk_level: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Retrieve recent transactions with optional status or risk level filtering."""
    query = "SELECT * FROM transactions"
    conditions = []
    params: List[Any] = []

    if status and status.upper() != "ALL":
        conditions.append("status = ?")
        params.append(status.upper())

    if risk_level and risk_level.upper() != "ALL":
        conditions.append("risk_level = ?")
        params.append(risk_level.upper())

    if conditions:
        query += " WHERE " + " AND ".join(conditions)

    query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])

    try:
        with get_db_connection() as conn:
            cursor = conn.execute(query, params)
            rows = cursor.fetchall()
            return [row_to_dict(r) for r in rows]
    except Exception as e:
        logger.warning(f"Failed to fetch recent transactions: {e}")
        return []


def get_transaction_by_id(tx_id: str) -> Optional[Dict[str, Any]]:
    """Get single transaction by ID."""
    try:
        with get_db_connection() as conn:
            cursor = conn.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,))
            row = cursor.fetchone()
            if not row:
                return None
            return row_to_dict(row)
    except Exception as e:
        logger.warning(f"Failed to fetch transaction {tx_id}: {e}")
        return None


def update_transaction_status(
    tx_id: str,
    new_status: str,
    reviewer_notes: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Update review status of a transaction."""
    try:
        with get_db_connection() as conn:
            cursor = conn.execute(
                "UPDATE transactions SET status = ?, reviewer_notes = ? WHERE id = ?",
                (new_status, reviewer_notes, tx_id)
            )
            if cursor.rowcount == 0:
                return None

        return get_transaction_by_id(tx_id)
    except Exception as e:
        logger.warning(f"Failed to update transaction status: {e}")
        return None


def get_dashboard_summary() -> Dict[str, Any]:
    """Calculate aggregate statistics for the fraud operations dashboard."""
    default_summary = {
        "total_transactions": 0,
        "flagged_count": 0,
        "fraud_blocked_count": 0,
        "approved_count": 0,
        "average_risk_score": 0.0,
    }
    try:
        with get_db_connection() as conn:
            cursor = conn.execute("""
                SELECT
                    COUNT(*) as total,
                    SUM(CASE WHEN status = 'FLAGGED_FOR_REVIEW' THEN 1 ELSE 0 END) as flagged,
                    SUM(CASE WHEN status = 'BLOCKED' OR status = 'CONFIRMED_FRAUD' THEN 1 ELSE 0 END) as fraud_blocked,
                    SUM(CASE WHEN status = 'AUTO_APPROVED' OR status = 'RESOLVED_LEGITIMATE' THEN 1 ELSE 0 END) as approved,
                    AVG(risk_score) as avg_score
                FROM transactions;
            """)
            row = cursor.fetchone()
            if not row:
                return default_summary
            total = row["total"] or 0
            flagged = row["flagged"] or 0
            fraud_blocked = row["fraud_blocked"] or 0
            approved = row["approved"] or 0
            avg_score = float(row["avg_score"] or 0.0)

            return {
                "total_transactions": total,
                "flagged_count": flagged,
                "fraud_blocked_count": fraud_blocked,
                "approved_count": approved,
                "average_risk_score": round(avg_score, 4),
            }
    except Exception as e:
        logger.warning(f"Failed to calculate dashboard summary: {e}")
        return default_summary
