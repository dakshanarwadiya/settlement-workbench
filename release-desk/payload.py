"""Build a deterministic, self-contained settlement snapshot for a named release."""

import csv
import json
from html import escape
from pathlib import Path
from string import Template


ROOT = Path(__file__).resolve().parent
HEADERS = ("reference", "expected_paise", "deposited_paise")


def read_settlements(path: Path) -> list[dict]:
    rows = []
    references = set()
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source, strict=True)
        if tuple(reader.fieldnames or ()) != HEADERS:
            raise ValueError(f"Expected these columns in order: {', '.join(HEADERS)}")
        for record in reader:
            ref = record["reference"].strip()
            if None in record or not ref or not ref.isprintable() or ref in references:
                raise ValueError(f"Invalid or duplicate reference on line {reader.line_num}")
            amounts = {}
            for column in HEADERS[1:]:
                value = (record[column] or "").strip()
                if not value.isascii() or not value.isdecimal():
                    raise ValueError(f"{column} must be a nonnegative integer on line {reader.line_num}")
                amounts[column] = int(value)
            rows.append({"reference": ref, **amounts})
            references.add(ref)
    if not rows:
        raise ValueError("Add a settlement row before building the snapshot")
    return rows


def inr(paise: int) -> str:
    """Format integer paise using Indian digit grouping, independent of machine locale."""
    whole, fraction = divmod(abs(paise), 100)
    digits = str(whole)
    groups = [digits[-3:]]
    leading = digits[:-3]
    while leading:
        groups.insert(0, leading[-2:])
        leading = leading[:-2]
    sign = "−" if paise < 0 else ""
    return f"{sign}₹{','.join(groups)}.{fraction:02}"


def register_row(record: dict) -> str:
    expected, deposited = record["expected_paise"], record["deposited_paise"]
    difference = expected - deposited
    if difference > 0:
        state, label = "short", "Short deposit"
    elif difference < 0:
        state, label = "over", "Excess deposit"
    else:
        state, label = "matched", "Matched"
    return (
        f'<tr role="row"><th scope="row" role="rowheader"><span class="reference">{escape(record["reference"])}</span>'
        f'<span class="finding {state}"><i aria-hidden="true"></i>{label}</span></th>'
        f'<td role="cell"><span class="cell-label" aria-hidden="true">Expected</span>{inr(expected)}</td>'
        f'<td role="cell"><span class="cell-label" aria-hidden="true">Deposited</span>{inr(deposited)}</td>'
        f'<td role="cell" class="variance {state}"><span class="cell-label" aria-hidden="true">Difference</span>'
        f'{inr(difference)}</td></tr>'
    )


def build_files(version: str, *, description: str = "Expected merchant payouts and actual deposits for this release.") -> dict[str, bytes]:
    rows = read_settlements(ROOT / "data" / "settlements.csv")
    expected = sum(row["expected_paise"] for row in rows)
    deposited = sum(row["deposited_paise"] for row in rows)
    difference = expected - deposited
    matched = sum(row["expected_paise"] == row["deposited_paise"] for row in rows)
    totals = {"references": len(rows), "expected_paise": expected, "deposited_paise": deposited,
              "difference_paise": difference}
    snapshot = {"schema": 1, "version": version, "currency": "INR", "rows": rows, "totals": totals}
    if difference > 0:
        outcome = "Net shortfall"
    elif difference < 0:
        outcome = "Net excess"
    else:
        outcome = "Net difference"
    page = Template((ROOT / "web" / "index.html").read_text(encoding="utf-8")).substitute(
        version=escape(version), description=escape(description), register="\n".join(register_row(row) for row in rows),
        references=len(rows), matched=matched, exceptions=len(rows) - matched, outcome=outcome,
        amount=inr(abs(difference)), expected=inr(expected), deposited=inr(deposited),
    )
    return {
        "index.html": page.encode("utf-8"),
        "style.css": (ROOT / "web" / "style.css").read_text(encoding="utf-8").encode("utf-8"),
        "snapshot.json": (json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    }
