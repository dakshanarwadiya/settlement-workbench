import csv
import io

from fastapi.responses import Response


def inr(paise):
    if paise is None:
        return ""
    whole, fraction = divmod(abs(paise), 100)
    sign = "-" if paise < 0 else ""
    return f"{sign}{whole}.{fraction:02}"


def spreadsheet_text(value):
    # Spreadsheet programs can interpret user-entered names and notes as formulas.
    value = value or ""
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def export_run(run):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "run_id", "reference", "ledger_gross_inr", "processor_fee_inr", "expected_net_inr",
        "settled_inr", "difference_inr", "original_status", "status", "disposition",
        "reviewer", "review_note", "reviewed_at_utc",
    ])
    for row in run["items"]:
        reported_fee = row["fee_paise"] if row["received_paise"] is not None else None
        writer.writerow([
            run["id"], row["reference"], inr(row["expected_paise"]), inr(reported_fee),
            inr(row["expected_net_paise"]), inr(row["received_paise"]), inr(row["difference_paise"]),
            row["original_status"], row["status"], row["disposition"], spreadsheet_text(row["reviewer"]),
            spreadsheet_text(row["note"]), row["reviewed_at"],
        ])
    filename = f'settlement-review-{run["id"][:12]}.csv'
    return Response(content=output.getvalue().encode("utf-8-sig"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})
