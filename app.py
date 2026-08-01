import json
import mimetypes
import os
import sqlite3
import threading
from collections import Counter
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from http.cookies import SimpleCookie

import db
from scrapers import fetch_all_sources

ROOT = Path(__file__).parent
STATIC = ROOT / "static"
scrape_lock = threading.Lock()


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def scrape():
    if not scrape_lock.acquire(blocking=False):
        return False
    run_id = db.start_run(utc_now())
    try:
        jobs, warnings = fetch_all_sources()
        db.upsert_jobs(jobs)
        db.finish_run(run_id, utc_now(), "complete", len(jobs), "; ".join(warnings) or None)
    except Exception as exc:
        db.finish_run(run_id, utc_now(), "failed", error=str(exc)[:500])
    finally:
        scrape_lock.release()
    return True


class Handler(BaseHTTPRequestHandler):
    def json(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def body_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(length) or b"{}")

    def session_token(self):
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        return cookie.get("session").value if cookie.get("session") else None

    def current_user(self):
        return db.user_for_session(self.session_token())

    def require_user(self):
        user = self.current_user()
        if not user:
            self.json({"error": "Please sign in."}, 401)
        return user

    def auth_response(self, user, status=200):
        token = db.create_session(user["id"])
        body = json.dumps({"user": user}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Set-Cookie", f"session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=2592000")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/jobs":
            user = self.require_user()
            if not user:
                return
            query = parse_qs(parsed.query)
            experience = query.get("experience", [None])[0]
            exp_min = query.get("exp_min", [None])[0]
            exp_max = query.get("exp_max", [None])[0]
            jobs = db.list_jobs(
                query.get("from", [None])[0],
                query.get("to", [None])[0],
                query.get("q", [None])[0],
                int(experience) if experience is not None and experience.isdigit() else None,
                int(exp_min) if exp_min and exp_min.isdigit() else None,
                int(exp_max) if exp_max and exp_max.isdigit() else None,
                query.get("include_unspecified", ["true"])[0] == "true",
                user["id"],
                query.get("source", [None])[0],
            )
            return self.json({"jobs": jobs, "count": len(jobs),
                              "sources": dict(Counter(job["source"] for job in jobs))})
        if parsed.path == "/api/status":
            return self.json({
                "run": db.latest_run(),
                "integrations": {"job_listings_api": bool(os.environ.get("JLA_API_KEY", "").strip())},
            })
        if parsed.path == "/api/me":
            return self.json({"user": self.current_user()})
        if parsed.path == "/api/applications":
            user = self.require_user()
            return self.json(db.application_summary(user["id"])) if user else None
        path = STATIC / ("index.html" if parsed.path == "/" else parsed.path.lstrip("/"))
        if not path.is_file() or STATIC not in path.resolve().parents:
            return self.send_error(404)
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(path)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/auth/register":
            data = self.body_json()
            name, email, password = data.get("name", "").strip(), data.get("email", "").strip(), data.get("password", "")
            if len(name) < 2 or "@" not in email or len(password) < 8:
                return self.json({"error": "Use your name, a valid email, and at least 8 password characters."}, 400)
            try:
                return self.auth_response(db.create_user(name, email, password), 201)
            except sqlite3.IntegrityError:
                return self.json({"error": "An account with this email already exists."}, 409)
        if path == "/api/auth/login":
            data = self.body_json()
            user = db.authenticate(data.get("email", ""), data.get("password", ""))
            return self.auth_response(user) if user else self.json({"error": "Email or password is incorrect."}, 401)
        if path == "/api/auth/logout":
            db.delete_session(self.session_token())
            body = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Set-Cookie", "session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if path == "/api/applications":
            user = self.require_user()
            if not user:
                return
            data = self.body_json()
            status = data.get("status")
            if status not in {"opened", "applied", "interview", "offer", "rejected"}:
                return self.json({"error": "Invalid application status."}, 400)
            try:
                db.track_application(user["id"], int(data.get("job_id")), status)
            except (TypeError, ValueError, sqlite3.IntegrityError):
                return self.json({"error": "Invalid job."}, 400)
            return self.json(db.application_summary(user["id"]))
        if path != "/api/refresh":
            return self.send_error(404)
        if not self.require_user():
            return
        if scrape_lock.locked():
            return self.json({"started": False, "message": "A refresh is already running."}, 409)
        threading.Thread(target=scrape, daemon=True).start()
        self.json({"started": True}, 202)

    def log_message(self, fmt, *args):
        print(f"{self.address_string()} - {fmt % args}")


if __name__ == "__main__":
    db.init_db()
    server = ThreadingHTTPServer(("127.0.0.1", 8000), Handler)
    print("Angular Jobs India is running at http://127.0.0.1:8000")
    server.serve_forever()
