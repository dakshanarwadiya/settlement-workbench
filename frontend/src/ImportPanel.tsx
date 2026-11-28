import { useState } from "react";
import type { FormEvent } from "react";
import type { SourceFiles } from "./api";

interface Props {
  busy: boolean;
  demo: boolean;
  onSample: () => void;
  onImport: (files: SourceFiles, label: string) => void;
}

export function ImportPanel({busy, demo, onSample, onImport}: Props) {
  const [ledger, setLedger] = useState<File | null>(null);
  const [settlements, setSettlements] = useState<File | null>(null);
  const [error, setError] = useState("");
  const [reading, setReading] = useState(false);
  async function importFiles(event: FormEvent) {
    event.preventDefault();
    if (!ledger || !settlements || busy || reading) return;
    setError("");
    setReading(true);
    try {
      if (Math.max(ledger.size, settlements.size) > 1_024_000) {
        throw new Error("Each file supports up to 256,000 characters and 1,000 records.");
      }
      const decoder = new TextDecoder("utf-8", {fatal: true});
      const [left, right] = await Promise.all([ledger.arrayBuffer(), settlements.arrayBuffer()]);
      let contents: SourceFiles;
      try { contents = {ledger_csv: decoder.decode(left), settlements_csv: decoder.decode(right)}; }
      catch { throw new Error("Save both files as UTF-8 CSV and try again."); }
      onImport(contents, ledger.name + " · " + settlements.name);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not read these files."); }
    finally { setReading(false); }
  }
  const locked = busy || reading;
  return <section className="import-grid" aria-label="Start a comparison">
    <div className="sample-card">
      <div className="card-topline"><span className="file-symbol" aria-hidden="true"></span>Sample workspace</div>
      <h2>Review a sample settlement</h2>
      <p>Trace a short payment, a missing payout and a declared fee across two synthetic INR statements.</p>
      <button type="button" className="button light" disabled={locked} onClick={onSample}>Use sample files</button>
      <dl className="sample-example">
        <div><dt>Merchant expects</dt><dd>₹10,000.00</dd></div>
        <div><dt>Processor deposits</dt><dd>₹9,750.00</dd></div>
        <div><dt>Difference to review</dt><dd>₹250.00</dd></div>
      </dl>
    </div>
    <form className="panel import-card" onSubmit={importFiles}>
      <h2>Import statements</h2>
      <p>{demo ? "Choose two fictional statements for the same settlement period." : "Choose the merchant and processor exports for the same settlement period."}</p>
      <div className="file-inputs">
        <label>Merchant ledger CSV<input type="file" accept=".csv,text/csv" required disabled={locked} onChange={e => {setLedger(e.target.files?.[0] ?? null); setError("");}}/></label>
        <label>Processor settlements CSV<input type="file" accept=".csv,text/csv" required disabled={locked} onChange={e => {setSettlements(e.target.files?.[0] ?? null); setError("");}}/></label>
      </div>
      <details><summary>CSV format and limits</summary>
        <p>Use <code>reference,amount</code> for the ledger. Processor amounts are net deposits. Add the optional <code>fee</code> column to report fees in rupees.</p>
        <p>Both files accept UTF-8, unique references and up to 1,000 rows each. Use nonnegative INR amounts with up to two decimal places. Include a zero for fee-free rows when the fee column is present.</p>
      </details>
      {error && <p className="error" role="alert">{error}</p>}
      <button className="button primary" disabled={locked || !ledger || !settlements}>{reading ? "Reading files…" : "Compare files"}</button>
    </form>
  </section>;
}

