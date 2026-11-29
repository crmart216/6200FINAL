import React, { useEffect, useState } from "react";

type Group = { group_id: string; group_name: string };
type Directory = { run_id: string; groups: Group[] };
type Capture = { run_id: string; group_id: string; capturing_member: string; epoch: number; captured_at: string; cutoff: number };
type Row = { transcript_index: number; epoch: number | null; relation: string; result: string; plaintext: string | null };
type Report = { capture: Capture; rows: Row[] };

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch("/inspector/" + path, { cache: "no-store", ...options });
  const body = await response.json().catch(() => null);
  if (!response.ok || body === null) throw new Error(body?.detail || "The inspector returned an invalid response.");
  return body;
}

export function App() {
  const [directory, setDirectory] = useState<Directory | null>(null);
  const [group, setGroup] = useState("");
  const [token, setToken] = useState("");
  const [index, setIndex] = useState("1");
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setBusy(true);
    setError("");
    request<Directory>("groups", { signal: controller.signal }).then(data => {
      setDirectory(data);
      setGroup(data.groups[0]?.group_id ?? "");
    }).catch(err => { if (!controller.signal.aborted) setError(err.message); })
      .finally(() => { if (!controller.signal.aborted) setBusy(false); });
    return () => controller.abort();
  }, [reload]);

  async function attempt(all: boolean) {
    if (!directory) return;
    setBusy(true);
    setReport(null);
    setError("");
    try {
      setReport(await request<Report>("attempt", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ group_id: group, run_id: directory.run_id, token: token.trim(),
          transcript_index: all ? null : Number(index) })
      }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Inspection failed.");
    } finally { setBusy(false); }
  }

  function clearReport() { setReport(null); setError(""); }
  const ready = !busy && !!group && !!token.trim();
  const validIndex = /^\d+$/.test(index) && Number.isSafeInteger(Number(index)) && Number(index) > 0;
  return <main>
    <header><h1>Transcript inspector</h1><p>Inspect archived messages with Bob’s frozen decryption state.</p></header>
    <section aria-label="Inspection controls" className="controls">
      <label>Demo group<select value={group} disabled={busy} onChange={e => {
        setGroup(e.target.value); setToken(""); clearReport();
      }}>{!group && <option value="">No groups available</option>}
        {directory?.groups.map(g => <option key={g.group_id} value={g.group_id}>{g.group_name} · {g.group_id}</option>)}
      </select></label>
      <label>Capture token<input type="password" autoComplete="off" spellCheck={false} value={token}
        disabled={busy} placeholder="Paste token from Tkinter" onChange={e => { setToken(e.target.value); clearReport(); }}/></label>
      <label>Transcript index<input inputMode="numeric" value={index} disabled={busy}
        onChange={e => { setIndex(e.target.value); clearReport(); }}/></label>
      <div className="actions"><button disabled={!ready || !validIndex} onClick={() => attempt(false)}>Try index</button>
        <button disabled={!ready} onClick={() => attempt(true)}>Try all messages</button></div>
    </section>
    {busy && <p role="status">Loading…</p>}
    {error && <p role="alert">{error}</p>}
    {!busy && <button className="reload" onClick={() => {
      setDirectory(null); setGroup(""); setToken(""); clearReport(); setReload(n => n + 1);
    }}>Reload groups</button>}
    {report && <section aria-label="Inspection results"><h2>Capture at T</h2>
      <dl>{Object.entries({
        "Last committed index": "#" + report.capture.cutoff, "Applied epoch": report.capture.epoch,
        "Capturing member": report.capture.capturing_member, "Captured": new Date(report.capture.captured_at).toLocaleString(),
        "Group": report.capture.group_id, "Demo run": report.capture.run_id
      }).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}</dl>
      {report.rows.length === 0 ? <p>No messages have been archived in this group.</p> :
        <div className="scroll"><table><caption>Authenticated inspection results</caption>
          <thead><tr>{["Index", "Epoch", "Relation to T", "Result", "Recovered text"].map(s => <th key={s}>{s}</th>)}</tr></thead>
          <tbody>{report.rows.map(r => <tr key={r.transcript_index}><th scope="row">#{r.transcript_index}</th><td>{r.epoch ?? "—"}</td>
            <td>{r.relation}</td><td className={r.result === "Decrypted" ? "success" : ""}>{r.result}</td>
            <td className="message">{r.result === "Decrypted" ? r.plaintext : "—"}</td></tr>)}</tbody></table></div>}
    </section>}
  </main>;
}
