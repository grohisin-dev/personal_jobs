import sqlite3
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB_PATH = Path(__file__).with_name("jobs.db")


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def connect():
    db = sqlite3.connect(DB_PATH, factory=ClosingConnection)
    db.row_factory = sqlite3.Row
    return db


def init_db():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS jobs (
          id INTEGER PRIMARY KEY,
          source TEXT NOT NULL,
          external_id TEXT NOT NULL,
          title TEXT NOT NULL,
          company TEXT NOT NULL DEFAULT '',
          location TEXT NOT NULL DEFAULT '',
          posted_at TEXT,
          url TEXT NOT NULL,
          description TEXT NOT NULL DEFAULT '',
          experience_min INTEGER,
          experience_max INTEGER,
          scraped_at TEXT NOT NULL,
          UNIQUE(source, external_id)
        );
        CREATE INDEX IF NOT EXISTS idx_jobs_posted_at ON jobs(posted_at);
        CREATE TABLE IF NOT EXISTS scrape_runs (
          id INTEGER PRIMARY KEY,
          started_at TEXT NOT NULL,
          finished_at TEXT,
          status TEXT NOT NULL,
          found INTEGER NOT NULL DEFAULT 0,
          error TEXT
        );
        CREATE TABLE IF NOT EXISTS users (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          email TEXT NOT NULL COLLATE NOCASE UNIQUE,
          password_hash TEXT NOT NULL,
          created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions (
          token_hash TEXT PRIMARY KEY,
          user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          expires_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS applications (
          id INTEGER PRIMARY KEY,
          user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
          status TEXT NOT NULL CHECK(status IN ('opened','applied','interview','offer','rejected')),
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          UNIQUE(user_id, job_id)
        );
        CREATE INDEX IF NOT EXISTS idx_applications_user ON applications(user_id, status);
        """)
        columns = {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}
        if "experience_min" not in columns:
            db.execute("ALTER TABLE jobs ADD COLUMN experience_min INTEGER")
        if "experience_max" not in columns:
            db.execute("ALTER TABLE jobs ADD COLUMN experience_max INTEGER")


def upsert_jobs(jobs):
    with connect() as db:
        for job in jobs:
            job = {"experience_min": None, "experience_max": None, **job}
            db.execute("""
              INSERT INTO jobs
                (source, external_id, title, company, location, posted_at, url, description,
                 experience_min, experience_max, scraped_at)
              VALUES
                (:source, :external_id, :title, :company, :location, :posted_at, :url, :description,
                 :experience_min, :experience_max, :scraped_at)
              ON CONFLICT(source, external_id) DO UPDATE SET
                title=excluded.title, company=excluded.company,
                location=excluded.location, posted_at=excluded.posted_at,
                url=excluded.url, description=excluded.description,
                experience_min=excluded.experience_min,
                experience_max=excluded.experience_max,
                scraped_at=excluded.scraped_at
            """, job)


def list_jobs(date_from=None, date_to=None, query=None, experience=None,
              experience_min=None, experience_max=None, include_unspecified=True,
              user_id=None, source_group=None):
    clauses, params = [], []
    if date_from:
        clauses.append("posted_at >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("posted_at <= ?")
        params.append(date_to)
    if query:
        clauses.append("(title LIKE ? OR company LIKE ? OR location LIKE ?)")
        params.extend([f"%{query}%"] * 3)
    source_groups = {
        "crawler": ("source IN ('Company careers','Lever','Ashby')", []),
        "linkedin": ("source = ?", ["LinkedIn"]),
        "remote": ("source = ?", ["Remote OK"]),
        "direct": ("source LIKE ?", ["Direct ATS · %"]),
    }
    if source_group in source_groups:
        clause, source_params = source_groups[source_group]
        clauses.append(clause)
        params.extend(source_params)
    if experience is not None:
        clauses.append("experience_min IS NOT NULL AND experience_min <= ? AND (experience_max IS NULL OR experience_max >= ?)")
        params.extend([experience, experience])
    if experience_min is not None and experience_max is not None:
        overlap = "(experience_min <= ? AND (experience_max IS NULL OR experience_max >= ?))"
        if include_unspecified:
            overlap = f"(experience_min IS NULL OR {overlap})"
        clauses.append(overlap)
        params.extend([experience_max, experience_min])
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with connect() as db:
        if user_id:
            sql = ("SELECT jobs.*, applications.status AS application_status FROM jobs "
                   "LEFT JOIN applications ON applications.job_id=jobs.id AND applications.user_id=?")
            params = [user_id, *params]
        else:
            sql = "SELECT jobs.*, NULL AS application_status FROM jobs"
        return [dict(row) for row in db.execute(
            sql + where + " ORDER BY posted_at IS NULL, posted_at DESC, jobs.id DESC", params
        )]


def _password_hash(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return f"{salt.hex()}:{digest.hex()}"


def create_user(name, email, password):
    now = datetime.now(timezone.utc).isoformat()
    with connect() as db:
        cursor = db.execute(
            "INSERT INTO users(name,email,password_hash,created_at) VALUES(?,?,?,?)",
            (name.strip(), email.strip().lower(), _password_hash(password), now),
        )
        return {"id": cursor.lastrowid, "name": name.strip(), "email": email.strip().lower()}


def authenticate(email, password):
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE email=?", (email.strip().lower(),)).fetchone()
    if not row:
        return None
    salt_hex, expected = row["password_hash"].split(":", 1)
    actual = _password_hash(password, bytes.fromhex(salt_hex)).split(":", 1)[1]
    return {"id": row["id"], "name": row["name"], "email": row["email"]} if hmac.compare_digest(actual, expected) else None


def create_session(user_id):
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    expires = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    with connect() as db:
        db.execute("INSERT INTO sessions(token_hash,user_id,expires_at) VALUES(?,?,?)", (token_hash, user_id, expires))
    return token


def user_for_session(token):
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    now = datetime.now(timezone.utc).isoformat()
    with connect() as db:
        row = db.execute("""SELECT users.id,users.name,users.email FROM sessions
          JOIN users ON users.id=sessions.user_id WHERE token_hash=? AND expires_at>?""",
          (token_hash, now)).fetchone()
    return dict(row) if row else None


def delete_session(token):
    if token:
        with connect() as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256(token.encode()).hexdigest(),))


def track_application(user_id, job_id, status):
    now = datetime.now(timezone.utc).isoformat()
    with connect() as db:
        db.execute("""INSERT INTO applications(user_id,job_id,status,created_at,updated_at)
          VALUES(?,?,?,?,?) ON CONFLICT(user_id,job_id) DO UPDATE SET
          status=CASE WHEN applications.status='applied' AND excluded.status='opened' THEN applications.status ELSE excluded.status END,
          updated_at=excluded.updated_at""", (user_id, job_id, status, now, now))


def application_summary(user_id):
    with connect() as db:
        counts = {row["status"]: row["count"] for row in db.execute(
            "SELECT status,COUNT(*) AS count FROM applications WHERE user_id=? GROUP BY status", (user_id,)
        )}
        rows = db.execute("""SELECT applications.status,applications.updated_at,jobs.title,jobs.company,jobs.url
          FROM applications JOIN jobs ON jobs.id=applications.job_id WHERE applications.user_id=?
          ORDER BY applications.updated_at DESC LIMIT 50""", (user_id,)).fetchall()
    return {"counts": counts, "applications": [dict(row) for row in rows]}


def start_run(started_at):
    with connect() as db:
        cursor = db.execute(
            "INSERT INTO scrape_runs(started_at, status) VALUES (?, 'running')", (started_at,)
        )
        return cursor.lastrowid


def finish_run(run_id, finished_at, status, found=0, error=None):
    with connect() as db:
        db.execute(
            "UPDATE scrape_runs SET finished_at=?, status=?, found=?, error=? WHERE id=?",
            (finished_at, status, found, error, run_id),
        )


def latest_run():
    with connect() as db:
        row = db.execute("SELECT * FROM scrape_runs ORDER BY id DESC LIMIT 1").fetchone()
        return dict(row) if row else None
