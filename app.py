import hmac
import http.client
import json
import os
import re
import sqlite3
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from flask import Flask, g, jsonify, render_template, request


FIELDS = ("name", "email", "worker_type", "department", "manager", "job_title", "start_date")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        DATABASE=os.environ.get("ONBOARDING_DATABASE", os.path.join(app.instance_path, "onboarding.sqlite3")),
        HR_USERNAME=os.environ.get("HR_USERNAME", ""),
        HR_PASSWORD=os.environ.get("HR_PASSWORD", ""),
        PAYROLL_URL=os.environ.get("PAYROLL_URL", ""),
        PAYROLL_TOKEN=os.environ.get("PAYROLL_TOKEN", ""),
        IDENTITY_URL=os.environ.get("IDENTITY_URL", ""),
        IDENTITY_TOKEN=os.environ.get("IDENTITY_TOKEN", ""),
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    if config:
        app.config.update(config)
    os.makedirs(os.path.dirname(os.path.abspath(app.config["DATABASE"])), exist_ok=True)

    def db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
        return g.db

    @app.teardown_appcontext
    def close_db(error):
        if "db" in g:
            g.db.close()

    with app.app_context():
        db().execute("""
            CREATE TABLE IF NOT EXISTS people (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL, email TEXT NOT NULL,
                worker_type TEXT NOT NULL, department TEXT NOT NULL,
                manager TEXT NOT NULL, job_title TEXT NOT NULL, start_date TEXT NOT NULL,
                payroll_status TEXT NOT NULL DEFAULT 'not sent',
                identity_status TEXT NOT NULL DEFAULT 'not sent'
            )
        """)
        db().commit()

    @app.before_request
    def protect():
        username, password = app.config["HR_USERNAME"], app.config["HR_PASSWORD"]
        if not username or not password:
            return jsonify(error="HR credentials are not configured."), 503
        auth = request.authorization
        if not auth or not (
            hmac.compare_digest((auth.username or "").encode(), username.encode())
            and hmac.compare_digest((auth.password or "").encode(), password.encode())
        ):
            return ("Authentication required", 401, {"WWW-Authenticate": 'Basic realm="HR onboarding", charset="UTF-8"'})
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            origin = request.headers.get("Origin")
            if origin and origin.rstrip("/") != request.host_url.rstrip("/"):
                return jsonify(error="Cross-origin requests are not allowed."), 403
            if not request.is_json:
                return jsonify(error="Content-Type must be application/json."), 415

    @app.after_request
    def security_headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        return response

    def person_or_404(person_id):
        return db().execute("SELECT * FROM people WHERE id = ?", (person_id,)).fetchone()

    def validate_person(data):
        if not isinstance(data, dict):
            return None, "A JSON object is required."
        values = {}
        for field in FIELDS:
            value = data.get(field)
            if not isinstance(value, str) or not value.strip() or len(value.strip()) > 200:
                return None, f"{field} is required and must be at most 200 characters."
            values[field] = value.strip()
        if values["worker_type"] not in ("Employee", "Contractor"):
            return None, "worker_type must be Employee or Contractor."
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", values["email"]):
            return None, "Enter a valid email address."
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", values["start_date"]):
                raise ValueError
            date.fromisoformat(values["start_date"])
        except ValueError:
            return None, "Enter a valid start date (YYYY-MM-DD)."
        return values, None

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/people")
    def list_people():
        rows = db().execute("SELECT * FROM people ORDER BY id DESC").fetchall()
        return jsonify([dict(row) for row in rows])

    @app.post("/api/people")
    def create_person():
        values, error = validate_person(request.get_json(silent=True))
        if error:
            return jsonify(error=error), 400
        cursor = db().execute(
            "INSERT INTO people (name, email, worker_type, department, manager, job_title, start_date) VALUES (?, ?, ?, ?, ?, ?, ?)",
            tuple(values[field] for field in FIELDS),
        )
        db().commit()
        return jsonify(dict(person_or_404(cursor.lastrowid))), 201

    @app.put("/api/people/<int:person_id>")
    def update_person(person_id):
        if not person_or_404(person_id):
            return jsonify(error="Person not found."), 404
        values, error = validate_person(request.get_json(silent=True))
        if error:
            return jsonify(error=error), 400
        db().execute(
            """UPDATE people SET name=?, email=?, worker_type=?, department=?, manager=?,
               job_title=?, start_date=?, payroll_status='not sent', identity_status='not sent'
               WHERE id=?""",
            tuple(values[field] for field in FIELDS) + (person_id,),
        )
        db().commit()
        return jsonify(dict(person_or_404(person_id)))

    @app.post("/api/people/<int:person_id>/sync/<system>")
    def sync_person(person_id, system):
        if system not in ("payroll", "identity"):
            return jsonify(error="Unknown integration."), 404
        person = person_or_404(person_id)
        if not person:
            return jsonify(error="Person not found."), 404
        url = app.config[system.upper() + "_URL"]
        token = app.config[system.upper() + "_TOKEN"]
        try:
            parsed = urlsplit(url)
            hostname = parsed.hostname
        except ValueError:
            hostname = None
        if not hostname or parsed.scheme != "https" or parsed.username or parsed.password:
            return jsonify(error=f"{system.capitalize()} integration is not configured with an HTTPS URL."), 503
        payload = {field: person[field] for field in ("id",) + FIELDS}
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        outbound = Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
        try:
            with build_opener(NoRedirect).open(outbound, timeout=10) as response:
                if not 200 <= response.status < 300:
                    return jsonify(error=f"{system.capitalize()} integration rejected the request."), 502
        except (HTTPError, URLError, OSError, http.client.HTTPException, ValueError):
            return jsonify(error=f"{system.capitalize()} integration failed. Check its configuration and service logs."), 502
        conditions = " AND ".join(f"{field}=?" for field in FIELDS)
        db().execute(
            f"UPDATE people SET {system}_status='sent' WHERE id=? AND {conditions}",
            (person_id,) + tuple(person[field] for field in FIELDS),
        )
        db().commit()
        return jsonify(dict(person_or_404(person_id)))

    @app.post("/api/assistant")
    def assistant():
        data = request.get_json(silent=True)
        message = data.get("message") if isinstance(data, dict) else None
        if not isinstance(message, str) or not message.strip() or len(message) > 500:
            return jsonify(error="Enter a message of at most 500 characters."), 400
        text = message.lower()
        if "count" in text or "how many" in text:
            count = db().execute("SELECT COUNT(*) FROM people").fetchone()[0]
            reply = f"There {'is' if count == 1 else 'are'} {count} {'person' if count == 1 else 'people'} in the onboarding directory."
        elif "payroll" in text or "identity" in text or "sync" in text:
            reply = "Open a person's record and use Send to payroll or Send to identity. An administrator must configure each integration first."
        elif "edit" in text or "update" in text or "manager" in text or "department" in text:
            reply = "Select Edit on a person's card to update their details, department, or manager. Changes require sending the updated record again."
        else:
            reply = "I can help with onboarding. Ask how to update a manager or department, sync payroll or identity, or count people."
        return jsonify(reply=reply)

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000)
