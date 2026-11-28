from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient

from backend.app import create_app


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        directory = stack.enter_context(TemporaryDirectory())
        self.database_url = f"sqlite:///{Path(directory) / 'test.sqlite3'}"
        self.client = stack.enter_context(TestClient(create_app(self.database_url)))
        self.sample = self.client.get("/api/sample").json()

    def submit(self, data=None):
        response = self.client.post("/api/runs", json=self.sample if data is None else data)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def review(self, run_id, reference, note):
        return self.client.post(f"/api/runs/{run_id}/review", json={"reference": reference, "note": note})

    def test_sample_and_persistence(self):
        self.assertEqual(self.client.get("/api/health").json(), {"status": "ok"})
        run = self.submit()
        rows = {item["reference"]: item for item in run["items"]}
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows["TXN-1001"]["status"], "matched")
        self.assertEqual(rows["TXN-1002"]["difference_paise"], 25_000)
        self.assertEqual(rows["TXN-1002"]["status"], "amount_mismatch")
        self.assertIsNone(rows["TXN-1004"]["received_paise"])
        self.assertEqual(rows["TXN-1004"]["status"], "missing_settlement")
        self.assertIsNone(rows["TXN-1006"]["expected_paise"])
        self.assertEqual(rows["TXN-1006"]["difference_paise"], -12_500)
        with TestClient(create_app(self.database_url)) as reopened:
            self.assertEqual(reopened.get(f"/api/runs/{run['id']}").json(), run)

    def test_normalized_reimport_preserves_review(self):
        run = self.submit()
        accepted = self.review(run["id"], "TXN-1002", "  Fee confirmed against sample schedule.  ")
        self.assertEqual(accepted.status_code, 200)
        normalized = {}
        for side, data in self.sample.items():
            header, *lines = data.strip().splitlines()
            normalized[side] = "\r\n".join(["\ufeff" + header.upper(), *reversed(lines)]).replace("1200.00", "1200")
        reimport = self.submit(normalized)
        self.assertEqual(accepted.json(), reimport)
        row = next(item for item in reimport["items"] if item["reference"] == "TXN-1002")
        self.assertEqual((row["status"], row["note"]), ("reviewed", "Fee confirmed against sample schedule."))
        self.assertEqual(row["difference_paise"], 25_000)

    def test_concurrent_import_and_review(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            imports = list(pool.map(lambda _: self.submit(), range(2)))
            self.assertEqual(imports[0], imports[1])
            run_id = imports[0]["id"]
            outcomes = list(pool.map(lambda note: self.review(run_id, "TXN-1004", note), ["First review.", "Second review."]))
        self.assertCountEqual([response.status_code for response in outcomes], [200, 409])
        winning_response = next(response for response in outcomes if response.status_code == 200)
        self.assertEqual(self.client.get(f"/api/runs/{run_id}").json(), winning_response.json())

    def test_invalid_files(self):
        for ledger in [
            "wrong,columns\nX,1",
            "reference,amount\nX,1\nX,2",
            "reference,amount\nX,2.125",
            "reference,amount\nX,-1",
            "reference,amount\nX,1e3",
            "reference,amount\nX,10000000000",
            "reference,amount\nX,1,extra",
            'reference,amount\nX,"2',
            "reference,amount\nX",
            "reference,amount\n,1",
            "x" * 256_001,
            "reference,amount\n" + "\n".join(f"X{number},0" for number in range(1_001)),
        ]:
            with self.subTest(ledger=ledger[:35]):
                result = self.client.post("/api/runs", json={**self.sample, "ledger_csv": ledger})
                self.assertEqual(result.status_code, 422)

    def test_zero_and_empty_side(self):
        empty = "reference,amount\n"
        run = self.submit({"ledger_csv": empty, "settlements_csv": empty + "X,0.00"})
        row = run["items"][0]
        self.assertEqual((row["expected_paise"], row["received_paise"], row["status"]), (None, 0, "missing_ledger"))
        both_empty = self.client.post("/api/runs", json={"ledger_csv": empty, "settlements_csv": empty})
        self.assertEqual(both_empty.status_code, 422)

    def test_largest_supported_amount(self):
        run = self.submit({"ledger_csv": "reference,amount\nX,9999999999.99", "settlements_csv": "reference,amount"})
        self.assertEqual(run["items"][0]["expected_paise"], 999_999_999_999)

    def test_invalid_review_and_unknown_run(self):
        run_id = self.submit()["id"]
        self.assertEqual(self.review(run_id, "TXN-1001", "Matched.").status_code, 409)
        self.assertEqual(self.review(run_id, "TXN-1002", "  ").status_code, 422)
        self.assertEqual(self.review(run_id, "UNKNOWN", "Missing.").status_code, 404)
        self.assertEqual(self.client.get("/api/runs/unknown").status_code, 404)


if __name__ == "__main__":
    unittest.main()
