"""Durable job attempts and last successful publication; single executor in v1."""
from dataclasses import dataclass
from pathlib import Path
import sqlite3
import uuid
from datetime import datetime, timezone


@dataclass(frozen=True)
class Record:
    competition_id: int
    job: str
    status: str
    fingerprint: str
    attempt_id: str
    detail: str
    updated_utc: str
    good_fingerprint: str | None
    receipt_path: str | None
    receipt_sha256: str | None


SCHEMA = '''CREATE TABLE IF NOT EXISTS jobs (
 competition_id INTEGER NOT NULL, job TEXT NOT NULL, status TEXT NOT NULL,
 fingerprint TEXT NOT NULL, attempt_id TEXT NOT NULL, detail TEXT NOT NULL,
 updated_utc TEXT NOT NULL, good_fingerprint TEXT, receipt_path TEXT,
 receipt_sha256 TEXT, PRIMARY KEY (competition_id, job))'''


def utc():
    return datetime.now(timezone.utc).isoformat()


class State:
    def __init__(self, path, *, readonly=False):
        self.path = Path(path).resolve()
        self.db = None
        self.readonly = readonly
        if readonly:
            if self.path.is_file():
                self.db = sqlite3.connect(self.path.as_uri()+'?mode=ro', uri=True)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(self.path)
            with self.db:
                self.db.execute(SCHEMA)
        if self.db is not None:
            self.db.row_factory = sqlite3.Row

    def __enter__(self):
        return self

    def __exit__(self, *args):
        if self.db is not None:
            self.db.close()

    def get(self, comp, job):
        if self.db is None:
            return None
        row = self.db.execute('SELECT * FROM jobs WHERE competition_id=? AND job=?', (comp, job)).fetchone()
        return Record(**dict(row)) if row else None

    def start(self, comp, job, fingerprint):
        if self.readonly:
            raise ValueError('Read-only job state')
        attempt = uuid.uuid4().hex
        with self.db:
            cur = self.db.execute('''INSERT INTO jobs (competition_id,job,status,fingerprint,attempt_id,detail,updated_utc)
                VALUES (?,?,'RUNNING',?,?, '',?) ON CONFLICT(competition_id,job) DO UPDATE SET
                status='RUNNING',fingerprint=excluded.fingerprint,attempt_id=excluded.attempt_id,
                detail='',updated_utc=excluded.updated_utc WHERE jobs.status!='RUNNING' ''',
                (comp, job, fingerprint, attempt, utc()))
            if cur.rowcount != 1:
                raise ValueError('Job already RUNNING; recover explicitly first')
        return attempt

    def finish(self, comp, job, attempt, status, *, detail='', receipt_path=None, receipt_sha256=None):
        if self.readonly:
            raise ValueError('Read-only job state')
        if status not in ('COMPLETE', 'FAILED', 'UNAVAILABLE'):
            raise ValueError('Invalid terminal status')
        if bool(receipt_path) != bool(receipt_sha256):
            raise ValueError('Receipt path and hash must be supplied together')
        if status == 'FAILED' and receipt_path:
            raise ValueError('FAILED cannot publish a receipt')
        if status == 'COMPLETE' and not (receipt_path and receipt_sha256):
            raise ValueError('COMPLETE requires a publication receipt')
        with self.db:
            if status in ('COMPLETE', 'UNAVAILABLE') and receipt_path:
                cur = self.db.execute('''UPDATE jobs SET status=?,detail=?,updated_utc=?,
                    good_fingerprint=fingerprint,receipt_path=?,receipt_sha256=?
                    WHERE competition_id=? AND job=? AND attempt_id=? AND status='RUNNING' ''',
                    (status, detail, utc(), str(receipt_path), receipt_sha256, comp, job, attempt))
            else:
                cur = self.db.execute('''UPDATE jobs SET status=?,detail=?,updated_utc=?
                    WHERE competition_id=? AND job=? AND attempt_id=? AND status='RUNNING' ''',
                    (status, detail, utc(), comp, job, attempt))
            if cur.rowcount != 1:
                raise ValueError('Attempt is not active')

    def recover(self, comp, job, attempt):
        """Caller must first establish that the previous executor is no longer active."""
        self.finish(comp, job, attempt, 'FAILED', detail='INTERRUPTED_ATTEMPT')
