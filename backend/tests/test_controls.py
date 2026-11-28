import unittest

from backend.controls import control_totals


class ControlTotalTests(unittest.TestCase):
    def test_associated_and_unallocated_fees_tie_out_independently_of_review(self):
        rows = [
            dict(expected_paise=10_000, received_paise=9_500, fee_paise=500, difference_paise=0, status="matched"),
            dict(expected_paise=None, received_paise=1_000, fee_paise=700, difference_paise=-1_000,
                 status="missing_ledger"),
            dict(expected_paise=900, received_paise=None, fee_paise=0, difference_paise=900,
                 status="missing_settlement"),
        ]
        totals = control_totals(rows)
        self.assertEqual(totals, {
            "gross_ledger_paise": 10_900, "reported_fees_paise": 1_200, "allocated_fees_paise": 500,
            "unallocated_fees_paise": 700, "expected_net_paise": 10_400, "deposited_paise": 10_500,
            "signed_difference_paise": -100, "unreviewed_variance_paise": 1_900,
            "matched_count": 1, "open_count": 2, "reviewed_count": 0, "followup_count": 0,
            "reference_count": 3,
        })
        for decision in ("ledger_correction", "processor_followup", "accepted_difference", "other", None):
            reviewed = [rows[0], dict(rows[1], status="reviewed", disposition=decision), rows[2]]
            with self.subTest(decision=decision):
                self.assertEqual(control_totals(reviewed), totals | {
                    "open_count": 1, "reviewed_count": 1, "unreviewed_variance_paise": 900,
                    "followup_count": int(decision in ("ledger_correction", "processor_followup")),
                })

    def test_missing_zero_payout_side_counts_as_open_with_no_cash_variance(self):
        totals = control_totals([dict(expected_paise=None, received_paise=0, fee_paise=1,
                                      difference_paise=0, status="missing_ledger")])
        self.assertEqual((totals["open_count"], totals["unreviewed_variance_paise"]), (1, 0))
        self.assertEqual((totals["unallocated_fees_paise"], totals["allocated_fees_paise"]), (1, 0))
        self.assertEqual((totals["expected_net_paise"], totals["signed_difference_paise"]), (0, 0))
