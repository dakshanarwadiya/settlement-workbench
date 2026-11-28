from decimal import Decimal
from io import BytesIO
from math import ceil

import xlsxwriter
from fastapi.responses import Response

from .controls import control_totals
from .exports import inr


FINDINGS = {
    "matched": "Matched", "missing_ledger": "Missing ledger",
    "missing_settlement": "Missing payout", "amount_mismatch": "Amount mismatch", "reviewed": "Reviewed",
}
DECISIONS = {
    "processor_followup": "Processor follow-up", "ledger_correction": "Ledger correction",
    "accepted_difference": "Accepted difference", "other": "Other",
}
DETAIL_ROW_HEIGHT = 22


def money(sheet, row, col, paise, formats):
    if paise is None:
        return
    if abs(paise) > 999_999_999_999_999:
        # Excel preserves only 15 significant digits in a numeric cell.
        sheet.write_string(row, col, inr(paise), formats["exact"])
    else:
        sheet.write_number(row, col, Decimal(paise).scaleb(-2), formats["money"])


def words(sheet, row, col, value, style):
    if value is not None and value != "":
        sheet.write_string(row, col, value, style)


def table_header(sheet, title, description, columns, widths, formats, money_columns):
    end = len(columns) - 1
    sheet.hide_gridlines(2)
    sheet.set_tab_color("#317764")
    sheet.merge_range(0, 0, 0, end, title, formats["title"])
    sheet.merge_range(1, 0, 1, end, description, formats["description"])
    sheet.set_row(0, 36)
    sheet.set_row(1, 28)
    sheet.set_row(2, 8)
    sheet.set_row(3, 25)
    sheet.set_default_row(DETAIL_ROW_HEIGHT)
    for col, (label, width) in enumerate(zip(columns, widths, strict=True)):
        # Empty detail cells inherit the column style without individual XLSX records.
        sheet.set_column(col, col, width, formats["money" if col in money_columns else "text"])
        sheet.write_string(3, col, label, formats["header"])
    sheet.freeze_panes(4, 1)


def summary(sheet, run, totals, formats):
    sheet.hide_gridlines(2)
    sheet.set_tab_color("#153e33")
    sheet.set_column("A:A", 31)
    sheet.set_column("B:B", 25)
    sheet.set_column("C:C", 76)
    sheet.merge_range("A1:C1", "Settlement reconciliation", formats["title"])
    sheet.set_row(0, 36)
    for row, (key, value) in enumerate((
        ("Comparison", run.get("label") or "Earlier import"),
        ("Run ID", run["id"]), ("Imported at (UTC)", run.get("created_at") or "Unavailable"),
    ), 1):
        sheet.write_string(row, 0, key, formats["label"])
        sheet.merge_range(row, 1, row, 2, "", formats["text"])
        sheet.write_string(row, 1, value, formats["text"])
        sheet.set_row(row, 29 if key == "Comparison" and len(value) > 85 else 20)
    sheet.write_row("A6", ["Statement controls", "Amount (INR)", "How to read this figure"], formats["header"])
    measures = [
        ("Gross ledger", "gross_ledger_paise", "Sum of gross merchant amounts."),
        ("Fees on ledger references", "allocated_fees_paise", "Reported fees linked to a merchant record."),
        ("Expected net", "expected_net_paise", "Gross ledger less fees on ledger references."),
        ("Deposited", "deposited_paise", "Sum of actual processor deposits, including unmatched deposits."),
        ("Signed difference", "signed_difference_paise", "Expected net less deposits. A positive figure is a net shortfall."),
        ("Unreviewed variance", "unreviewed_variance_paise", "Absolute differences on open exceptions. Opposite signs cannot cancel."),
        ("All reported fees", "reported_fees_paise", "Fees declared on the entire processor statement."),
        ("Fees without a ledger", "unallocated_fees_paise", "Fees on processor-only references. Their merchant gross is unknown."),
    ]
    for row, (label, key, description) in enumerate(measures, 6):
        sheet.write_string(row, 0, label, formats["label"])
        money(sheet, row, 1, totals[key], formats)
        sheet.write_string(row, 2, description, formats["explanation"])
        sheet.set_row(row, 23)
    sheet.write_row("A16", ["Review progress", "Count", "What is included"], formats["header"])
    counts = [
        ("References", "reference_count", "Distinct references across the two statements."),
        ("Matched", "matched_count", "References that matched on import."),
        ("Open", "open_count", "Original exceptions awaiting a decision."),
        ("Reviewed", "reviewed_count", "Exceptions with a recorded decision."),
        ("Recorded follow-ups", "followup_count", "Recorded processor follow-ups or ledger corrections. See the Follow-up sheet."),
    ]
    for row, (label, key, description) in enumerate(counts, 16):
        sheet.write_string(row, 0, label, formats["label"])
        sheet.write_number(row, 1, totals[key], formats["count"])
        sheet.write_string(row, 2, description, formats["explanation"])
        sheet.set_row(row, 24)
    sheet.merge_range("A23:C23", "Snapshot at export. Review decisions document the investigation. The original statement amounts are preserved.", formats["description"])
    sheet.set_row(22, 27)
    if any(abs(totals[key]) > 999_999_999_999_999 for _, key, _ in measures):
        sheet.merge_range("A24:C24", "Totals beyond Excel’s 15-digit numeric precision are stored as exact decimal text.", formats["description"])
        sheet.set_row(23, 25)


