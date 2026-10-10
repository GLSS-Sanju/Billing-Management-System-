"""
SPVM3 Tech Solution — Billing Management System
Invoice generation and record tracking for small business operations.

Stack: Flask (Python) + SQLite + vanilla HTML/CSS/JS
"""
import os
import json
from datetime import date, datetime
# pyrefly: ignore [missing-import]
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, Response

import database as db

app = Flask(__name__)
app.secret_key = "spvm3-billing-dev-secret"  # replace with an env var in production


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def compute_invoice_totals(items, tax_rate, discount):
    """items: list of dicts/rows with quantity & unit_price"""
    subtotal = sum(float(i["quantity"]) * float(i["unit_price"]) for i in items)
    after_discount = max(subtotal - float(discount or 0), 0)
    tax_amount = after_discount * (float(tax_rate or 0) / 100)
    total = after_discount + tax_amount
    return {
        "subtotal": round(subtotal, 2),
        "discount": round(float(discount or 0), 2),
        "tax_amount": round(tax_amount, 2),
        "total": round(total, 2),
    }


def get_invoice_paid_amount(conn, invoice_id):
    row = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) AS paid FROM payments WHERE invoice_id = ?",
        (invoice_id,),
    ).fetchone()
    return round(row["paid"], 2)


def refresh_overdue_statuses(conn):
    """Any 'sent' invoice past its due date becomes 'overdue'."""
    today = date.today().isoformat()
    conn.execute(
        "UPDATE invoices SET status = 'overdue' "
        "WHERE status = 'sent' AND due_date < ?",
        (today,),
    )
    conn.commit()


