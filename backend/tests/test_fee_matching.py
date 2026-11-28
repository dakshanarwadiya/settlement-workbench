from pathlib import Path
import unittest

from backend.matching import compare_statements, parse_settlements, parse_statement, statement_key


class ProcessorFeeTests(unittest.TestCase):
    def test_declared_fee_explains_shortfall_and_exposes_remaining_variance(self):
        deposits, fees = parse_settlements("reference,amount,fee\nA,94.95,5.05\nB,24.93,5.05")
        a, b = compare_statements({"A": 10_000, "B": 3_000}, deposits, fees)
        self.assertEqual((a["expected_net_paise"], a["difference_paise"], a["status"]), (9_495, 0, "matched"))
        self.assertEqual((b["expected_net_paise"], b["difference_paise"], b["status"]), (2_495, 2, "amount_mismatch"))

    def test_missing_sides_keep_amounts_distinct_from_zero(self):
        deposits, fees = parse_settlements("reference,amount,fee\nB,4,0.20\nC,0,1")
        a, b, c = compare_statements({"A": 800, "C": 100}, deposits, fees)
        self.assertEqual((a["received_paise"], a["fee_paise"], a["difference_paise"]), (None, 0, 800))
        self.assertEqual((b["expected_net_paise"], b["fee_paise"], b["difference_paise"]), (None, 20, -400))
        self.assertEqual((c["expected_net_paise"], c["status"]), (0, "matched"))

    def test_invalid_or_unspecified_fee_rejected(self):
        for value in ("", "-1", "1.234", "0e0", "10000000000", "NaN"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "fee"):
                parse_settlements(f"reference,amount,fee\nA,5,{value}")
        with self.assertRaisesRegex(ValueError, "exceeds"):
            compare_statements({"A": 30}, {"A": 0}, {"A": 31})
        with self.assertRaisesRegex(ValueError, "header"):
            parse_statement("reference,amount,fee\nA,5,1", "Merchant ledger")

    def test_zero_fee_preserves_the_legacy_fingerprint(self):
        legacy = "7a9966faa31d4c6b305883f2bc3d3fa82f14b5a544f4c9d50e52af7751e0290b"
        for source in ("reference,amount\nA,0.95", "reference,amount,fee\nA,0.95,0"):
            deposits, fees = parse_settlements(source)
            self.assertEqual(statement_key({"A": 100}, deposits, fees), legacy)
        self.assertNotEqual(statement_key({"A": 100}, {"A": 95}, {"A": 5}), legacy)
        self.assertNotEqual(statement_key({"A": 100}, {"A": 95}, {"A": 4}),
                            statement_key({"A": 100}, {"A": 95}, {"A": 5}))

    def test_supplied_sample_ties_out_at_transaction_and_total_levels(self):
        samples = Path(__file__).resolve().parents[2] / "samples"
        ledger = parse_statement((samples / "merchant-ledger.csv").read_text(), "Merchant ledger")
        deposits, fees = parse_settlements((samples / "processor-settlements.csv").read_text())
        rows = compare_statements(ledger, deposits, fees)
        self.assertEqual(sum(ledger.values()), 1_494_950)
        self.assertEqual(sum(fees.values()), 2_000)
        self.assertEqual(sum(deposits.values()), 1_400_550)
        self.assertEqual(sum(r["difference_paise"] for r in rows), 92_400)
        self.assertEqual(sum(abs(r["difference_paise"]) for r in rows), 117_400)
        self.assertEqual(sum(r["status"] == "matched" for r in rows), 3)
