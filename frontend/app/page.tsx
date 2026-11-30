"use client";
import { FormEvent, useEffect, useState } from "react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { buildAskRequest, ChurnPoint, HotspotResponse, normalizeChurnResponse, normalizeHotspotResponse } from "../src/repo-api";

type Citation = { file_path: string; start_line: number; end_line: number; text: string };
type Message = { role: "user" | "assistant"; text: string; citations?: Citation[] };
const api = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export default function Home() {
  const [repoId, setRepoId] = useState("1410252778");
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [error, setError] = useState("");
  const [churn, setChurn] = useState<ChurnPoint[]>([]);
  const [hotspots, setHotspots] = useState<HotspotResponse>({ files: [], co_changes: [] });
  const [threadId, setThreadId] = useState("");
  useEffect(() => {
    const existing = localStorage.getItem("repo-chat-thread");
    if (!existing) return;
    setThreadId(existing);
    fetch(`${api}/api/repos/threads/${existing}`).then(r => r.ok ? r.json() : Promise.reject())
      .then(d => setMessages((d.messages ?? []).map((m: {role: "user"|"assistant"; content: string; citations?: Citation[]}) => ({role:m.role,text:m.content,citations:m.citations}))))
      .catch(() => {});
  }, []);
  useEffect(() => {
    fetch(`${api}/api/repos/${repoId}/churn?days=30`).then(r => r.ok ? r.json() : Promise.reject())
      .then(d => setChurn(normalizeChurnResponse(d)))
      .catch(() => setChurn([]));
  }, [repoId]);
  useEffect(() => {
    fetch(`${api}/api/repos/${repoId}/hotspots?days=90&limit=12`).then(r => r.ok ? r.json() : Promise.reject())
      .then(d => setHotspots(normalizeHotspotResponse(d)))
      .catch(() => setHotspots({ files: [], co_changes: [] }));
  }, [repoId]);
  async function ask(e: FormEvent) {
    e.preventDefault(); if (!question.trim() || busy) return;
    const q = question.trim(); setQuestion(""); setMessages(m => [...m, { role: "user", text: q }]); setBusy(true); setError("");
    try {
      const response = await fetch(`${api}/api/repos/ask`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(buildAskRequest(repoId, q, threadId)) });
      const data = await response.json(); if (!response.ok) throw new Error(data.detail ?? "Request failed");
      setThreadId(data.thread_id); localStorage.setItem("repo-chat-thread", data.thread_id);
      setMessages(m => [...m, { role: "assistant", text: data.answer, citations: data.citations }]);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not reach the backend"); }
    finally { setBusy(false); }
  }
  return <main className="shell">
    <header><div><span className="mark">R</span><strong>RepoLens</strong><small>Repository intelligence</small></div><span className="status">● API-backed</span></header>
    <section className="top"><div><p className="eyebrow">WORKSPACE</p><h1>Understand your codebase.</h1><p>Ask questions and jump straight to the relevant source.</p></div><label>Repository ID<input value={repoId} onChange={e => setRepoId(e.target.value)} inputMode="numeric" /></label></section>
    <section className="grid"><article className="panel chart"><div className="panel-title"><div><p className="eyebrow">ENGINEERING ACTIVITY</p><h2>File churn</h2></div><span>Last 30 days</span></div>{churn.length ? <div className="real-chart"><ResponsiveContainer width="100%" height="100%"><AreaChart data={churn}><CartesianGrid strokeDasharray="3 3" stroke="#edf0f5"/><XAxis dataKey="date" tick={{fontSize:10}}/><YAxis tick={{fontSize:10}}/><Tooltip/><Area type="monotone" dataKey="additions" stroke="#6258e8" fill="#dedcff"/><Area type="monotone" dataKey="deletions" stroke="#f08c6c" fill="#ffe5dc"/></AreaChart></ResponsiveContainer></div> : <div className="chart-empty"><div className="chart-bars"><i/><i/><i/><i/><i/><i/><i/><i/></div><p>No commit-timestamped churn in this window.</p><small>Re-run full ingestion to populate historical commit dates.</small></div>}</article>
      <article className="panel chart"><div className="panel-title"><div><p className="eyebrow">HOTSPOT ANALYSIS</p><h2>Most changed files</h2></div><span>Last 90 days</span></div>{hotspots.files.length ? <div className="hotspot-chart"><ResponsiveContainer width="100%" height="100%"><BarChart data={hotspots.files} layout="vertical" margin={{ left: 12, right: 18 }}><CartesianGrid strokeDasharray="3 3" stroke="#edf0f5"/><XAxis type="number" tick={{fontSize:10}}/><YAxis type="category" dataKey="filename" width={245} tick={{fontSize:8}} tickFormatter={(name: string) => name.split("/").pop() ?? name}/><Tooltip labelFormatter={(name) => String(name)} formatter={(value, name) => [value, name === "commit_count" ? "Commits touched" : name]}/><Bar dataKey="commit_count" name="Commits touched" fill="#6258e8" radius={[0,5,5,0]}/></BarChart></ResponsiveContainer></div> : <div className="chart-empty"><p>No file-level changes found for this period.</p><small>Run initial ingestion to populate file history.</small></div>}
        <div className="cochange"><h3>Frequently changed together</h3>{hotspots.co_changes.length ? hotspots.co_changes.slice(0,5).map(pair => <div key={`${pair.file_a}:${pair.file_b}`}><span title={pair.file_a}>{pair.file_a.split("/").slice(-2).join("/")}</span><b>↔</b><span title={pair.file_b}>{pair.file_b.split("/").slice(-2).join("/")}</span><small>{pair.shared_commits} shared commits</small></div>) : <p>No file pairs appeared together in at least two commits.</p>}</div>
      </article>
      <article className="panel chat"><div className="panel-title"><div><p className="eyebrow">CODE ASSISTANT</p><h2>Ask this repository</h2></div><span className="badge">Gemma · local</span></div><div className="messages">{!messages.length && <div className="welcome"><span>✳</span><h3>What are you looking for?</h3><p>Ask about classes, methods, locking, or design choices.</p></div>}{messages.map((m,i)=><div className={`message ${m.role}`} key={i}><p>{m.text}</p>{m.citations?.map((c,j)=><details key={j}><summary>{c.file_path} · L{c.start_line}–L{c.end_line}</summary><pre>{c.text}</pre></details>)}</div>)}{busy && <div className="thinking">Searching code and preparing an answer…</div>}</div>{error && <p className="error">{error}</p>}<form onSubmit={ask}><textarea value={question} onChange={e=>setQuestion(e.target.value)} placeholder="Ask a question about your code…" rows={2}/><button disabled={busy || !question.trim()}>{busy ? "Working…" : "Ask ↗"}</button></form></article></section>
    <footer>Answers are grounded in indexed source. Select a citation to inspect the retrieved snippet.</footer>
  </main>;
}
