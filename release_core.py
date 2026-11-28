"""Package finite settlement snapshots and keep a transactional local release history."""
from __future__ import annotations

import hashlib
import io
import json
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo

from payload import build_files


FILES = {"index.html", "style.css", "snapshot.json"}
VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
MAX_ARCHIVE = 4 * 1024 * 1024


class ReleaseError(ValueError):
    """An operator can correct the target, candidate or requested transition."""


def encode_candidate(version):
    if not VERSION.fullmatch(version):
        raise ReleaseError("Use a release version of 1–64 letters, digits, dots, dashes or underscores.")
    try:
        files = build_files(version)
    except ValueError as exc:
        raise ReleaseError(f"Settlement fixture validation failed: {exc}") from exc
    stream = io.BytesIO()
    with ZipFile(stream, "w", compression=ZIP_STORED) as bundle:
        for name, data in sorted(files.items()):
            member = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            bundle.writestr(member, data)
    candidate = stream.getvalue()
    inspect_candidate(candidate)
    return candidate


def read_candidate(path):
    if path.stat().st_size > MAX_ARCHIVE:
        raise ReleaseError("The release archive exceeds the local target limit.")
    return path.read_bytes()


def inspect_candidate(data):
    try:
        if len(data) > MAX_ARCHIVE:
            raise ReleaseError("The release archive exceeds the local target limit.")
        with ZipFile(io.BytesIO(data)) as bundle:
            names = bundle.namelist()
            if len(names) != len(FILES) or set(names) != FILES:
                raise ReleaseError("The release must contain exactly the report, stylesheet and snapshot.")
            if sum(item.file_size for item in bundle.infolist()) > MAX_ARCHIVE:
                raise ReleaseError("The uncompressed release is too large.")
            files = {name: bundle.read(name) for name in names}
        snapshot = json.loads(files["snapshot.json"])
        version, rows = snapshot["version"], snapshot["rows"]
        if not isinstance(version, str) or not VERSION.fullmatch(version):
            raise ReleaseError("Invalid release version.")
        if type(snapshot["schema"]) is not int or snapshot["schema"] != 1 or snapshot["currency"] != "INR":
            raise ReleaseError("Unsupported settlement data contract.")
        if not isinstance(rows, list) or not 1 <= len(rows) <= 1000:
            raise ReleaseError("A report needs between 1 and 1,000 settlement references.")
        expected = deposited = 0
        references = set()
        for row in rows:
            ref = row["reference"]
            if not isinstance(ref, str) or not ref.strip() or ref in references:
                raise ReleaseError("Settlement references must be present and distinct.")
            references.add(ref)
            amounts = row["expected_paise"], row["deposited_paise"]
            if any(type(value) is not int or value < 0 for value in amounts):
                raise ReleaseError("Settlement amounts must be nonnegative integer paise.")
            expected += amounts[0]
            deposited += amounts[1]
        totals = {"references": len(rows), "expected_paise": expected, "deposited_paise": deposited,
                  "difference_paise": expected - deposited}
        reported = snapshot["totals"]
        if reported != totals or any(type(value) is not int for value in reported.values()):
            raise ReleaseError("Settlement control totals do not agree with the transaction rows.")
        if "<html" not in files["index.html"].decode("utf-8").lower() or not files["style.css"].decode("utf-8").strip():
            raise ReleaseError("The report page or stylesheet is incomplete.")
    except (KeyError, TypeError, UnicodeError, json.JSONDecodeError, BadZipFile, NotImplementedError, RuntimeError) as exc:
        raise ReleaseError("Cannot read the release contents or settlement data contract.") from exc
    return version, files


