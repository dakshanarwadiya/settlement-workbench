export type MatchReason = "matched" | "amount_mismatch" | "missing_settlement" | "missing_ledger";
export type Disposition = "processor_followup" | "accepted_difference" | "ledger_correction" | "other";

export interface Entry {
  reference: string;
  expected_paise: number | null;
  received_paise: number | null;
  fee_paise: number;
  expected_net_paise: number | null;
  difference_paise: number;
  status: MatchReason | "reviewed";
  original_status: MatchReason;
  reviewer: string | null;
  disposition: Disposition | null;
  reviewed_at: string | null;
  note: string | null;
}
export interface Run { id: string; label: string | null; created_at: string | null; items: Entry[] }
export interface RunSummary { id: string; label: string | null; created_at: string | null; reference_count: number; open_count: number }
export interface SourceFiles { ledger_csv: string; settlements_csv: string }
export interface Decision { reference: string; reviewer: string; disposition: Disposition; note: string }

export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}
export async function request(path: string, body?: object): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(path, {
      credentials: "same-origin",
      cache: "no-store",
      ...(body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
    });
  } catch {
    throw new Error("Connection interrupted. Check the connection and try again.");
  }
  if (!response.ok) {
    const details = (await response.json().catch(() => ({}))).detail;
    if (typeof details === "string") throw new ApiError(response.status, details);
    if (Array.isArray(details)) {
      const text = details.map((item: { msg?: string }) => item.msg).filter(Boolean).join(". ");
      if (text) throw new ApiError(response.status, text);
    }
    throw new ApiError(response.status, "Request failed (HTTP " + response.status + "). Please try again.");
  }
  return response;
}
export async function api<T>(path: string, body?: object): Promise<T> {
  return (await request(path, body)).json() as Promise<T>;
}

