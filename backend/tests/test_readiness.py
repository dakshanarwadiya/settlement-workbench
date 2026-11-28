import asyncio
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from backend.app import create_app


class ConcurrentColdStartTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_cold_start_leaves_unrelated_requests_responsive(self):
        started, resume = Event(), Event()

        def slow_storage(_):
            started.set()
            if not resume.wait(5):
                raise TimeoutError("Database setup blocked the event loop.")

        with patch.dict("os.environ", {"VERCEL": "1"}), patch("backend.app.initialize", side_effect=slow_storage) as setup:
            app = create_app("postgresql://test@127.0.0.1:1/test")
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
                sessions = [asyncio.create_task(client.get("/api/session")) for _ in range(4)]
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 3))
                    self.assertEqual((await asyncio.wait_for(client.get("/docs"), 2)).status_code, 200)
                    self.assertTrue(all(not session.done() for session in sessions))
                finally:
                    resume.set()
                    replies = await asyncio.gather(*sessions)
                self.assertTrue(all(reply.status_code == 200 for reply in replies))
                setup.assert_called_once()


class ReadinessTests(unittest.TestCase):
    def test_serverless_cold_start_reports_and_retries_a_storage_outage(self):
        # Making requests without the lifespan context exercises the serverless fallback.
        with patch.dict("os.environ", {"VERCEL": "1"}), patch(
            "backend.app.initialize", side_effect=[SQLAlchemyError("temporary outage"), None]
        ) as initialize:
            app = create_app("postgresql://test@127.0.0.1:1/test")
            client = TestClient(app)
            try:
                failed = client.get("/api/session")
                self.assertEqual(failed.status_code, 503)
                self.assertEqual(failed.headers["cache-control"], "private, no-store")
                self.assertEqual(client.get("/api/session").json(), {"mode": "demo"})
                self.assertEqual(initialize.call_count, 2)
            finally:
                client.close()

    def test_memory_database_tracks_one_lifespan_across_api_threads(self):
        for url in ("sqlite://", "sqlite:///:memory:"):
            with self.subTest(url=url):
                app = create_app(url, "local")
                for _ in range(2):
                    with TestClient(app) as client:
                        self.assertEqual(client.get("/api/health").json(), {"status": "ok"})
                        self.assertEqual(client.get("/api/runs").json(), {"runs": []})
                        sample = client.get("/api/sample").json()
                        with ThreadPoolExecutor(4) as workers:
                            responses = list(workers.map(lambda n: client.post("/api/runs", json=sample), range(4)))
                        self.assertEqual([r.status_code for r in responses], [200] * 4)
                        self.assertEqual(len({r.json()["id"] for r in responses}), 1)
                        self.assertEqual(len(client.get("/api/runs").json()["runs"]), 1)

    def test_incomplete_storage_returns_unavailable_and_recovers(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "readiness.sqlite3"
            with TestClient(create_app(f"sqlite:///{path}", "local")) as client:
                self.assertEqual(client.get("/api/health").status_code, 200)
                with closing(sqlite3.connect(path)) as database:
                    database.execute("ALTER TABLE reconciliation_reviews RENAME TO reviews_offline")
                    self.assertEqual(client.get("/api/health").status_code, 503)
                    database.execute("ALTER TABLE reviews_offline RENAME TO reconciliation_reviews")
                self.assertEqual(client.get("/api/health").status_code, 200)