def next_invoice_number(conn):
    profile = conn.execute("SELECT invoice_prefix FROM company_profile WHERE id = 1").fetchone()
    prefix = "INV"
    if profile and "invoice_prefix" in profile.keys() and profile["invoice_prefix"]:
        prefix = profile["invoice_prefix"].strip()
    row = conn.execute("SELECT invoice_number FROM invoices ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        return f"{prefix}-0001"
    try:
        parts = row["invoice_number"].split("-")
        n = int(parts[-1]) + 1
    except (ValueError, IndexError):
        n = conn.execute("SELECT COUNT(*) AS c FROM invoices").fetchone()["c"] + 1
    return f"{prefix}-{n:04d}"


def invoice_with_totals(conn, invoice_row):
    items = conn.execute(
        "SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY id", (invoice_row["id"],)
    ).fetchall()
    totals = compute_invoice_totals(items, invoice_row["tax_rate"], invoice_row["discount"])
    paid = get_invoice_paid_amount(conn, invoice_row["id"])
    balance = round(totals["total"] - paid, 2)
    return {
        "invoice": invoice_row,
        "items": items,
        "totals": totals,
        "paid": paid,
        "balance": balance,
    }


CURRENCY_SYMBOL = {
    "INR": "\u20b9",
    "USD": "$",
    "EUR": "\u20ac",
    "GBP": "\u00a3",
    "AUD": "A$",
    "CAD": "C$",
    "SGD": "S$",
    "AED": "AED ",
    "JPY": "\u00a5",
}


@app.context_processor
def inject_globals():
    conn = db.get_connection()
    profile = conn.execute("SELECT * FROM company_profile WHERE id = 1").fetchone()
    conn.close()
    symbol = CURRENCY_SYMBOL.get(profile["currency"], profile["currency"]) if profile else "\u20b9"
    return {
        "company": profile,
        "currency_symbol": symbol,
        "today": date.today().isoformat(),
    }


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@app.route("/")
def dashboard():
    conn = db.get_connection()
    refresh_overdue_statuses(conn)

    invoices = conn.execute(
        "SELECT invoices.*, clients.name AS client_name FROM invoices "
        "JOIN clients ON clients.id = invoices.client_id ORDER BY invoices.id DESC"
    ).fetchall()

    enriched = [invoice_with_totals(conn, inv) for inv in invoices]

    total_revenue = sum(e["totals"]["total"] for e in enriched if e["invoice"]["status"] != "cancelled")
    total_paid = sum(e["paid"] for e in enriched)
    total_outstanding = sum(e["balance"] for e in enriched if e["invoice"]["status"] in ("sent", "overdue"))
    overdue_count = sum(1 for e in enriched if e["invoice"]["status"] == "overdue")
    client_count = conn.execute("SELECT COUNT(*) AS c FROM clients").fetchone()["c"]

    recent = enriched[:6]
    conn.close()

    stats = {
        "total_revenue": round(total_revenue, 2),
        "total_paid": round(total_paid, 2),
        "total_outstanding": round(total_outstanding, 2),
        "overdue_count": overdue_count,
        "invoice_count": len(enriched),
        "client_count": client_count,
    }
    return render_template("index.html", stats=stats, recent=recent)


# ---------------------------------------------------------------------------
# Clients
# ---------------------------------------------------------------------------

@app.route("/clients")
def clients_list():
    conn = db.get_connection()
    q = request.args.get("q", "").strip()
    if q:
        rows = conn.execute(
            "SELECT * FROM clients WHERE name LIKE ? OR email LIKE ? ORDER BY name",
            (f"%{q}%", f"%{q}%"),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM clients ORDER BY name").fetchall()

    clients = []
    for c in rows:
        agg = conn.execute(
            "SELECT COUNT(*) AS invoice_count FROM invoices WHERE client_id = ?", (c["id"],)
        ).fetchone()
        clients.append({"client": c, "invoice_count": agg["invoice_count"]})
    conn.close()
    return render_template("clients.html", clients=clients, q=q)


@app.route("/clients/new", methods=["GET", "POST"])
def client_new():
    if request.method == "POST":
        conn = db.get_connection()
        conn.execute(
            "INSERT INTO clients (name, email, phone, address) VALUES (?, ?, ?, ?)",
            (request.form["name"].strip(), request.form.get("email", "").strip(),
             request.form.get("phone", "").strip(), request.form.get("address", "").strip()),
        )
        conn.commit()
        conn.close()
        flash("Client added.", "success")
        return redirect(url_for("clients_list"))
    return render_template("client_form.html", client=None)


@app.route("/clients/<int:client_id>/edit", methods=["GET", "POST"])
def client_edit(client_id):
    conn = db.get_connection()
    client = conn.execute("SELECT * FROM clients WHERE id = ?", (client_id,)).fetchone()
    if not client:
        conn.close()
        flash("Client not found.", "error")
        return redirect(url_for("clients_list"))

    if request.method == "POST":
        conn.execute(
            "UPDATE clients SET name = ?, email = ?, phone = ?, address = ? WHERE id = ?",
            (request.form["name"].strip(), request.form.get("email", "").strip(),
             request.form.get("phone", "").strip(), request.form.get("address", "").strip(), client_id),
        )
        conn.commit()
        conn.close()
        flash("Client updated.", "success")
        return redirect(url_for("clients_list"))

    conn.close()
    return render_template("client_form.html", client=client)


@app.route("/clients/<int:client_id>/delete", methods=["POST"])
def client_delete(client_id):
    conn = db.get_connection()
    in_use = conn.execute("SELECT COUNT(*) AS c FROM invoices WHERE client_id = ?", (client_id,)).fetchone()["c"]
    if in_use:
        flash("Cannot delete a client that has invoices. Delete their invoices first.", "error")
    else:
        conn.execute("DELETE FROM clients WHERE id = ?", (client_id,))
        conn.commit()
        flash("Client removed.", "success")
    conn.close()
    return redirect(url_for("clients_list"))


# ---------------------------------------------------------------------------
# Invoices
# ---------------------------------------------------------------------------

@app.route("/invoices")
def invoices_list():
    conn = db.get_connection()
    refresh_overdue_statuses(conn)

    status = request.args.get("status", "")
    q = request.args.get("q", "").strip()

    query = (
        "SELECT invoices.*, clients.name AS client_name FROM invoices "
        "JOIN clients ON clients.id = invoices.client_id WHERE 1=1"
    )
    params = []
    if status:
        query += " AND invoices.status = ?"
        params.append(status)
    if q:
        query += " AND (invoices.invoice_number LIKE ? OR clients.name LIKE ?)"
        params.extend([f"%{q}%", f"%{q}%"])
    query += " ORDER BY invoices.id DESC"

    rows = conn.execute(query, params).fetchall()
    enriched = [invoice_with_totals(conn, r) for r in rows]
    conn.close()
    return render_template("invoices.html", invoices=enriched, status=status, q=q)


@app.route("/invoices/new", methods=["GET", "POST"])
def invoice_new():
    conn = db.get_connection()

    if request.method == "POST":
        descriptions = request.form.getlist("description[]")
        quantities = request.form.getlist("quantity[]")
        prices = request.form.getlist("unit_price[]")

        items = [
            (d.strip(), float(q or 0), float(p or 0))
            for d, q, p in zip(descriptions, quantities, prices) if d.strip()
        ]
        if not items:
            flash("Add at least one line item.", "error")
            clients = conn.execute("SELECT * FROM clients ORDER BY name").fetchall()
            conn.close()
            return render_template("invoice_form.html", invoice=None, items=[], clients=clients,
                                    next_number=next_invoice_number(db.get_connection()))

        invoice_number = request.form.get("invoice_number") or next_invoice_number(conn)
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO invoices (invoice_number, client_id, issue_date, due_date, status, "
            "tax_rate, discount, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                invoice_number, request.form["client_id"], request.form["issue_date"],
                request.form["due_date"], request.form.get("status", "draft"),
                float(request.form.get("tax_rate") or 0), float(request.form.get("discount") or 0),
                request.form.get("notes", "").strip(),
            ),
        )
        invoice_id = cur.lastrowid
        for description, qty, price in items:
            cur.execute(
                "INSERT INTO invoice_items (invoice_id, description, quantity, unit_price) "
                "VALUES (?, ?, ?, ?)",
                (invoice_id, description, qty, price),
            )
        conn.commit()
        conn.close()
        flash(f"Invoice {invoice_number} created.", "success")
        return redirect(url_for("invoice_detail", invoice_id=invoice_id))

    clients = conn.execute("SELECT * FROM clients ORDER BY name").fetchall()
    next_number = next_invoice_number(conn)
    conn.close()
    if not clients:
        flash("Add a client before creating an invoice.", "error")
        return redirect(url_for("client_new"))
    return render_template("invoice_form.html", invoice=None, items=[], clients=clients, next_number=next_number)


@app.route("/invoices/<int:invoice_id>")
def invoice_detail(invoice_id):
    conn = db.get_connection()
    refresh_overdue_statuses(conn)
    invoice = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
    if not invoice:
        conn.close()
        flash("Invoice not found.", "error")
        return redirect(url_for("invoices_list"))

    client = conn.execute("SELECT * FROM clients WHERE id = ?", (invoice["client_id"],)).fetchone()
    data = invoice_with_totals(conn, invoice)
    payments = conn.execute(
        "SELECT * FROM payments WHERE invoice_id = ? ORDER BY payment_date DESC", (invoice_id,)
    ).fetchall()
    conn.close()
    return render_template("invoice_detail.html", client=client, payments=payments, **data)


@app.route("/invoices/<int:invoice_id>/edit", methods=["GET", "POST"])
def invoice_edit(invoice_id):
    conn = db.get_connection()
    invoice = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
    if not invoice:
        conn.close()
        flash("Invoice not found.", "error")
        return redirect(url_for("invoices_list"))

    if request.method == "POST":
        descriptions = request.form.getlist("description[]")
        quantities = request.form.getlist("quantity[]")
        prices = request.form.getlist("unit_price[]")
        items = [
            (d.strip(), float(q or 0), float(p or 0))
            for d, q, p in zip(descriptions, quantities, prices) if d.strip()
        ]
        conn.execute(
            "UPDATE invoices SET client_id=?, issue_date=?, due_date=?, status=?, tax_rate=?, "
            "discount=?, notes=? WHERE id=?",
            (
                request.form["client_id"], request.form["issue_date"], request.form["due_date"],
                request.form.get("status", invoice["status"]), float(request.form.get("tax_rate") or 0),
                float(request.form.get("discount") or 0), request.form.get("notes", "").strip(), invoice_id,
            ),
        )
        conn.execute("DELETE FROM invoice_items WHERE invoice_id = ?", (invoice_id,))
        for description, qty, price in items:
            conn.execute(
                "INSERT INTO invoice_items (invoice_id, description, quantity, unit_price) "
                "VALUES (?, ?, ?, ?)",
                (invoice_id, description, qty, price),
            )
        conn.commit()
        conn.close()
        flash("Invoice updated.", "success")
        return redirect(url_for("invoice_detail", invoice_id=invoice_id))

    clients = conn.execute("SELECT * FROM clients ORDER BY name").fetchall()
    items = conn.execute("SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY id", (invoice_id,)).fetchall()
    conn.close()
    return render_template("invoice_form.html", invoice=invoice, items=items, clients=clients, next_number=None)


@app.route("/invoices/<int:invoice_id>/delete", methods=["POST"])
def invoice_delete(invoice_id):
    conn = db.get_connection()
    conn.execute("DELETE FROM invoices WHERE id = ?", (invoice_id,))
    conn.commit()
    conn.close()
    flash("Invoice deleted.", "success")
    return redirect(url_for("invoices_list"))


@app.route("/invoices/<int:invoice_id>/status", methods=["POST"])
def invoice_update_status(invoice_id):
    new_status = request.form.get("status")
    conn = db.get_connection()
    conn.execute("UPDATE invoices SET status = ? WHERE id = ?", (new_status, invoice_id))
    conn.commit()
    conn.close()
    flash("Invoice status updated.", "success")
    return redirect(url_for("invoice_detail", invoice_id=invoice_id))


@app.route("/invoices/<int:invoice_id>/payments", methods=["POST"])
def invoice_add_payment(invoice_id):
    conn = db.get_connection()
    amount = float(request.form.get("amount") or 0)
    if amount <= 0:
        flash("Enter a valid payment amount.", "error")
        conn.close()
        return redirect(url_for("invoice_detail", invoice_id=invoice_id))

    conn.execute(
        "INSERT INTO payments (invoice_id, amount, payment_date, method, note) VALUES (?, ?, ?, ?, ?)",
        (
            invoice_id, amount, request.form.get("payment_date") or date.today().isoformat(),
            request.form.get("method", "cash"), request.form.get("note", "").strip(),
        ),
    )

    invoice = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
    data = invoice_with_totals(conn, invoice)
    new_paid = data["paid"] + amount
    if new_paid >= data["totals"]["total"] - 0.01:
        conn.execute("UPDATE invoices SET status = 'paid' WHERE id = ?", (invoice_id,))

    conn.commit()
    conn.close()
    flash("Payment recorded.", "success")
    return redirect(url_for("invoice_detail", invoice_id=invoice_id))


@app.route("/invoices/<int:invoice_id>/print")
def invoice_print(invoice_id):
    conn = db.get_connection()
    invoice = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
    if not invoice:
        conn.close()
        flash("Invoice not found.", "error")
        return redirect(url_for("invoices_list"))
    client = conn.execute("SELECT * FROM clients WHERE id = ?", (invoice["client_id"],)).fetchone()
    data = invoice_with_totals(conn, invoice)
    conn.close()
    return render_template("invoice_print.html", client=client, **data)


@app.route("/favicon.ico")
def favicon():
    return "", 204


# ---------------------------------------------------------------------------
# Settings & System Reset
# ---------------------------------------------------------------------------

@app.route("/settings")
def settings():
    conn = db.get_connection()
    profile = conn.execute("SELECT * FROM company_profile WHERE id = 1").fetchone()
    
    invoice_count = conn.execute("SELECT COUNT(*) AS c FROM invoices").fetchone()["c"]
    client_count = conn.execute("SELECT COUNT(*) AS c FROM clients").fetchone()["c"]
    payment_count = conn.execute("SELECT COUNT(*) AS c FROM payments").fetchone()["c"]
    items_count = conn.execute("SELECT COUNT(*) AS c FROM invoice_items").fetchone()["c"]

    db_size_bytes = 0
    if os.path.exists(db.DB_PATH):
        db_size_bytes = os.path.getsize(db.DB_PATH)
    db_size_kb = round(db_size_bytes / 1024, 2)

    conn.close()

    currencies = [
        ("INR", "INR (₹) - Indian Rupee"),
        ("USD", "USD ($) - US Dollar"),
        ("EUR", "EUR (€) - Euro"),
        ("GBP", "GBP (£) - British Pound"),
        ("AUD", "AUD (A$) - Australian Dollar"),
        ("CAD", "CAD (C$) - Canadian Dollar"),
        ("SGD", "SGD (S$) - Singapore Dollar"),
        ("AED", "AED (AED) - UAE Dirham"),
        ("JPY", "JPY (¥) - Japanese Yen"),
    ]

    stats = {
        "invoice_count": invoice_count,
        "client_count": client_count,
        "payment_count": payment_count,
        "items_count": items_count,
        "db_size_kb": db_size_kb,
        "db_path": db.DB_PATH,
    }

    return render_template("settings.html", profile=profile, currencies=currencies, stats=stats)


@app.route("/settings/profile", methods=["POST"])
def settings_update_profile():
    conn = db.get_connection()
    conn.execute(
        "UPDATE company_profile SET company_name = ?, tagline = ?, email = ?, phone = ?, "
        "address = ?, currency = ?, default_tax_rate = ?, invoice_prefix = ?, default_notes = ? "
        "WHERE id = 1",
        (
            request.form["company_name"].strip(),
            request.form.get("tagline", "").strip(),
            request.form.get("email", "").strip(),
            request.form.get("phone", "").strip(),
            request.form.get("address", "").strip(),
            request.form.get("currency", "INR"),
            float(request.form.get("default_tax_rate") or 0),
            request.form.get("invoice_prefix", "INV").strip() or "INV",
            request.form.get("default_notes", "").strip(),
        ),
    )
    conn.commit()
    conn.close()
    flash("Company profile & invoice defaults updated successfully.", "success")
    return redirect(url_for("settings"))


@app.route("/settings/delete-all-invoices", methods=["POST"])
def settings_delete_all_invoices():
    conn = db.get_connection()
    try:
        conn.execute("DELETE FROM payments")
        conn.execute("DELETE FROM invoice_items")
        conn.execute("DELETE FROM invoices")
        # Reset sqlite autoincrement sequence for deleted tables
        conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('invoices', 'invoice_items', 'payments')")
        conn.commit()
        flash("All invoices, line items, and payment history have been deleted.", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Error deleting invoices: {str(e)}", "error")
    finally:
        conn.close()
    return redirect(url_for("settings"))


@app.route("/settings/reset-database", methods=["POST"])
def settings_reset_database():
    action = request.form.get("action", "reseed")
    conn = db.get_connection()
    try:
        conn.execute("DELETE FROM payments")
        conn.execute("DELETE FROM invoice_items")
        conn.execute("DELETE FROM invoices")
        conn.execute("DELETE FROM clients")
        conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('clients', 'invoices', 'invoice_items', 'payments')")
        conn.commit()

        if action == "reseed":
            db._seed_sample_data(conn)
            flash("Database reset complete! Initial sample clients and invoices restored.", "success")
        else:
            flash("Database factory reset complete! All clients and invoices cleared.", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Error resetting database: {str(e)}", "error")
    finally:
        conn.close()
    return redirect(url_for("settings"))


@app.route("/settings/export-data")
def settings_export_data():
    conn = db.get_connection()
    company = dict(conn.execute("SELECT * FROM company_profile WHERE id = 1").fetchone())
    clients = [dict(r) for r in conn.execute("SELECT * FROM clients").fetchall()]
    invoices = [dict(r) for r in conn.execute("SELECT * FROM invoices").fetchall()]
    items = [dict(r) for r in conn.execute("SELECT * FROM invoice_items").fetchall()]
    payments = [dict(r) for r in conn.execute("SELECT * FROM payments").fetchall()]
    conn.close()

    export_payload = {
        "exported_at": datetime.now().isoformat(),
        "company_profile": company,
        "clients": clients,
        "invoices": invoices,
        "invoice_items": items,
        "payments": payments,
    }

    json_data = json.dumps(export_payload, indent=2)
    filename = f"billing_backup_{date.today().isoformat()}.json"

    return Response(
        json_data,
        mimetype="application/json",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# ---------------------------------------------------------------------------
# Small JSON endpoint for live totals preview while building an invoice
# ---------------------------------------------------------------------------

@app.route("/api/calc-totals", methods=["POST"])
def api_calc_totals():
    payload = request.get_json(force=True)
    items = payload.get("items", [])
    totals = compute_invoice_totals(
        [{"quantity": i.get("quantity", 0), "unit_price": i.get("unit_price", 0)} for i in items],
        payload.get("tax_rate", 0),
        payload.get("discount", 0),
    )
    return jsonify(totals)


# Auto-initialize database on startup (for Vercel serverless / WSGI deployment)
try:
    db.init_db()
except Exception as e:
    print("Database initialization note:", e)


if __name__ == "__main__":
    app.run(debug=True, port=5050)

