"""Statement control totals for a reconciliation snapshot. All amounts are integer paise."""


def control_totals(rows):
    ledger = 0
    deposits = 0
    reported_fees = 0
    unallocated_fees = 0
    unreviewed_variance = 0
    matched = 0
    reviewed = 0
    open_items = 0
    followups = 0

    for row in rows:
        gross = row["expected_paise"]
        received = row["received_paise"]
        ledger += gross or 0
        if received is not None:
            deposits += received
            reported_fees += row["fee_paise"]
            if gross is None:
                # Until this payout has a ledger counterpart, there is no known
                # gross amount against which to deduct its fee.
                unallocated_fees += row["fee_paise"]
        if row["status"] == "matched":
            matched += 1
        elif row["status"] == "reviewed":
            reviewed += 1
            if row.get("disposition") in {"processor_followup", "ledger_correction"}:
                followups += 1
        else:
            open_items += 1
            unreviewed_variance += abs(row["difference_paise"])

    allocated_fees = reported_fees - unallocated_fees
    expected_net = ledger - allocated_fees
    return {
        "gross_ledger_paise": ledger,
        "reported_fees_paise": reported_fees,
        "allocated_fees_paise": allocated_fees,
        "unallocated_fees_paise": unallocated_fees,
        "expected_net_paise": expected_net,
        "deposited_paise": deposits,
        "signed_difference_paise": expected_net - deposits,
        "unreviewed_variance_paise": unreviewed_variance,
        "matched_count": matched,
        "open_count": open_items,
        "reviewed_count": reviewed,
        "followup_count": followups,
        "reference_count": matched + reviewed + open_items,
    }
