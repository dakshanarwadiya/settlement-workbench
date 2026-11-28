import type { Disposition, Entry, MatchReason } from "./api";

export const reasons: Record<MatchReason, string> = {
  matched: "Matched", amount_mismatch: "Amount mismatch",
  missing_settlement: "Missing settlement", missing_ledger: "Missing ledger entry"
};
export const dispositions: Record<Disposition, string> = {
  processor_followup: "Follow up with processor", accepted_difference: "Accept difference",
  ledger_correction: "Request ledger correction", other: "Other finding"
};
const rupees = new Intl.NumberFormat("en-IN", {style: "currency", currency: "INR", maximumFractionDigits: 0});
export function money(paise: number | bigint) {
  const value = BigInt(paise);
  const amount = value < 0n ? -value : value;
  return (value < 0n ? "−" : "") + rupees.format(amount / 100n) + "." + (amount % 100n).toString().padStart(2, "0");
}
export const isOpen = (entry: Entry) => entry.status !== "matched" && entry.status !== "reviewed";
const dateFormat = new Intl.DateTimeFormat("en-IN", {day:"numeric",month:"short",year:"numeric",hour:"2-digit",minute:"2-digit",timeZoneName:"short"});
export function dateLabel(value: string | null) {
  return value && Number.isFinite(Date.parse(value)) ? dateFormat.format(new Date(value)) : "Earlier import";
}
export function readStored(key: string) {
  try { return sessionStorage.getItem(key) ?? ""; } catch { return ""; }
}
export function remember(key: string, value: string) {
  try { sessionStorage.setItem(key, value); } catch { /* Storage is optional. */ }
}

