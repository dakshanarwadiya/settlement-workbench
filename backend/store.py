"""Transactional storage shared by SQLite and PostgreSQL."""

import os
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import (
    JSON, BigInteger, Column, ForeignKey, ForeignKeyConstraint, MetaData, String, Table,
    and_, bindparam, case, create_engine, event, func, insert, select, text, update,
)
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import QueuePool

ROOT = Path(__file__).resolve().parents[1]
OPEN_STATUSES = ("amount_mismatch", "missing_ledger", "missing_settlement")
DEMO_RUN_LIMIT = 10
metadata = MetaData()

# Keep the two original tables intact so an existing local database upgrades in place.
runs = Table("reconciliation_runs", metadata, Column("id", String(64), primary_key=True))
items = Table(
    "reconciliation_items", metadata,
    Column("run_id", String(64), ForeignKey(runs.c.id), primary_key=True),
    Column("reference", String(80), primary_key=True),
    Column("expected_paise", BigInteger),
    Column("received_paise", BigInteger),
    Column("difference_paise", BigInteger, nullable=False),
    Column("status", String(24), nullable=False),
    Column("note", String(500)),
)
run_info = Table(
    "reconciliation_run_info", metadata,
    Column("run_id", String(64), ForeignKey(runs.c.id), primary_key=True),
    Column("workspace", String(64), index=True),
    Column("created_at", String(32), nullable=False),
)
labels = Table(
    "reconciliation_run_labels", metadata,
    Column("run_id", String(64), ForeignKey(runs.c.id), primary_key=True),
    Column("label", String(160), nullable=False),
)
fees = Table(
    "reconciliation_fees", metadata,
    Column("run_id", String(64), primary_key=True),
    Column("reference", String(80), primary_key=True),
    Column("fee_paise", BigInteger, nullable=False),
    ForeignKeyConstraint(["run_id", "reference"], [items.c.run_id, items.c.reference]),
)
reviews = Table(
    "reconciliation_reviews", metadata,
    Column("run_id", String(64), primary_key=True),
    Column("reference", String(80), primary_key=True),
    Column("reviewer", String(80)),
    Column("disposition", String(32), nullable=False),
    Column("reviewed_at", String(32), nullable=False),
    ForeignKeyConstraint(["run_id", "reference"], [items.c.run_id, items.c.reference]),
)


def open_engine(database_url):
    url = make_url(database_url or os.environ.get("DATABASE_URL") or f"sqlite:///{ROOT / 'settlements.sqlite3'}")
    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+psycopg")
    if url.get_backend_name() != "sqlite":
        return create_engine(url, pool_pre_ping=True)
    # An in-memory database belongs to one connection. A one-slot queue makes
    # lifespan and worker threads share it without overlapping transactions.
    pool = {}
    if not url.database or url.database == ":memory:" or url.query.get("mode") == "memory":
        pool = {"poolclass": QueuePool, "pool_size": 1, "max_overflow": 0}
    engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 15}, **pool)

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    return engine


def initialize(engine):
    with engine.begin() as connection:
        # Concurrent cold starts must serialize the initial schema check and creation.
        if engine.dialect.name == "postgresql":
            connection.execute(text("SELECT pg_advisory_xact_lock(5819307421)"))
        elif engine.dialect.name == "sqlite":
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        metadata.create_all(connection)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def visible_runs(workspace):
    # A missing detail row denotes a pre-upgrade local run; demo owners never match NULL.
    details = runs.outerjoin(run_info).outerjoin(labels, labels.c.run_id == runs.c.id)
    return select(runs.c.id, run_info.c.created_at, labels.c.label).select_from(details).where(
        run_info.c.workspace.is_(None) if workspace is None else run_info.c.workspace == workspace
    )


def get_visible_run(connection, run_id, workspace):
    if len(run_id) > 64 or not run_id.isascii() or not all(ch.isalnum() or ch == "-" for ch in run_id):
        raise HTTPException(404, "Run not found in this workspace.")
    run = connection.execute(visible_runs(workspace).where(runs.c.id == run_id)).mappings().first()
    if run is None:
        raise HTTPException(404, "Run not found in this workspace.")
    return run


def history(connection, workspace):
    scope = visible_runs(workspace).subquery()
    statement = (
        select(scope.c.id, scope.c.created_at, scope.c.label, func.count().label("reference_count"),
               func.sum(case((items.c.status.in_(OPEN_STATUSES), 1), else_=0)).label("open_count"))
        .select_from(scope.join(items, items.c.run_id == scope.c.id))
        .group_by(scope.c.id, scope.c.created_at, scope.c.label)
        .order_by(scope.c.created_at.desc().nulls_last(), scope.c.id)
    )
    return {"runs": [dict(row) for row in connection.execute(statement).mappings()]}


def original_status(item):
    if item["expected_paise"] is None:
        return "missing_ledger"
    if item["received_paise"] is None:
        return "missing_settlement"
    return "amount_mismatch" if item["difference_paise"] else "matched"


def read_run(connection: Connection, run_id: str, workspace: str | None) -> dict:
    run = get_visible_run(connection, run_id, workspace)
    return _read_saved_items(connection, run)