@dataclass(frozen=True)
class Target:
    directory: Path
    environment: str
    port: int

    @classmethod
    def load(cls, directory):
        directory = Path(directory).resolve()
        path = directory / "target.json"
        if not path.is_file():
            raise ReleaseError(f"Missing {path}. Apply the Terraform plan first.")
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
            if (type(config["schema"]) is not int or config["schema"] != 1 or config["bind"] != "127.0.0.1"
                    or config["environment"] not in ("staging", "production")
                    or type(config["port"]) is not int or not 1024 <= config["port"] <= 65535):
                raise ReleaseError("Invalid local target configuration. Review the Terraform plan.")
        except (TypeError, KeyError, json.JSONDecodeError) as exc:
            raise ReleaseError("Unreadable target configuration. Review the Terraform plan.") from exc
        return cls(directory, config["environment"], config["port"])

    def connect(self):
        connection = sqlite3.connect(self.directory / "releases.sqlite3", timeout=15)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS artifact (
                    digest TEXT PRIMARY KEY, version TEXT NOT NULL UNIQUE, content BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS journal (
                    seq INTEGER PRIMARY KEY, action TEXT NOT NULL, digest TEXT NOT NULL REFERENCES artifact,
                    previous TEXT REFERENCES artifact, stamped TEXT NOT NULL);
            """)
            return connection
        except BaseException:
            connection.close()
            raise


def active_content(target):
    with closing(target.connect()) as db:
        row = db.execute("""SELECT artifact.digest, artifact.content FROM journal
                            JOIN artifact USING(digest) ORDER BY seq DESC LIMIT 1""").fetchone()
    if row is None:
        raise ReleaseError(f"No active release in {target.environment}.")
    data = row["content"]
    if hashlib.sha256(data).hexdigest() != row["digest"]:
        raise ReleaseError("The stored artifact failed its SHA-256 check.")
    return row["digest"], data


def activate(target, data, action):
    version, _ = inspect_candidate(data)
    digest = hashlib.sha256(data).hexdigest()
    with closing(target.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        latest = db.execute("SELECT digest FROM journal ORDER BY seq DESC LIMIT 1").fetchone()
        same_version = db.execute("SELECT digest FROM artifact WHERE version=?", (version,)).fetchone()
        if same_version and same_version["digest"] != digest:
            raise ReleaseError(f"Version {version} already names a different artifact.")
        if latest and latest["digest"] == digest:
            return {"outcome": "already-active", "environment": target.environment, "version": version, "sha256": digest}
        db.execute("INSERT OR IGNORE INTO artifact(digest,version,content) VALUES(?,?,?)", (digest, version, data))
        record(db, action, digest, latest["digest"] if latest else None)
    return {"outcome": action, "environment": target.environment, "version": version, "sha256": digest}


def record(db, action, digest, previous):
    stamped = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    db.execute("INSERT INTO journal(action,digest,previous,stamped) VALUES(?,?,?,?)", (action, digest, previous, stamped))


def deploy(target, data):
    if target.environment != "staging":
        raise ReleaseError("Deploy into staging first, then promote the verified artifact.")
    return activate(target, data, "deploy")


def promote(source, target, expected_data):
    if source.environment != "staging" or target.environment != "production" or source.directory == target.directory:
        raise ReleaseError("Promotion requires distinct staging and production targets.")
    digest, staged = active_content(source)
    if hashlib.sha256(expected_data).hexdigest() != digest:
        raise ReleaseError("Staging does not contain the artifact requested for promotion.")
    return activate(target, staged, "promote")


def rollback(target):
    with closing(target.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        latest = db.execute("SELECT action,digest,previous FROM journal ORDER BY seq DESC LIMIT 1").fetchone()
        if not latest or not latest["previous"]:
            raise ReleaseError("No earlier active release is available for rollback.")
        retry = latest["action"] == "rollback"
        digest = latest["digest"] if retry else latest["previous"]
        row = db.execute("SELECT version,content FROM artifact WHERE digest=?", (digest,)).fetchone()
        if hashlib.sha256(row["content"]).hexdigest() != digest:
            raise ReleaseError("The rollback artifact failed its SHA-256 check.")
        inspect_candidate(row["content"])
        if not retry:
            record(db, "rollback", digest, latest["digest"])
    return {"outcome": "already-rolled-back" if retry else "rollback", "environment": target.environment,
            "version": row["version"], "sha256": digest}


def status(target):
    with closing(target.connect()) as db:
        events = [dict(row) for row in db.execute("""
            SELECT j.seq, j.action, j.stamped AS at_utc, a.version, j.digest AS sha256, p.version AS prior_version
            FROM journal j JOIN artifact a ON a.digest=j.digest LEFT JOIN artifact p ON p.digest=j.previous
            ORDER BY j.seq DESC LIMIT 50""")]
    return {"environment": target.environment, "port": target.port, "active": events[0] if events else None,
            "history": events}
