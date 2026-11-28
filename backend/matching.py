import csv
import hashlib
import io
import json
import re


MAX_CSV_CHARACTERS = 256_000
MAX_ROWS = 1_000
REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,79}")
INR_AMOUNT = re.compile(r"[0-9]{1,10}(?:\.[0-9]{1,2})?")


def amount_in_paise(value: str, location: str, field: str) -> int:
    if not INR_AMOUNT.fullmatch(value):
        raise ValueError(
            f"{location} has an invalid {field}. Use a nonnegative INR value "
            "with up to 10 whole digits and two decimal places."
        )
    rupees, _, fraction = value.partition(".")
    return int(rupees) * 100 + int(fraction.ljust(2, "0"))


def _parse_csv(contents: str, label: str, allow_fees: bool) -> tuple[dict[str, int], dict[str, int]]:
    if len(contents) > MAX_CSV_CHARACTERS:
        raise ValueError(f"{label} exceeds {MAX_CSV_CHARACTERS} characters.")
    reader = csv.reader(io.StringIO(contents.removeprefix("\ufeff"), newline=""), strict=True)
    amounts: dict[str, int] = {}
    fees: dict[str, int] = {}
    try:
        header = [field.strip().lower() for field in next(reader, [])]
        has_fees = allow_fees and header == ["reference", "amount", "fee"]
        if not has_fees and header != ["reference", "amount"]:
            if allow_fees:
                raise ValueError(f"{label} must begin with reference,amount or reference,amount,fee.")
            raise ValueError(f"{label} must begin with the header reference,amount.")
        for row in reader:
            if not row:
                continue
            location = f"{label}, line {reader.line_num}"
            if len(row) != len(header):
                raise ValueError(f"{location}: expected {len(header)} columns.")
            reference = row[0].strip()
            if not REFERENCE.fullmatch(reference):
                raise ValueError(f"{location}: invalid reference. Use 1–80 letters, digits, dots, dashes, underscores or slashes, starting with a letter or digit.")
            if reference in amounts:
                raise ValueError(f"{location}: duplicate reference {reference}.")
            if len(amounts) >= MAX_ROWS:
                raise ValueError(f"{label} exceeds {MAX_ROWS} data rows.")
            amounts[reference] = amount_in_paise(row[1].strip(), location, "amount")
            if has_fees:
                fee = amount_in_paise(row[2].strip(), location, "fee")
                if fee:
                    fees[reference] = fee
    except csv.Error as exc:
        raise ValueError(f"{label}, line {reader.line_num}: invalid CSV.") from exc
    return amounts, fees


def parse_statement(contents: str, label: str) -> dict[str, int]:
    amounts, _ = _parse_csv(contents, label, allow_fees=False)
    return amounts


def parse_settlements(contents: str, label: str = "Processor settlements") -> tuple[dict[str, int], dict[str, int]]:
    """Return actual net deposits and the nonzero fees declared by the processor."""
    return _parse_csv(contents, label, allow_fees=True)


def compare_statements(
    ledger: dict[str, int], settlements: dict[str, int], fees: dict[str, int] | None = None
) -> list[dict]:
    if not ledger and not settlements:
        raise ValueError("Add at least one transaction to either statement.")
    fees = fees or {}
    items = []
    for reference in sorted(ledger.keys() | settlements.keys()):
        expected = ledger.get(reference)
        received = settlements.get(reference)
        fee = fees.get(reference, 0)
        expected_net = None if expected is None else expected - fee
        if expected_net is not None and expected_net < 0:
            raise ValueError(f"Declared processor fee for {reference} exceeds its gross merchant amount.")
        difference = (expected_net or 0) - (received or 0)
        if expected is None:
            status = "missing_ledger"
        elif received is None:
            status = "missing_settlement"
        elif difference:
            status = "amount_mismatch"
        else:
            status = "matched"
        items.append({
            "reference": reference,
            "expected_paise": expected,
            "received_paise": received,
            "fee_paise": fee,
            "expected_net_paise": expected_net,
            "difference_paise": difference,
            "status": status,
            "note": None,
        })
    return items


def statement_key(
    ledger: dict[str, int], settlements: dict[str, int], fees: dict[str, int] | None = None
) -> str:
    # Preserve saved comparisons made before the optional fee column existed.
    statements = [ledger, settlements]
    nonzero_fees = {ref: fee for ref, fee in (fees or {}).items() if fee}
    if nonzero_fees:
        statements.append(nonzero_fees)
    normalized = json.dumps(statements, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