def _read_saved_items(connection, run):
    statement = (
        select(items.c.reference, items.c.expected_paise, items.c.received_paise,
               items.c.difference_paise, items.c.status, items.c.note,
               func.coalesce(fees.c.fee_paise, 0).label("fee_paise"),
               reviews.c.reviewer, reviews.c.disposition, reviews.c.reviewed_at)
        .select_from(items.outerjoin(fees).outerjoin(reviews, and_(
            reviews.c.run_id == items.c.run_id, reviews.c.reference == items.c.reference)))
        .where(items.c.run_id == run["id"])
        .order_by(items.c.reference)
    )
    records = []
    for result in connection.execute(statement).mappings():
        row = dict(result)
        row["original_status"] = original_status(row)
        gross = row["expected_paise"]
        row["expected_net_paise"] = None if gross is None else gross - row["fee_paise"]
        records.append(row)
    return {**run, "items": records}


def _existing_demo_run(connection, run_id, workspace):
    if workspace is None:
        return None
    # Serialize the quota check and insert for this visitor, including a replay
    # arriving while the original import is still being committed.
    if connection.dialect.name == "postgresql":
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": int(workspace[:15], 16)})
    else:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
    query = visible_runs(workspace)
    existing = connection.execute(query.where(runs.c.id == run_id)).mappings().first()
    if existing is None:
        used = connection.scalar(select(func.count()).select_from(run_info).where(run_info.c.workspace == workspace))
        if used >= DEMO_RUN_LIMIT:
            raise HTTPException(429, f"This demo workspace has {DEMO_RUN_LIMIT} comparisons. "
                                "Reopen one from history or use the local app for further imports.")
    return existing


def _insert_rows(connection, table, rows):
    if connection.dialect.name == "postgresql":
        # Send one bound document per batch. PostgreSQL expands it with the
        # table's actual types, keeping integer paise exact in one INSERT.
        columns = [table.c[name] for name in rows[0]]
        batch = (func.json_to_recordset(bindparam("records", type_=JSON))
                 .table_valued(*columns).render_derived(with_types=True))
        connection.execute(insert(table).from_select(columns, select(*batch.c)), {"records": rows})
    else:
        connection.execute(insert(table), rows)


def save_import(engine, run_id, workspace, records, label):
    with engine.connect() as connection:
        try:
            with connection.begin():
                existing = _existing_demo_run(connection, run_id, workspace)
                if existing is None:
                    created_at = utc_now()
                    connection.execute(insert(runs).values(id=run_id))
                    connection.execute(insert(run_info).values(run_id=run_id, workspace=workspace, created_at=created_at))
                    if label is not None:
                        connection.execute(insert(labels).values(run_id=run_id, label=label))
                    storage_rows = [{column: record[column] for column in (
                        "reference", "expected_paise", "received_paise", "difference_paise", "status", "note"
                    )} | {"run_id": run_id} for record in records]
                    _insert_rows(connection, items, storage_rows)
                    fee_rows = [
                        {"run_id": run_id, "reference": record["reference"], "fee_paise": record["fee_paise"]}
                        for record in records if record["fee_paise"]
                    ]
                    if fee_rows:
                        _insert_rows(connection, fees, fee_rows)
        except IntegrityError:
            # A competing import may own the normalized key. Preserve every other
            # integrity error and look up a duplicate only after the full rollback.
            existing = connection.execute(visible_runs(workspace).where(runs.c.id == run_id)).mappings().first()
            if existing is None:
                raise
        if existing is not None:
            return _read_saved_items(connection, existing)
        # References never change after import. Read just the keys in database
        # collation order; all other initial values are already in memory.
        ordered_refs = connection.scalars(select(items.c.reference).where(items.c.run_id == run_id)
                                          .order_by(items.c.reference)).all()
    by_reference = {row["reference"]: row for row in records}
    initial = []
    for reference in ordered_refs:
        row = by_reference[reference]
        initial.append({**row, "original_status": row["status"], "reviewer": None,
                        "disposition": None, "reviewed_at": None})
    return {"id": run_id, "created_at": created_at, "label": label, "items": initial}


def save_review(connection, run_id, workspace, decision):
    run = get_visible_run(connection, run_id, workspace)
    target = (items.c.run_id == run_id) & (items.c.reference == decision.reference)
    changed = connection.execute(
        update(items).where(target, items.c.status.in_(OPEN_STATUSES))
        .values(status="reviewed", note=decision.note)
    )
    if changed.rowcount == 0:
        previous = connection.scalar(select(items.c.status).where(target))
        if previous is None:
            raise HTTPException(404, "Reference not found in this run.")
        message = ("Already reviewed. Refresh to see the saved note."
                   if previous == "reviewed" else "A matched row does not need review.")
        raise HTTPException(409, message)
    connection.execute(insert(reviews).values(
        run_id=run_id, reference=decision.reference, reviewer=decision.reviewer,
        disposition=decision.disposition, reviewed_at=utc_now(),
    ))
    return _read_saved_items(connection, run)
