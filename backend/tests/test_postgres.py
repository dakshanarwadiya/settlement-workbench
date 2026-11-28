"""Optional acceptance check. TEST_POSTGRES_URL must point to a dedicated test database."""

import csv
import io
import os
import unittest
from contextlib import contextmanager
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from backend.app import create_app
from backend.store import metadata, open_engine


@contextmanager
def temporary_schema(database_url):
    url = make_url(database_url)
    if url.drivername not in {"postgres", "postgresql", "postgresql+psycopg"}:
        raise ValueError("TEST_POSTGRES_URL must use PostgreSQL with psycopg.")
    name = "settlement_test_" + uuid4().hex
    scoped_url = url.update_query_dict({"options": "-csearch_path=" + name})
    admin = open_engine(url)
    isolated = open_engine(scoped_url)
    try:
        with admin.begin() as connection:
            connection.execute(CreateSchema(name))
        try:
            with isolated.connect() as connection:
                if connection.scalar(text("SELECT current_schema()")) != name:
                    raise RuntimeError("The database did not select the requested test schema.")
            try:
                yield scoped_url.render_as_string(hide_password=False)
            finally:
                with isolated.begin() as connection:
                    metadata.drop_all(connection)
        finally:
            # RESTRICT is the default. Outside dependencies are never cascaded.
            with admin.begin() as connection:
                connection.execute(DropSchema(name))
    finally:
        isolated.dispose()
        admin.dispose()


@unittest.skipUnless(os.environ.get("TEST_POSTGRES_URL"), "Set TEST_POSTGRES_URL to run the PostgreSQL acceptance check.")
class PostgreSQLAcceptanceTests(unittest.TestCase):
    def test_original_schema_retains_local_decisions_after_upgrade(self):
        with temporary_schema(os.environ["TEST_POSTGRES_URL"]) as database_url:
            original = open_engine(database_url)
            try:
                with original.begin() as connection:
                    connection.exec_driver_sql("CREATE TABLE reconciliation_runs (id VARCHAR(64) PRIMARY KEY)")
                    connection.exec_driver_sql("""
                        CREATE TABLE reconciliation_items (
                            run_id VARCHAR(64) REFERENCES reconciliation_runs(id), reference VARCHAR(80),
                            expected_paise BIGINT, received_paise BIGINT, difference_paise BIGINT,
                            status VARCHAR(24), note VARCHAR(500), PRIMARY KEY (run_id, reference)
                        )
                    """)
                    connection.exec_driver_sql("INSERT INTO reconciliation_runs VALUES ('original')")
                    connection.exec_driver_sql("""
                        INSERT INTO reconciliation_items VALUES
                            ('original', 'PAID', 10000, 9500, 500, 'reviewed', 'Processor confirmed fee.')
                    """)
            finally:
                original.dispose()
            with TestClient(create_app(database_url, "local")) as analyst:
                result = analyst.get("/api/runs/original")
                self.assertEqual(result.status_code, 200, result.text)
                row = result.json()["items"][0]
                self.assertEqual((row["reference"], row["difference_paise"], row["original_status"]),
                                 ("PAID", 500, "amount_mismatch"))
                self.assertEqual((row["status"], row["note"], row["reviewer"]),
                                 ("reviewed", "Processor confirmed fee.", None))
                self.assertEqual(analyst.get("/api/runs").json()["runs"][0]["open_count"], 0)
            with TestClient(create_app(database_url, "demo")) as visitor:
                self.assertEqual(visitor.get("/api/runs/original").status_code, 404)

    def test_repeatable_fee_review_with_separate_visitors(self):
        with temporary_schema(os.environ["TEST_POSTGRES_URL"]) as database_url:
            with TestClient(create_app(database_url, "demo")) as analyst, TestClient(create_app(database_url, "demo")) as guest:
                for visitor in (analyst, guest):
                    self.assertEqual(visitor.get("/api/session").json(), {"mode": "demo"})
                sample = analyst.get("/api/sample").json()
                imported = analyst.post("/api/runs", json=sample)
                self.assertEqual(imported.status_code, 200, imported.text)
                run = imported.json()
                path = f"/api/runs/{run['id']}"
                rows = {row["reference"]: row for row in run["items"]}
                self.assertEqual(rows["TXN-1005"]["fee_paise"], 2_000)
                self.assertEqual(rows["TXN-1005"]["status"], "matched")
                self.assertEqual(sum(row["difference_paise"] for row in rows.values()), 92_400)

                decision = {"reference": "TXN-1002", "reviewer": "Test analyst",
                            "disposition": "processor_followup", "note": "Requested the fee breakdown."}
                self.assertEqual(analyst.post(path + "/review", json=decision).status_code, 200)
                self.assertEqual(analyst.post(path + "/review", json=decision).status_code, 409)
                reopened = analyst.post("/api/runs", json=sample).json()
                self.assertEqual(reopened["id"], run["id"])
                reviewed = next(row for row in reopened["items"] if row["reference"] == "TXN-1002")
                self.assertEqual((reviewed["difference_paise"], reviewed["status"], reviewed["note"]),
                                 (25_000, "reviewed", decision["note"]))
                report = analyst.get(path + "/export.csv")
                exported = csv.DictReader(io.StringIO(report.content.decode("utf-8-sig")))
                evidence = next(row for row in exported if row["reference"] == "TXN-1002")
                self.assertEqual((evidence["difference_inr"], evidence["reviewer"]), ("250.00", decision["reviewer"]))
                self.assertEqual(guest.get(path).status_code, 404)
                self.assertEqual(guest.get(path + "/export.csv").status_code, 404)
                self.assertEqual(guest.post(path + "/review", json=decision).status_code, 404)
                self.assertNotEqual(guest.post("/api/runs", json=sample).json()["id"], run["id"])
