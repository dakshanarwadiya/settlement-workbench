import csv
import io
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import MAX_REQUEST_BYTES, SESSION_COOKIE, create_app


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "checks.sqlite3"
        self.db = f"sqlite:///{self.path}"

    def client(self, mode="local"):
        return self.enterContext(TestClient(create_app(self.db, mode), base_url="https://sample.test"))

    def import_sample(self, client):
        imported = client.post("/api/runs", json=client.get("/api/sample").json())
        self.assertEqual(imported.status_code, 200, imported.text)
        return imported.json()

    def test_browser_cookie_isolation_all_routes_including_mode_changes(self):
        local = self.client()
        local_run = self.import_sample(local)
        first, second = self.client("demo"), self.client("demo")
        handshake = first.get("/api/session")
        self.assertEqual(handshake.json(), {"mode": "demo"})
        header = handshake.headers["set-cookie"].lower()
        for attribute in (SESSION_COOKIE, "httponly", "samesite=strict", "secure"):
            self.assertIn(attribute, header)
        self.assertEqual(first.get("/api/runs").json(), {"runs": []})
        alice = self.import_sample(first)
        bob = self.import_sample(second)
        self.assertEqual(len({local_run["id"], alice["id"], bob["id"]}), 3)
        note = {"reference": "TXN-1002", "note": "Contacted the processor."}
        for client, forbidden_id in [(second, alice["id"]), (first, local_run["id"]), (local, bob["id"])]:
            endpoint = "/api/runs/" + forbidden_id
            self.assertEqual(client.get(endpoint).status_code, 404)
            self.assertEqual(client.get(endpoint + "/export.csv").status_code, 404)
            self.assertEqual(client.post(endpoint + "/review", json=note).status_code, 404)
        accepted = first.post("/api/runs/" + alice["id"] + "/review", json=note)
        self.assertEqual(accepted.status_code, 200)
        for client, run in [(first, alice), (second, bob), (local, local_run)]:
            records = client.get("/api/runs").json()["runs"]
            self.assertEqual([record["id"] for record in records], [run["id"]])
            self.assertEqual(records[0]["open_count"], 2 if client is first else 3)

    def test_detailed_review_history_and_csv_with_exact_money(self):
        client = self.client()
        run = self.import_sample(client)
        endpoint = "/api/runs/" + run["id"]
        self.assertEqual(datetime.fromisoformat(run["created_at"]).utcoffset(), timedelta(0))
        reviewed = client.post(endpoint + "/review", json={
            "reference": "TXN-1002", "disposition": "processor_followup",
            "reviewer": "Darshana", "note": "=query, waiting for confirmation\nfrom processor.",
        })
        self.assertEqual(reviewed.status_code, 200)
        item = next(row for row in reviewed.json()["items"] if row["reference"] == "TXN-1002")
        self.assertEqual(item["original_status"], "amount_mismatch")
        self.assertEqual(item["status"], "reviewed")
        self.assertEqual(item["reviewer"], "Darshana")
        self.assertEqual(item["disposition"], "processor_followup")
        self.assertEqual(datetime.fromisoformat(item["reviewed_at"]).utcoffset(), timedelta(0))
        download = client.get(endpoint + "/export.csv")
        self.assertEqual(download.status_code, 200)
        self.assertIn("attachment;", download.headers["Content-Disposition"])
        self.assertIn("no-store", download.headers["cache-control"])
        rows = {r["reference"]: r for r in csv.DictReader(io.StringIO(download.content.decode("utf-8-sig")))}
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows["TXN-1002"]["reviewed_at_utc"], item["reviewed_at"])
        self.assertEqual(rows["TXN-1002"]["review_note"], "'" + item["note"])
        self.assertEqual(rows["TXN-1005"]["processor_fee_inr"], "20.00")
        self.assertEqual(rows["TXN-1005"]["expected_net_inr"], "2480.00")
        self.assertEqual(rows["TXN-1004"]["settled_inr"], "")
        self.assertEqual(rows["TXN-1004"]["processor_fee_inr"], "")
        self.assertEqual(rows["TXN-1001"]["processor_fee_inr"], "0.00")
        self.assertEqual(rows["TXN-1006"]["difference_inr"], "-125.00")
        self.assertEqual(client.get("/api/runs").json()["runs"], [{
            "id": run["id"], "created_at": run["created_at"], "label": None,
            "reference_count": 6, "open_count": 2,
        }])

    def test_comparison_name_is_durable_and_first_import_wins(self):
        client = self.client()
        files = client.get("/api/sample").json()
        for invalid in ["  ", "Pune\nLedger", "x" * 161, "x\0y"]:
            self.assertEqual(client.post("/api/runs", json={**files, "label": invalid}).status_code, 422)
        self.assertEqual(client.get("/api/runs").json()["runs"], [])
        named = client.post("/api/runs", json={**files, "label": "  Pune settlement  "}).json()
        self.assertEqual(named["label"], "Pune settlement")
        new_session = self.client()
        replay = new_session.post("/api/runs", json={**files, "label": "Different filename"}).json()
        self.assertEqual(replay, named)
        self.assertEqual(new_session.get("/api/runs/" + named["id"]).json()["label"], "Pune settlement")
        self.assertEqual(new_session.get("/api/runs").json()["runs"][0]["label"], "Pune settlement")
        visitor = self.client("demo")
        visitor_run = visitor.post("/api/runs", json={**files, "label": "Private comparison"}).json()
        restored = self.client("demo")
        restored.cookies.update(visitor.cookies)
        self.assertEqual(restored.get("/api/runs").json()["runs"][0]["label"], "Private comparison")
        self.assertEqual(restored.get("/api/runs/" + visitor_run["id"]).json()["label"], "Private comparison")
        self.assertEqual(self.client("demo").get("/api/runs").json()["runs"], [])

    def test_first_verified_decision_is_immutable(self):
        client = self.client()
        run = self.import_sample(client)
        endpoint = "/api/runs/" + run["id"] + "/review"
        def review(reviewer):
            return client.post(endpoint, json={
                "reference": "TXN-1002", "reviewer": reviewer,
                "disposition": "accepted_difference", "note": "Verified the fee statement.",
            })
        with ThreadPoolExecutor(max_workers=2) as pool:
            decisions = list(pool.map(review, ["Reviewer one", "Reviewer two"]))
        self.assertCountEqual([response.status_code for response in decisions], [200, 409])
        result = client.get("/api/runs/" + run["id"]).json()
        success = next(response.json() for response in decisions if response.status_code == 200)
        self.assertEqual(result, success)
        self.assertEqual(self.import_sample(client), result)

    def test_new_import_matches_reopened_rows_and_database_sort_order(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE reconciliation_runs (id VARCHAR(64) PRIMARY KEY);
                CREATE TABLE reconciliation_items (
                    run_id VARCHAR(64), reference VARCHAR(80) COLLATE NOCASE,
                    expected_paise BIGINT, received_paise BIGINT, difference_paise BIGINT,
                    status VARCHAR(24), note VARCHAR(500), PRIMARY KEY(run_id, reference),
                    FOREIGN KEY(run_id) REFERENCES reconciliation_runs(id)
                );
            """)
        client = self.client("demo")
        files = {"ledger_csv": "reference,amount\nBravo,1\nalpha,2",
                 "settlements_csv": "reference,amount,fee\nCharlie,3,0\nalpha,1.90,0.10",
                 "label": "Mixed reference order"}
        client.get("/api/session")
        imported = client.post("/api/runs", json=files)
        self.assertEqual(imported.status_code, 200, imported.text)
        run = imported.json()
        self.assertEqual([row["reference"] for row in run["items"]], ["alpha", "Bravo", "Charlie"])
        self.assertEqual(client.get("/api/runs/" + run["id"]).json(), run)
        self.assertEqual(client.post("/api/runs", json=files).json(), run)

    def test_preupgrade_reviewed_records_and_history(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE reconciliation_runs (id VARCHAR(64) PRIMARY KEY);
                CREATE TABLE reconciliation_items (
                    run_id VARCHAR(64), reference VARCHAR(80), expected_paise BIGINT, received_paise BIGINT,
                    difference_paise BIGINT, status VARCHAR(24), note VARCHAR(500),
                    PRIMARY KEY(run_id,reference), FOREIGN KEY(run_id) REFERENCES reconciliation_runs(id)
                );
                INSERT INTO reconciliation_runs VALUES ('v1-existing');
                INSERT INTO reconciliation_items VALUES ('v1-existing','LEGACY-1',10000,NULL,10000,'reviewed','Saved before upgrade.');
            """)
        client = self.client()
        old = client.get("/api/runs/v1-existing").json()
        self.assertIsNone(old["created_at"])
        self.assertIsNone(old["label"])
        item = old["items"][0]
        self.assertEqual(item["fee_paise"], 0)
        self.assertEqual(item["expected_net_paise"], 10_000)
        self.assertEqual(item["original_status"], "missing_settlement")
        self.assertEqual(item["note"], "Saved before upgrade.")
        for field in ("reviewer", "reviewed_at", "disposition"):
            self.assertIsNone(item[field])
        self.assertEqual(client.get("/api/runs").json()["runs"][0]["open_count"], 0)
        self.assertEqual(self.client("demo").get("/api/runs/v1-existing").status_code, 404)
        self.assertEqual(client.get("/api/runs/v1-existing/export.csv").status_code, 200)

    def test_validation_and_body_bounds(self):
        client = self.client()
        run = self.import_sample(client)
        endpoint = "/api/runs/" + run["id"] + "/review"
        base = {"reference": "TXN-1002", "note": "Review requested."}
        for invalid in [{"disposition": "unknown"}, {"reviewer": "  "}, {"reviewer": "x" * 81},
                        {"note": "x\0y"}, {"reference": "x\0y"}]:
            self.assertEqual(client.post(endpoint, json={**base, **invalid}).status_code, 422)
        upload = client.post("/api/runs", content=b" " * (MAX_REQUEST_BYTES + 1))
        self.assertEqual(upload.status_code, 413)
        self.assertEqual(client.get("/api/runs").json()["runs"][0]["open_count"], 3)

    def test_demo_quota_replays_and_concurrent_last_slot(self):
        client = self.client("demo")
        client.get("/api/session")
        def add(index):
            return client.post("/api/runs", json={
                "ledger_csv": f"reference,amount\nQ-{index},1.00", "settlements_csv": "reference,amount",
            })
        for i in range(9):
            self.assertEqual(add(i).status_code, 200)
        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = list(pool.map(add, (9, 10)))
        self.assertCountEqual([response.status_code for response in attempts], [200, 429])
        self.assertEqual(len(client.get("/api/runs").json()["runs"]), 10)
        self.assertEqual(add(0).status_code, 200)

    def test_hosted_startup_requires_durable_database(self):
        with patch.dict("os.environ", {"VERCEL": "1", "APP_MODE": "local"}):
            app = create_app(self.db)
            with self.assertRaisesRegex(RuntimeError, "PostgreSQL DATABASE_URL"):
                with TestClient(app):
                    pass


if __name__ == "__main__":
    unittest.main()
