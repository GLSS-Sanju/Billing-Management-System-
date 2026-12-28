"""
Database layer for the Billing Management System.
Handles schema creation and gives every request a fresh SQLite connection.
"""
import sqlite3
import os
from datetime import datetime

# Use /tmp/billing.db in Vercel / serverless read-only environment
if os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
    DB_PATH = "/tmp/billing.db"
else:
    DB_PATH = os.environ.get("DB_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "instance", "billing.db"))


def get_connection():
    db_dir = os.path.dirname(DB_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS clients (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    email         TEXT,
    phone         TEXT,
    address       TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS invoices (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_number TEXT NOT NULL UNIQUE,
    client_id      INTEGER NOT NULL,
    issue_date     TEXT NOT NULL,
    due_date       TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'draft',   -- draft | sent | paid | overdue | cancelled
    tax_rate       REAL NOT NULL DEFAULT 0,
    discount       REAL NOT NULL DEFAULT 0,
    notes          TEXT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (client_id) REFERENCES clients (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS invoice_items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id   INTEGER NOT NULL,
    description  TEXT NOT NULL,
    quantity     REAL NOT NULL DEFAULT 1,
    unit_price   REAL NOT NULL DEFAULT 0,
    FOREIGN KEY (invoice_id) REFERENCES invoices (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS payments (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id    INTEGER NOT NULL,
    amount        REAL NOT NULL,
    payment_date  TEXT NOT NULL,
    method        TEXT NOT NULL DEFAULT 'cash',
    note          TEXT,
    FOREIGN KEY (invoice_id) REFERENCES invoices (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS company_profile (
    id               INTEGER PRIMARY KEY CHECK (id = 1),
    company_name     TEXT NOT NULL DEFAULT 'Billing Management System',
    tagline          TEXT DEFAULT 'Billing Management System',
    email            TEXT,
    phone            TEXT,
    address          TEXT,
    currency         TEXT NOT NULL DEFAULT 'INR',
    default_tax_rate REAL NOT NULL DEFAULT 18,
    invoice_prefix   TEXT NOT NULL DEFAULT 'INV',
    default_notes    TEXT DEFAULT ''
);
"""


def init_db():
    conn = get_connection()
    conn.executescript(SCHEMA)

    # Auto-migration for company_profile columns if upgraded from earlier schema
    columns = [row["name"] for row in conn.execute("PRAGMA table_info(company_profile)").fetchall()]
    if "default_tax_rate" not in columns:
        conn.execute("ALTER TABLE company_profile ADD COLUMN default_tax_rate REAL NOT NULL DEFAULT 18")
    if "invoice_prefix" not in columns:
        conn.execute("ALTER TABLE company_profile ADD COLUMN invoice_prefix TEXT NOT NULL DEFAULT 'INV'")
    if "default_notes" not in columns:
        conn.execute("ALTER TABLE company_profile ADD COLUMN default_notes TEXT DEFAULT ''")

    conn.execute(
        "INSERT OR IGNORE INTO company_profile (id, company_name, tagline, currency, default_tax_rate, invoice_prefix, default_notes) "
        "VALUES (1, 'Billing Management System', 'Web & Mobile Apps · AI · Cybersecurity · Networking', 'INR', 18, 'INV', 'BY Sanjay GL — Thank you for your business!')"
    )
    conn.execute(
        "UPDATE company_profile SET tagline = 'Web & Mobile Apps · AI · Cybersecurity · Networking' "
        "WHERE id = 1 AND (tagline IS NULL OR tagline = 'Billing Management System')"
    )
    conn.commit()

    # Seed a little sample data on first run so the dashboard isn't empty.
    count = conn.execute("SELECT COUNT(*) AS c FROM clients").fetchone()["c"]
    if count == 0:
        _seed_sample_data(conn)

    conn.close()


def _seed_sample_data(conn):
    clients = [
        ("Nandan Traders", "nandan.traders@example.com", "9900112233", "Shivamogga, Karnataka"),
        ("Kaveri Retail Pvt Ltd", "accounts@kaveriretail.example", "9876543210", "Mysuru, Karnataka"),
        ("Malnad Constructions", "billing@malnadcon.example", "9845012345", "Shivamogga, Karnataka"),
    ]
    cur = conn.cursor()
    ids = []
    for name, email, phone, address in clients:
        cur.execute(
            "INSERT INTO clients (name, email, phone, address) VALUES (?, ?, ?, ?)",
            (name, email, phone, address),
        )
        ids.append(cur.lastrowid)

    from datetime import date, timedelta

    today = date.today()
    sample_invoices = [
        {
            "invoice_number": "INV-0001",
            "client_id": ids[0],
            "issue_date": (today - timedelta(days=20)).isoformat(),
            "due_date": (today - timedelta(days=6)).isoformat(),
            "status": "paid",
            "tax_rate": 18,
            "discount": 0,
            "notes": "Website maintenance — August",
            "items": [
                ("Monthly hosting & maintenance", 1, 4500),
                ("Bug fixes & minor updates", 3, 800),
            ],
            "paid_amount": None,  # fully paid, computed later
        },
        {
            "invoice_number": "INV-0002",
            "client_id": ids[1],
            "issue_date": (today - timedelta(days=10)).isoformat(),
            "due_date": (today + timedelta(days=5)).isoformat(),
            "status": "sent",
            "tax_rate": 18,
            "discount": 500,
            "notes": "E-commerce site — Phase 1 delivery",
            "items": [
                ("Landing page design & development", 1, 15000),
                ("Payment gateway integration", 1, 6000),
            ],
            "paid_amount": None,
        },
        {
            "invoice_number": "INV-0003",
            "client_id": ids[2],
            "issue_date": (today - timedelta(days=35)).isoformat(),
            "due_date": (today - timedelta(days=21)).isoformat(),
            "status": "overdue",
            "tax_rate": 18,
            "discount": 0,
            "notes": "Inventory tracking module",
            "items": [
                ("Custom inventory dashboard", 1, 12000),
            ],
            "paid_amount": None,
        },
    ]

    for inv in sample_invoices:
        cur.execute(
            "INSERT INTO invoices (invoice_number, client_id, issue_date, due_date, status, "
            "tax_rate, discount, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                inv["invoice_number"], inv["client_id"], inv["issue_date"], inv["due_date"],
                inv["status"], inv["tax_rate"], inv["discount"], inv["notes"],
            ),
        )
        invoice_id = cur.lastrowid
        for description, qty, price in inv["items"]:
            cur.execute(
                "INSERT INTO invoice_items (invoice_id, description, quantity, unit_price) "
                "VALUES (?, ?, ?, ?)",
                (invoice_id, description, qty, price),
            )
        if inv["status"] == "paid":
            subtotal = sum(q * p for _, q, p in inv["items"])
            total = subtotal - inv["discount"]
            total += total * (inv["tax_rate"] / 100)
            cur.execute(
                "INSERT INTO payments (invoice_id, amount, payment_date, method, note) "
                "VALUES (?, ?, ?, ?, ?)",
                (invoice_id, round(total, 2), inv["issue_date"], "bank_transfer", "Full payment received"),
            )

    conn.commit()
