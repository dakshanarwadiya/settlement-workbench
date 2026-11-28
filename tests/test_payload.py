import csv
import io
import json
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

import payload


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        if tag in ("link", "a"):
            self.hrefs.append(dict(attrs).get("href"))


class PayloadTests(unittest.TestCase):
    def test_deterministic_artifact_matches_source_and_exposes_release_navigation(self):
        files = payload.build_files("1.2.0")
        self.assertEqual(files, payload.build_files("1.2.0"))
        self.assertEqual(set(files), {"index.html", "style.css", "snapshot.json"})
        snapshot = json.loads(files["snapshot.json"])
        self.assertEqual((snapshot["version"], snapshot["schema"], snapshot["currency"]), ("1.2.0", 1, "INR"))
        fixture = (payload.ROOT / "data" / "settlements.csv").read_text(encoding="utf-8")
        expected_rows = [{
            "reference": row["reference"], "expected_paise": int(row["expected_paise"]),
            "deposited_paise": int(row["deposited_paise"]),
        } for row in csv.DictReader(io.StringIO(fixture))]
        self.assertEqual(snapshot["rows"], expected_rows)
        expected = sum(row["expected_paise"] for row in expected_rows)
        deposited = sum(row["deposited_paise"] for row in expected_rows)
        self.assertEqual(snapshot["totals"], {
            "references": len(expected_rows), "expected_paise": expected, "deposited_paise": deposited,
            "difference_paise": expected - deposited,
        })
        html = files["index.html"].decode("utf-8")
        links = Links()
        links.feed(html)
        self.assertTrue({"/releases", "/style.css", "/snapshot.json"}.issubset(links.hrefs))
        for row in expected_rows:
            self.assertIn(row["reference"], html)
            self.assertIn(payload.inr(row["expected_paise"]), html)
        self.assertIn(payload.inr(abs(expected - deposited)), html)
        later = payload.build_files("1.3.0")
        self.assertEqual(later["style.css"], files["style.css"])
        self.assertIn("1.3.0", later["index.html"].decode("utf-8"))
        self.assertEqual(json.loads(later["snapshot.json"])["version"], "1.3.0")

    def test_indian_grouping_exact_paise_and_negative_difference(self):
        for paise, formatted in (
            (0, "₹0.00"), (1, "₹0.01"), (100000, "₹1,000.00"),
            (123456789, "₹12,34,567.89"), (-3250, "−₹32.50"),
        ):
            with self.subTest(paise=paise):
                self.assertEqual(payload.inr(paise), formatted)
        self.assertIn("&lt;demo&gt;", payload.register_row({
            "reference": "<demo>", "expected_paise": 100, "deposited_paise": 100,
        }))

    def test_fixture_gate_rejects_duplicate_and_invalid_amounts(self):
        header = "reference,expected_paise,deposited_paise\n"
        cases = ["", "A,1,1\nA,1,1\n", "A,-1,1\n", "A,1.20,1\n", "A,1\n", "A,1,1,extra\n"]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "input.csv"
            for content in cases:
                with self.subTest(content=content):
                    path.write_text(header + content, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        payload.read_settlements(path)
