import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, ApiError, request } from "./api";
import type { Decision, Run, RunSummary, SourceFiles } from "./api";
import { ImportPanel } from "./ImportPanel";
import { RunView } from "./RunView";
import type { ReviewDraft } from "./RunView";
import { dateLabel, readStored, remember } from "./presentation";
import sampleLedger from "../../samples/merchant-ledger.csv?raw";
import samplePayouts from "../../samples/processor-settlements.csv?raw";
import "./styles.css";

type Page = "workspace" | "history";
const runUrl = (id: string) => "/api/runs/" + encodeURIComponent(id);
const titleFor = (id:string) => readStored("settlement.title." + id) || "Comparison " + id.slice(0, 8);
function message(cause:unknown) {return cause instanceof Error ? cause.message : "The request could not be completed.";}
function App() {
  const [run,setRun] = useState<Run|null>(null);
  const [page,setPage] = useState<Page>("workspace");
  const [showImport,setImport] = useState(true);
  const [demo,setDemo] = useState(false);
  const [busy,setBusy] = useState("startup");
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  const [history,setHistory] = useState<RunSummary[]>([]);
  const [historyReady,setHistoryReady] = useState(false);
  const [source,setSource] = useState("");
  const draftsByRun = useRef(new Map<string, Map<string, ReviewDraft>>());

  useEffect(()=>{
    let mounted = true;
    async function start() {
      try {
        let id = readStored("settlement.last");
        let title = id ? titleFor(id) : "";
        if (!id) {
          try {
            const old = JSON.parse(readStored("settlement-workbench.latest") || "null");
            if (old && typeof old.id === "string") {id = old.id; title = String(old.source || titleFor(id));}
          } catch { /* Older storage may be incomplete. */ }
        }
        const [session, saved] = await Promise.allSettled([
          api<{mode:string}>("/api/session"),
          id ? api<Run>(runUrl(id)) : Promise.resolve(null)
        ]);
        if (!mounted) return;
        if (session.status === "rejected") throw session.reason;
        setDemo(session.value.mode === "demo");
        if (saved.status === "rejected") throw saved.reason;
        if (saved.value) {setRun(saved.value);setSource(saved.value.label || title);setImport(false);}
      } catch(cause) {
        if (!mounted) return;
        if (cause instanceof ApiError && cause.status === 404) {
          remember("settlement.last",""); remember("settlement-workbench.latest","");
        } else setError(message(cause));
      } finally {if (mounted) setBusy("");}
    }
    void start(); return ()=>{mounted=false;};
  },[]);
  function openRun(value:Run, title:string) {
    const savedTitle = value.label || title;
    setRun(value);setSource(savedTitle);setImport(false);setPage("workspace");
    remember("settlement.last",value.id);remember("settlement.title."+value.id,savedTitle);
  }
  function draftsFor(runId: string) {
    let drafts = draftsByRun.current.get(runId);
    if (!drafts) {
      drafts = new Map<string, ReviewDraft>();
      draftsByRun.current.set(runId, drafts);
    }
    return drafts;
  }
  async function loadHistory() {
    if (busy) return;
    setBusy("history");setHistoryReady(false);setPage("history");setError("");setNotice("");
    try {
      const response = await api<{runs:RunSummary[]}>("/api/runs");
      setHistory(response.runs);setHistoryReady(true);
    } catch(cause){setError(message(cause));}
    finally{setBusy("");}
  }
  async function reopen(id:string) {
    if(busy)return;
    setBusy("open");setError("");setNotice("");
    try{openRun(await api<Run>(runUrl(id)),titleFor(id));}
    catch(cause){setError(message(cause));}
    finally{setBusy("");}
  }
  function workspace() {setPage("workspace");setError("");setNotice("");}
  async function compare(files?: SourceFiles, label = "Synthetic sample") {
    if(busy)return;
    setBusy(files ? "import" : "sample");setError("");setNotice("");
    try {
      const inputs = files ?? {ledger_csv:sampleLedger, settlements_csv:samplePayouts};
      const cleanLabel = Array.from(label.replace(/\s+/g," ").trim()).slice(0,160).join("");
      const result = await api<Run>("/api/runs",{...inputs,label:cleanLabel || "Imported statements"});
      openRun(result,cleanLabel);
      const count = result.items.length;
      setNotice("Compared "+count+" transaction "+(count===1 ? "reference." : "references."));
    } catch(cause){setError(message(cause));}
    finally{setBusy("");}
  }
  async function review(decision:Decision) {
    if(busy || !run)return;
    setBusy("review");setNotice("");setError("");
    try {
      setRun(await api<Run>(runUrl(run.id)+"/review",decision));setNotice("Decision saved for "+decision.reference+".");
    } catch(cause) {
      if(cause instanceof ApiError && cause.status===409) {
        try {setRun(await api<Run>(runUrl(run.id)));setError("A decision already exists for "+decision.reference+". Open Reviewed to inspect it.");}
        catch {setError("A decision already exists. Refresh this comparison to read it.");}
      } else setError(message(cause));
    } finally {setBusy("");}
  }
  async function download(format: "csv" | "xlsx") {
    if(busy || !run)return;
    setBusy(format);setNotice("");setError("");
    try {
      const response = await request(runUrl(run.id)+"/export."+format);
      const fileUrl = URL.createObjectURL(await response.blob());
      const a = document.createElement("a");
      a.href=fileUrl; a.download="settlement-report-"+run.id.slice(0,12)+"."+format;
      document.body.append(a);a.click();a.remove(); setTimeout(()=>URL.revokeObjectURL(fileUrl),10_000);
      setNotice(format === "xlsx" ? "Excel workbook exported." : "Reconciliation report exported.");
    } catch(cause){setError(message(cause));}
    finally{setBusy("");}
  }
  return <>
    <a className="skip" href="#content">Skip to workspace</a>
    <header className="masthead"><div className="page-width mast-inner">
      <div className="brand"><span className="mark" aria-hidden="true"><i/><i/><i/></span>Settlement Workbench</div>
      <nav aria-label="Main navigation">
        <button type="button" aria-current={page==="workspace"?"page":undefined} disabled={!!busy} onClick={workspace}>Workspace</button>
        <button type="button" aria-current={page==="history"?"page":undefined} disabled={!!busy} onClick={()=>void loadHistory()}>Run history</button>
        <a href="/release-desk/">Release desk</a>
      </nav>
    </div></header>
    <main className="page-width" id="content" tabIndex={-1}>
      <div className="page-heading"><div>
        <h1>{page==="history"?"Run history":"Settlement review"}</h1>
        <p>{page==="history" ? "Reopen a saved comparison and its review decisions." : run ? source : "Reconcile merchant records with processor payouts in Indian rupees."}</p>
      </div>
      {page==="workspace" && run && <div className="actions">
        <button className="button secondary" disabled={!!busy} aria-expanded={showImport} onClick={()=>{setImport(!showImport); setError("");setNotice("");}}>{showImport?"Close import":"Import files"}</button>
        <button className="button secondary" disabled={!!busy} onClick={()=>void download("csv")}>Export report (CSV)</button>
        <button className="button primary" disabled={!!busy} onClick={()=>void download("xlsx")}>Excel workbook</button>
      </div>}</div>
      {demo && <p className="demo-cue">Browser-specific demo workspace · Use fictional data only.</p>}
      {error && <div className="feedback error" role="alert">{error}</div>}
      <div role="status" aria-live="polite" className={busy || notice?"feedback":"sr-only"}>
        {busy ? ({startup:"Opening workspace…",history:"Loading run history…",open:"Opening comparison…",import:"Comparing files…",sample:"Loading sample…",review:"Saving decision…",csv:"Preparing CSV report…",xlsx:"Preparing Excel workbook…"} as Record<string,string>)[busy] : notice}
      </div>
      {page==="history" ? <section className="panel history" aria-label="Previous comparisons">
        <div className="panel-head"><h2>Saved comparisons</h2>{historyReady && <span>{history.length} {history.length===1?"run":"runs"}</span>}</div>
        {historyReady && (history.length ? <ul>{history.map(item=><li key={item.id}><button type="button" disabled={!!busy} onClick={()=>void reopen(item.id)}>
          <span className="history-title"><strong>{item.label || titleFor(item.id)}</strong><small>{dateLabel(item.created_at)}</small></span>
          <span className="history-counts">{item.reference_count} references <b>{item.open_count} open</b></span>
        </button></li>)}</ul> : <div className="empty"><strong>No saved comparisons yet</strong><p>Import two statements or explore the synthetic sample to create one.</p><button className="text-button" onClick={workspace}>Open workspace</button></div>)}
        {!historyReady && !busy && <div className="empty"><button className="text-button" onClick={()=>void loadHistory()}>Retry history</button></div>}
      </section> : <>
        {showImport && <ImportPanel busy={!!busy} demo={demo} onSample={()=>void compare()} onImport={(data,title)=>void compare(data,title)}/>}
        {run && <RunView key={run.id} run={run} busy={!!busy} onReview={review} drafts={draftsFor(run.id)}/>}
      </>}
    </main>
  </>;
}
createRoot(document.getElementById("root")!).render(<App/>);