def detail_height(note, width):
    if not note or (len(note) <= width and "\n" not in note):
        return DETAIL_ROW_HEIGHT
    lines = sum(max(1, ceil(len(part) / width)) for part in note.split("\n"))
    return min(240, max(DETAIL_ROW_HEIGHT, 16 * lines + 4))


def export_workbook(run):
    output = BytesIO()
    with xlsxwriter.Workbook(output, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}) as book:
        def style(**options):
            return book.add_format({"font_name": "Calibri", "valign": "vcenter", **options})

        formats = {
            "title": style(font_size=19, bold=True, font_color="#FFFFFF", bg_color="#153E33", indent=1),
            "header": style(bold=True, font_color="#FFFFFF", bg_color="#27624F", indent=1),
            "description": style(font_color="#244C40", bg_color="#E8F2EC", text_wrap=True, indent=1),
            "label": style(bold=True, font_color="#214B3D"),
            "text": style(font_color="#273B35", text_wrap=True),
            "explanation": style(font_color="#273B35", text_wrap=True, indent=1),
            "money": style(num_format='#,##0.00;[Red](#,##0.00);0.00', font_color="#173C31"),
            "exact": style(align="right", num_format="@"), "count": style(num_format="#,##0"),
        }
        summary(book.add_worksheet("Summary"), run, control_totals(run["items"]), formats)
        follow = book.add_worksheet("Follow-up")
        ledger = book.add_worksheet("Transactions")
        table_header(follow, "Recorded follow-up requests",
                     "Processor queries and ledger corrections recorded by a reviewer. Cash settlement is tracked separately.",
                     ["Reference", "Disposition", "Difference (INR)", "Reviewer", "Review note", "Reviewed at (UTC)"],
                     [27, 25, 22, 26, 68, 30], formats, money_columns={2})
        table_header(ledger, "Transaction register",
                     "Amounts are in INR. A blank amount indicates a missing source record. Differences are expected net less deposited.",
                     ["Reference", "Gross ledger", "Processor fee", "Expected net", "Deposited", "Difference", "Original finding",
                      "Current status", "Disposition", "Reviewer", "Review note", "Reviewed at (UTC)"],
                     [27, 21, 19, 21, 21, 21, 24, 23, 25, 26, 68, 30], formats, money_columns=range(1, 6))
        next_follow = 4
        for row, item in enumerate(run["items"], 4):
            words(ledger, row, 0, item["reference"], formats["text"])
            amounts = [item["expected_paise"], item["fee_paise"] if item["received_paise"] is not None else None,
                       item["expected_net_paise"], item["received_paise"], item["difference_paise"]]
            for col, paise in enumerate(amounts, 1):
                money(ledger, row, col, paise, formats)
            disposition = DECISIONS.get(item["disposition"], item["disposition"])
            fields = [FINDINGS.get(item["original_status"], item["original_status"]), FINDINGS.get(item["status"], item["status"]),
                      disposition, item["reviewer"], item["note"], item["reviewed_at"]]
            for col, value in enumerate(fields, 6):
                words(ledger, row, col, value, formats["text"])
            height = max(detail_height(item["note"], 65), detail_height(item["reference"], 24),
                         detail_height(item["reviewer"], 22))
            if height != DETAIL_ROW_HEIGHT:
                ledger.set_row(row, height)
            if item["status"] == "reviewed" and item["disposition"] in {"processor_followup", "ledger_correction"}:
                for col, value in ((0, item["reference"]), (1, disposition), (3, item["reviewer"]),
                                   (4, item["note"]), (5, item["reviewed_at"])):
                    words(follow, next_follow, col, value, formats["text"])
                money(follow, next_follow, 2, item["difference_paise"], formats)
                if height != DETAIL_ROW_HEIGHT:
                    follow.set_row(next_follow, height)
                next_follow += 1
        ledger.autofilter(3, 0, 3 + len(run["items"]), 11)
        if next_follow > 4:
            follow.autofilter(3, 0, next_follow - 1, 5)
        else:
            follow.merge_range("A5:F5", "No processor follow-up or ledger correction was recorded in this comparison.", formats["description"])
            follow.set_row(4, 26)
    return Response(output.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="settlement-review-{run["id"][:12]}.xlsx"'})
