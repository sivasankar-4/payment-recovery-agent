import os
import sqlite3
from pathlib import Path

DATABASE = Path(
    os.getenv("RECOVERY_DB_PATH")
    or Path(__file__).resolve().parents[1] / "recovery_agent.db"
)

def get_connection():
    return sqlite3.connect(DATABASE)

def create_tables():
    connection = get_connection()

    connection.execute("""
         CREATE TABLE IF NOT EXISTS payment_events (
          event_id TEXT PRIMARY KEY,
          payment_id TEXT NOT NULL,
          status TEXT NOT NULL,
          failure_reason TEXT NOT NULL,
          amount REAL NOT NULL,
          customer_name TEXT NOT NULL,
          customer_email TEXT NOT NULL,
          received_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
          ) """)


    connection.execute("""
    CREATE TABLE IF NOT EXISTS audit_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id TEXT NOT NULL,
        payment_id TEXT NOT NULL,
        intent TEXT NOT NULL,
        confidence REAL NOT NULL,
        recovery_score REAL NOT NULL,
        systemic INTEGER NOT NULL,
        retry_count INTEGER NOT NULL,
        action TEXT NOT NULL,
        reason TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
""")

    connection.commit()
    connection.close()


def save_payment_event(event):
    connection = get_connection()

    cursor = connection.execute("""
        INSERT OR IGNORE INTO payment_events (
            event_id,
            payment_id,
            status,
            failure_reason,
            amount,
            customer_name,
            customer_email
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        event.event_id,
        event.payment_id,
        event.status,
        event.failure_reason,
        event.amount,
        event.customer.name,
        event.customer.email
    ))

    connection.commit()
    connection.close()

    return cursor.rowcount == 1

def payment_event_exists(event_id):
    connection = get_connection()

    result = connection.execute(
        "SELECT 1 FROM payment_events WHERE event_id = ?",
        (event_id,)
    ).fetchone()

    connection.close()

    return result is not None


def get_recent_failed_events(minutes=5):
    connection = get_connection()

    rows = connection.execute("""
        SELECT event_id, payment_id, customer_email
        FROM payment_events
        WHERE status = 'failed'
        AND received_at >= datetime('now', ?)
    """, (f'-{minutes} minutes',)).fetchall()

    connection.close()

    return [
        {
            "event_id": row[0],
            "payment_id": row[1],
            "customer_email": row[2]
        }
        for row in rows
    ]

def save_audit_log(
    event_id,
    payment_id,
    intent,
    confidence,
    recovery_score,
    systemic,
    retry_count,
    action,
    reason
):
    connection = get_connection()

    connection.execute("""
        INSERT INTO audit_logs (
            event_id,
            payment_id,
            intent,
            confidence,
            recovery_score,
            systemic,
            retry_count,
            action,
            reason
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        event_id,
        payment_id,
        intent,
        confidence,
        recovery_score,
        int(systemic),
        retry_count,
        action,
        reason
    ))

    connection.commit()
    connection.close()

def get_payment_events():
    connection = get_connection()

    rows = connection.execute("""
        SELECT
            event_id,
            payment_id,
            status,
            failure_reason,
            amount,
            customer_name,
            customer_email,
            received_at
        FROM payment_events
        ORDER BY received_at DESC
    """).fetchall()

    connection.close()

    return rows

def get_audit_logs():
    connection = get_connection()

    rows = connection.execute("""
        SELECT
            event_id,
            payment_id,
            intent,
            confidence,
            recovery_score,
            systemic,
            retry_count,
            action,
            reason,
            created_at
        FROM audit_logs
        ORDER BY created_at DESC
    """).fetchall()

    connection.close()

    return rows


CONTACT_ACTIONS = (
    "SEND_PAYMENT_LINK",
    "SEND_PAYMENT_REMINDER",
    "SCHEDULE_PAYMENT_REMINDER",
    "UPDATE_PAYMENT_METHOD",
    "SEND_FAILURE_EXPLANATION",
)


def count_recent_contacts(customer_email: str, days: int) -> int:
    connection = get_connection()

    query = f"""
        SELECT COUNT(DISTINCT audit_logs.id)
        FROM audit_logs
        JOIN payment_events ON audit_logs.payment_id = payment_events.payment_id
        WHERE payment_events.customer_email = ?
        AND audit_logs.action IN ({','.join('?' for _ in CONTACT_ACTIONS)})
        AND datetime(audit_logs.created_at) >= datetime('now', ?)
    """
    params = [customer_email, *CONTACT_ACTIONS, f"-{days} days"]
    count = connection.execute(query, params).fetchone()[0]
    connection.close()
    return count


def count_recent_silent_retries(customer_email: str, days: int) -> int:
    connection = get_connection()

    query = """
        SELECT COUNT(DISTINCT audit_logs.id)
        FROM audit_logs
        JOIN payment_events ON audit_logs.payment_id = payment_events.payment_id
        WHERE payment_events.customer_email = ?
        AND audit_logs.action = 'RETRY_PAYMENT'
        AND datetime(audit_logs.created_at) >= datetime('now', ?)
    """
    count = connection.execute(query, (customer_email, f"-{days} days")).fetchone()[0]
    connection.close()
    return count

