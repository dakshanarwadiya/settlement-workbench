import io
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from fastapi.testclient import TestClient

from backend.app import create_app


def worksheet_rows(content):
    """Read native cell types from the downloaded OOXML without using its writer."""
    with ZipFile(io.BytesIO(content)) as archive:
        if archive.testzip():
            raise ValueError("Invalid workbook ZIP member")
        strings = [
            "".join(node.itertext()) for node in ET.fromstring(archive.read("xl/sharedStrings.xml"))
        ] if "xl/sharedStrings.xml" in archive.namelist() else []
        relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {entry.get("Id"): entry.get("Target") for entry in relationships}
        book = ET.fromstring(archive.read("xl/workbook.xml"))
        sheets = {}
        for sheet in book.findall(".//{*}sheet"):
            target = targets[sheet.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")]
            path = target.lstrip("/") if target.startswith("/") else "xl/" + target
            sheet_xml = ET.fromstring(archive.read(path))
            rows = {}
            for row in sheet_xml.findall(".//{*}sheetData/{*}row"):
                cells = {}
                for cell in row.findall("{*}c"):
                    column = cell.get("r").rstrip("0123456789")
                    kind = cell.get("t", "n")
                    raw = cell.findtext("{*}v")
                    if cell.find("{*}f") is not None:
                        raise ValueError(f"Unexpected formula in exported snapshot at {sheet.get('name')}!{cell.get('r')}")
                    if kind == "s":
                        cells[column] = strings[int(raw)]
                    elif kind == "inlineStr":
                        cells[column] = "".join(cell.find("{*}is").itertext())
                    elif raw is not None:
                        cells[column] = Decimal(raw)
                rows[int(row.get("r"))] = cells
            sheets[sheet.get("name")] = rows
    return sheets


REVIEW_FIXTURE = {
    "label": "= November Pune reconciliation",
    "ledger_csv": "reference,amount\n00001,100\n1E3,50\n01/02,20\nNOD,7\nZER,0\n",
    "settlements_csv": "reference,amount,fee\n00001,95,5\n1E3,45,0\n01/02,30,0\nORPH,3,2\nZER,0,0\n",
}
REVIEWER = "पूर्वा, Pune"
NOTE = "= check with processor,\nthen attach the statement."
DECISIONS = {"1E3": "processor_followup", "01/02": "ledger_correction", "ORPH": "accepted_difference"}


def maximum_fixture():
    ledger = [f"L{i},9999999999.99" for i in range(1000)]
    deposits = [f"P{i},9999999999.99" for i in range(999)] + ["P999,9999999999.98"]
    return {
        "ledger_csv": "reference,amount\n" + "\n".join(ledger),
        "settlements_csv": "reference,amount\n" + "\n".join(deposits),
    }


def upper_numeric_fixture():
    ledger = [f"L{i},9999999999.99" for i in range(993)]
    ledger.append("PART,8874789011.40")
    return {"ledger_csv": "reference,amount\n" + "\n".join(ledger), "settlements_csv": "reference,amount\n"}


class WorkbookTests(unittest.TestCase):
    def setUp(self):
        dbdir = tempfile.TemporaryDirectory()
        self.addCleanup(dbdir.cleanup)
        self.db = f"sqlite:///{Path(dbdir.name) / 'workbook.sqlite'}"
        self.client = self.enterContext(TestClient(create_app(self.db, "local")))

    def import_run(self, files):
        response = self.client.post("/api/runs", json=files)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def download(self, run_id):
        response = self.client.get(f"/api/runs/{run_id}/export.xlsx")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.assertIn("attachment", response.headers["content-disposition"])
        self.assertIn(".xlsx", response.headers["content-disposition"])
        self.assertIn("no-store", response.headers["cache-control"])
        sheets = worksheet_rows(response.content)
        self.assertEqual(list(sheets), ["Summary", "Follow-up", "Transactions"])
        return sheets

    def test_reviewed_workbook_preserves_the_sources_and_records_only_actionable_decisions(self):
        run = self.import_run(REVIEW_FIXTURE)
        run_id = run["id"]
        for reference, disposition in DECISIONS.items():
            saved = self.client.post(f"/api/runs/{run_id}/review", json={
                "reference": reference, "disposition": disposition, "reviewer": REVIEWER, "note": NOTE,
            })
            self.assertEqual(saved.status_code, 200, saved.text)
        items = {item["reference"]: item for item in saved.json()["items"]}
        sheets = self.download(run_id)
        summary = {row.get("A"): row for row in sheets["Summary"].values()}
        self.assertEqual(summary["Comparison"]["B"], REVIEW_FIXTURE["label"])
        self.assertEqual(summary["Run ID"]["B"], run_id)
        self.assertEqual(summary["Imported at (UTC)"]["B"], run["created_at"])
        expected = {
            "Gross ledger": 177, "Fees on ledger references": 5, "Expected net": 172,
            "Deposited": 173, "Signed difference": -1, "Unreviewed variance": 7,
            "All reported fees": 7, "Fees without a ledger": 2, "References": 6,
            "Matched": 2, "Open": 1, "Reviewed": 3, "Recorded follow-ups": 2,
        }
        for label, amount in expected.items():
            with self.subTest(measure=label):
                self.assertEqual(summary[label]["B"], amount)
                self.assertTrue(summary[label]["C"])
        transactions = {row["A"]: row for pos, row in sheets["Transactions"].items() if pos >= 5}
        expected_rows = {
            "00001": (100, 5, 95, 95, 0, "Matched", "Matched", None),
            "1E3": (50, 0, 50, 45, 5, "Amount mismatch", "Reviewed", "Processor follow-up"),
            "01/02": (20, 0, 20, 30, -10, "Amount mismatch", "Reviewed", "Ledger correction"),
            "NOD": (7, None, 7, None, 7, "Missing payout", "Missing payout", None),
            "ORPH": (None, 2, None, 3, -3, "Missing ledger", "Reviewed", "Accepted difference"),
            "ZER": (0, 0, 0, 0, 0, "Matched", "Matched", None),
        }
        self.assertEqual(set(transactions), set(expected_rows))
        for reference, fields in expected_rows.items():
            with self.subTest(reference=reference):
                row = transactions[reference]
                self.assertEqual(tuple(row.get(col) for col in "BCDEFGHI"), fields)
                metadata = (REVIEWER, NOTE, items[reference]["reviewed_at"]) if reference in DECISIONS else (None,) * 3
                self.assertEqual(tuple(row.get(col) for col in "JKL"), metadata)
        followups = {row["A"]: row for pos, row in sheets["Follow-up"].items() if pos >= 5}
        self.assertEqual(set(followups), {"1E3", "01/02"})
        for reference, row in followups.items():
            transaction = transactions[reference]
            self.assertEqual(tuple(row[col] for col in "BCDEF"), tuple(transaction[col] for col in "IFJKL"))

    def test_two_full_statements_keep_all_paise_after_opposite_differences_cancel(self):
        run = self.import_run(maximum_fixture())
        sheets = self.download(run["id"])
        controls = {row.get("A"): row.get("B") for row in sheets["Summary"].values()}
        self.assertEqual(controls["Gross ledger"], Decimal("9999999999990.00"))
        self.assertEqual(controls["Deposited"], Decimal("9999999999989.99"))
        self.assertEqual(controls["Signed difference"], Decimal("0.01"))
        self.assertEqual(controls["Unreviewed variance"], "19999999999979.99")
        self.assertEqual(controls["Open"], 2000)
        self.assertEqual(controls["Recorded follow-ups"], 0)
        self.assertIn("No processor follow-up", sheets["Follow-up"][5]["A"])
        differences = [row["F"] for pos, row in sheets["Transactions"].items() if pos >= 5]
        self.assertEqual(len(differences), 2000)
        self.assertEqual(sum(differences), controls["Signed difference"])
        self.assertEqual(sum(abs(value) for value in differences), Decimal(controls["Unreviewed variance"]))

    def test_large_numeric_controls_have_no_fractional_paise_in_the_native_file(self):
        run = self.import_run(upper_numeric_fixture())
        sheets = self.download(run["id"])
        controls = {row.get("A"): row.get("B") for row in sheets["Summary"].values()}
        imported = sum(row["B"] for pos, row in sheets["Transactions"].items() if pos >= 5)
        self.assertEqual(imported, Decimal("9938874789001.47"))
        for measure in ("Gross ledger", "Expected net", "Signed difference", "Unreviewed variance"):
            with self.subTest(measure=measure):
                self.assertEqual(controls[measure], imported)

    def test_missing_payout_keeps_money_format_and_multiline_review_stays_visible(self):
        run_id = self.import_run(REVIEW_FIXTURE)["id"]
        self.client.post(f"/api/runs/{run_id}/review", json={
            "reference": "NOD", "disposition": "processor_followup", "reviewer": REVIEWER, "note": NOTE,
        }).raise_for_status()
        response = self.client.get(f"/api/runs/{run_id}/export.xlsx")
        response.raise_for_status()
        rows = worksheet_rows(response.content)["Transactions"]
        by_ref = {row["A"]: number for number, row in rows.items() if number >= 5}
        missing, zero = by_ref["NOD"], by_ref["ZER"]
        self.assertIsNone(rows[missing].get("E"))
        self.assertEqual(rows[zero]["E"], Decimal("0"))
        with ZipFile(io.BytesIO(response.content)) as archive:
            ledger = ET.fromstring(archive.read("xl/worksheets/sheet3.xml"))
            follow = ET.fromstring(archive.read("xl/worksheets/sheet2.xml"))
        # Excel can store a cell's format on the cell itself or on its column.
        col = next(col for col in ledger.findall(".//{*}col") if int(col.get("min")) <= 5 <= int(col.get("max")))
        blank_cell = ledger.find(f".//{{*}}c[@r='E{missing}']")
        blank_style = blank_cell.get("s", col.get("style")) if blank_cell is not None else col.get("style")
        zero_style = ledger.find(f".//{{*}}c[@r='E{zero}']").get("s")
        self.assertIsNotNone(zero_style)
        self.assertEqual(blank_style, zero_style)
        for sheet, number, height in ((ledger, missing, 36), (ledger, zero, 22), (follow, 5, 36)):
            row = sheet.find(f".//{{*}}row[@r='{number}']")
            default = sheet.find("{*}sheetFormatPr").get("defaultRowHeight")
            self.assertEqual(float(row.get("ht", default)), height)

    def test_only_the_owning_demo_workspace_can_download_its_snapshot(self):
        with TestClient(create_app(self.db, "demo"), base_url="https://sample.test") as visitor:
            run = visitor.post("/api/runs", json=REVIEW_FIXTURE).json()
            endpoint = f"/api/runs/{run['id']}/export.xlsx"
            self.assertEqual(visitor.get(endpoint).status_code, 200)
            with TestClient(create_app(self.db, "demo"), base_url="https://sample.test") as other:
                other.post("/api/runs", json=REVIEW_FIXTURE).raise_for_status()
                self.assertEqual(other.get(endpoint).status_code, 404)
            self.assertEqual(self.client.get(endpoint).status_code, 404)
