import { useRef, useState } from "react";
import type { Decision, Disposition, Entry, Run } from "./api";
import { dateLabel, dispositions, isOpen, money, readStored, reasons, remember } from "./presentation";

type Filter = "open" | "matched" | "reviewed" | "followup" | "all";
export interface ReviewDraft { reviewer: string; disposition: Disposition | ""; note: string }
const PAGE_SIZE = 25;
function Status({entry}: {entry: Entry}) {
  const reason = entry.status === "reviewed" ? "Reviewed" : reasons[entry.original_status];
  return <span className={"status " + (isOpen(entry) ? "open" : entry.status)}>{reason}</span>;
}
function Totals({rows}: {rows: Entry[]}) {
  const totals = {ledger:0n, fees:0n, feesWithoutLedger:0n, deposited:0n, net:0n, open:0n, count:0};
  for (const row of rows) {
    totals.ledger += BigInt(row.expected_paise ?? 0);
    totals.fees += BigInt(row.fee_paise);
    if (row.expected_paise === null) totals.feesWithoutLedger += BigInt(row.fee_paise);
    totals.deposited += BigInt(row.received_paise ?? 0);
    totals.net += BigInt(row.difference_paise);
    if (isOpen(row)) {
      totals.count++;
      totals.open += BigInt(Math.abs(row.difference_paise));
    }
  }
  return <dl className="metrics" aria-label="Comparison totals">
    <div className="exposure"><dt>Unreviewed variance</dt><dd>{money(totals.open)}</dd><dd className="description">{totals.count} awaiting review · absolute differences</dd></div>
    <div><dt>Gross ledger</dt><dd>{money(totals.ledger)}</dd><dd className="description">Merchant records</dd></div>
    <div><dt>Declared fees</dt><dd>{money(totals.fees)}</dd><dd className="description">{totals.feesWithoutLedger > 0n ? money(totals.feesWithoutLedger) + " on deposits without a ledger entry" : "Processor records"}</dd></div>
    <div><dt>Deposited</dt><dd>{money(totals.deposited)}</dd><dd className="description">Net processor payouts</dd></div>
    <div><dt>Net difference</dt><dd>{money(totals.net)}</dd><dd className="description">Expected net less deposits</dd></div>
  </dl>;
}
function Detail({entry, busy, onReview, drafts}: {entry: Entry; busy:boolean; onReview:(decision:Decision)=>Promise<void>;drafts:Map<string,ReviewDraft>}) {
  const [draft, setDraft] = useState<ReviewDraft>(() => drafts.get(entry.reference) ?? {reviewer:readStored("settlement.reviewer"),disposition:"",note:""});
  const [confirm, setConfirm] = useState(false);
  const line = (name:string, value:number|null) => <div><dt>{name}</dt><dd>{value === null ? "No entry" : money(value)}</dd></div>;
  const change = (part: Partial<ReviewDraft>) => {
    const updated = {...draft,...part};
    drafts.set(entry.reference,updated);
    setConfirm(false);
    setDraft(updated);
  };
  return <div className="detail-body">
    <div className="detail-ident"><div><h3>{entry.reference}</h3><p>{reasons[entry.original_status]}</p></div>
      {entry.status === "reviewed" && <Status entry={entry}/>}</div>
    <dl className="comparison">
      {line("Gross ledger amount",entry.expected_paise)}
      {line("Declared processor fee",entry.received_paise === null ? null : entry.fee_paise)}
      {line("Expected net",entry.expected_net_paise)}
      {line("Deposited amount",entry.received_paise)}
      {line("Difference",entry.difference_paise)}
    </dl>
    {isOpen(entry) && <form className="review-form" onSubmit={event => {
      event.preventDefault();
      if (!draft.disposition || !draft.note.trim() || !draft.reviewer.trim()) {setConfirm(true);return;}
      remember("settlement.reviewer",draft.reviewer.trim());
      void onReview({reference:entry.reference,reviewer:draft.reviewer.trim(),disposition:draft.disposition,note:draft.note.trim()});
    }}>
      <h4>Record a decision</h4>
      <fieldset disabled={busy}>
        <div className="decision-head">
          <label>Disposition<select required value={draft.disposition} onChange={e=>change({disposition:e.target.value as ReviewDraft["disposition"]})}>
            <option value="">Choose an outcome</option>
            {Object.entries(dispositions).map(([key,title])=><option key={key} value={key}>{title}</option>)}
          </select></label>
          <label>Reviewer name<input required maxLength={80} autoComplete="name" value={draft.reviewer} onChange={e=>change({reviewer:e.target.value})}/></label>
        </div>
        <label>Review note<textarea required rows={2} maxLength={500} value={draft.note} onChange={e=>change({note:e.target.value})}/></label>
      </fieldset>
      <p className="help">The decision and entered name appear in the exported report.</p>
      {confirm && <p role="alert" className="error">Enter your name, an outcome and a note.</p>}
      <button type="submit" className="button primary" disabled={busy}>Save decision</button>
    </form>}
    {entry.status === "reviewed" && <section className="review-record"><h4>Recorded decision</h4>
      {entry.disposition && <strong>{dispositions[entry.disposition]}</strong>}
      <p className="note">{entry.note}</p>
      <p className="help">{[entry.reviewer,entry.reviewed_at && dateLabel(entry.reviewed_at)].filter(Boolean).join(" · ") || "Saved in an earlier version without reviewer details."}</p>
    </section>}
    {entry.status === "matched" && <p className="match-explanation">{entry.fee_paise ? "The net deposit matches the ledger amount after the declared fee." : "The ledger and processor amounts agree."}</p>}
  </div>;
}
function filterRows(row:Entry, filter:Filter) {
  if (filter === "all") return true;
  if (filter === "open") return isOpen(row);
  if (filter === "followup") return row.status === "reviewed" && (row.disposition === "processor_followup" || row.disposition === "ledger_correction");
  return row.status === filter;
}
export function RunView({run,busy,onReview,drafts}: {run:Run;busy:boolean;onReview:(decision:Decision)=>Promise<void>;drafts:Map<string,ReviewDraft>}) {
  const [filter,setFilter] = useState<Filter>(run.items.some(isOpen) ? "open" : "all");
  const [search,setSearch] = useState("");
  const [sort,setSort] = useState("variance");
  const [chosen,setChosen] = useState("");
  const [page,setPage] = useState(0);
  const detailTitle = useRef<HTMLHeadingElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const needle = search.trim().toLowerCase();
  const visible = run.items.filter(row => filterRows(row,filter) && row.reference.toLowerCase().includes(needle));
  visible.sort((a,b) => (sort === "variance" ? Math.abs(b.difference_paise)-Math.abs(a.difference_paise) : 0) || a.reference.localeCompare(b.reference));
  const pages = Math.ceil(visible.length / PAGE_SIZE);
  const currentPage = Math.max(0, Math.min(page, pages - 1));
  const pageRows = visible.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE);
  const selected = pageRows.find(row=>row.reference===chosen) ?? pageRows[0];
  const tabs = [["open","Open"],["reviewed","Reviewed"],["followup","Follow-up"],["matched","Matched"],["all","All"]] as const;
  function changeFilter(next: Filter) {
    setFilter(next);
    setPage(0);
    setChosen("");
  }
  function changePage(next: number) {
    setPage(next);
    setChosen("");
    list.current?.scrollTo({top:0});
  }
  return <>
    <Totals rows={run.items}/>
    <div className="workspace">
      <section className="panel queue" aria-labelledby="queue-title">
        <div className="panel-head"><h2 id="queue-title">Transaction queue</h2><span>{run.items.length} references</span></div>
        <div className="filters" role="group" aria-label="Filter transactions">{tabs.map(([key,label]) =>
          <button type="button" key={key} aria-pressed={filter===key} disabled={busy} onClick={()=>changeFilter(key)}>
            {label}<span>{run.items.filter(row=>filterRows(row,key)).length}</span>
          </button>
        )}</div>
        {filter === "followup" && <p className="filter-help">Reviewed entries requiring a processor follow-up or ledger correction.</p>}
        <div className="queue-tools"><label className="search"><span className="sr-only">Search references</span><input type="search" placeholder="Search references" value={search} disabled={busy} onChange={e=>{setSearch(e.target.value);setPage(0);}}/></label>
          <label className="sort"><span className="sr-only">Sort transactions</span><select disabled={busy} value={sort} onChange={e=>{setSort(e.target.value);setPage(0);}}>
            <option value="variance">Largest variance</option><option value="reference">Reference A–Z</option></select></label></div>
        {visible.length ? <><div className="table-head"><span>Reference / finding</span><span>Difference</span></div>
          <ul ref={list} className="entry-list" aria-label="Transactions">{pageRows.map(entry=><li key={entry.reference}>
            <button type="button" className={"entry"+(selected?.reference===entry.reference ? " selected":"")} aria-pressed={selected?.reference===entry.reference}
              disabled={busy} onClick={()=>{
                setChosen(entry.reference);
                if (window.matchMedia("(max-width: 800px)").matches) detailTitle.current?.scrollIntoView({block:"start"});
                detailTitle.current?.focus({preventScroll:true});
              }}>
              <span className="entry-main"><strong>{entry.reference}</strong><Status entry={entry}/></span><span className="difference">{money(entry.difference_paise)}</span>
            </button>
          </li>)}</ul>
          {pages > 1 && <div className="pagination" role="group" aria-label="Transaction pages">
            <button type="button" disabled={busy || !currentPage} onClick={()=>changePage(currentPage-1)}>Previous</button>
            <span aria-live="polite">Page {currentPage+1} of {pages}</span>
            <button type="button" disabled={busy || currentPage+1===pages} onClick={()=>changePage(currentPage+1)}>Next</button>
          </div>}</> : <div className="empty"><strong>{needle ? "No matching references" : filter === "open" ? "The review queue is clear" : "No entries in this view"}</strong>
            <p>{needle ? "Try another reference or clear the search." : "View all transactions to inspect the full reconciliation."}</p>
            <button type="button" className="text-button" onClick={()=>{setSearch("");changeFilter("all");}}>Show all transactions</button></div>}
      </section>
      <section className="panel detail" aria-labelledby="detail-title">
        <div className="panel-head"><h2 id="detail-title" ref={detailTitle} tabIndex={-1}>Entry details</h2>
          {selected && <button type="button" className="text-button" disabled={busy}
            onClick={()=>list.current?.querySelector<HTMLButtonElement>('button[aria-pressed="true"]')?.focus()}>Back to queue</button>}
        </div>
        {selected ? <Detail key={selected.reference} entry={selected} busy={busy} drafts={drafts} onReview={onReview}/> : <p className="empty">Select a transaction from the queue to inspect it here.</p>}
      </section>
    </div>
  </>;
}

