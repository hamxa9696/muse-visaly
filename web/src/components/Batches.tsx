import { ChevronDown, Send } from "lucide-react";
import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { api, useApi } from "../api";
import { useRun } from "../run";
import { BorderBeam } from "./magic";
import StartRun from "./StartRun";
import { LoadError, flag, useToast } from "./ui";

type BatchJob = { id: string; title: string; company: string; country: string; collar: string | null; sendable: boolean; chance: number; size?: string; lane: string; close?: number; matched?: number };
type Batch = { number: number; jobs: BatchJob[]; countries: { country: string; name: string; n: number }[]; auto: number; own_roles: number; top: number; low: number };
type Place = { code: string; name: string; n: number; part_of: string | null };
type Plan = { size: number; per_company: number; done: number; jobs: number; batches: Batch[]; left_out?: { why: string; n: number }[]; place?: string | null; places?: Place[] };

const SIZES = [5, 10, 15, 20, 30];

/** Every found job, best chance first, cut into batches. One batch is applied to at a time. */
export default function Batches({ onStarted }: { onStarted: () => void }) {
  const toast = useToast();
  const [size, setSize] = useState(0);
  const [perCompany, setPerCompany] = useState(0);
  // one country (or one part of it, such as Scotland) at a time, or every country together
  const [place, setPlace] = useState("");
  const { data, error, reload } = useApi<Plan>(`/batches?size=${size}&per_company=${perCompany}&place=${encodeURIComponent(place)}`, 60000);
  const { data: runState } = useRun(8000);
  const [open, setOpen] = useState<number | null>(null);
  const [all, setAll] = useState(false);
  const [busy, setBusy] = useState(false);
  const [consent, setConsent] = useState(false);
  const { hash } = useLocation();
  // "Apply to the next batch" links here as /jobs#batches; the router does not scroll to a
  // hash, and the batches arrive after the page, so the button seemed to do nothing
  useEffect(() => {
    if (hash === "#batches" && data) document.getElementById("batches")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [hash, !!data]); // eslint-disable-line

  if (!data) return error
    ? <div className="mb-9"><LoadError title="Visaly could not load your batches" error={error} onRetry={reload} /></div>
    : <div className="card mb-9 h-40 animate-pulse motion-reduce:animate-none" role="status" aria-label="Loading your batches" />;
  if (!data.batches.length) return (
    <section id="batches" className="card mb-9 scroll-mt-6 p-5 text-sm">
      <h2 className="text-base font-semibold">No batch to apply to right now{place ? ` in ${data.places?.find((p) => p.code === place)?.name ?? "this country"}` : ""}</h2>
      {place && <button onClick={() => setPlace("")} className="btn btn-ghost mt-2 h-9 px-3">Show every country</button>}
      <p className="mt-1 text-muted">
        Every job found so far has been applied to, is waiting for you, or is not one a CV can honestly be written for.
        New jobs are searched every day; you can also search now from the top of this page.
      </p>
      {!!data.left_out?.length && (
        <ul className="mt-3 space-y-1">{data.left_out.slice(0, 4).map((l) => (
          <li key={l.why} className="flex gap-2"><span className="tabular-nums font-medium">{l.n}</span><span className="text-muted first-letter:uppercase">{l.why}</span></li>))}</ul>
      )}
    </section>
  );

  async function start(batch: Batch) {
    if (runState && !runState.consented) { setConsent(true); return; }
    setBusy(true);
    try {
      await api("/batches/start", { ids: batch.jobs.map((j) => j.id), size: data!.size, per_company: data!.per_company, place });
      toast(`Batch ${batch.number} started`);
      onStarted();
      document.getElementById("progress")?.scrollIntoView({ behavior: "smooth" });
    } catch (e) { toast((e as Error).message, "error"); } finally { setBusy(false); }
  }

  const shown = all ? data.batches : data.batches.slice(0, 4);
  return (
    <section id="batches" className="mb-9 scroll-mt-6">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold tracking-[-0.01em]">{data.jobs.toLocaleString()} jobs in {data.batches.length} {data.batches.length === 1 ? "batch" : "batches"}</h2>
          <p className="text-sm text-muted">Closest to your CV first. Apply to one batch at a time{data.done ? `; ${data.done} ${data.done === 1 ? "batch" : "batches"} done so far` : ""}.</p>
          {!!data.left_out?.length && (
            <p className="mt-1 text-xs text-faint">{data.left_out.reduce((sum, x) => sum + x.n, 0)} jobs left out: {data.left_out.map((x) => `${x.n} where ${x.why}`).join("; ")}.</p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          {(data.places?.length ?? 0) > 0 && (
            <label className="flex items-center gap-2 text-muted">Country
              <select className="input h-9 px-2" value={place} onChange={(e) => setPlace(e.target.value)}>
                <option value="">All countries</option>
                {data.places!.filter((p) => !p.part_of).map((p) => [
                  <option key={p.code} value={p.code}>{flag(p.code)} {p.name} ({p.n})</option>,
                  ...data.places!.filter((r) => r.part_of === p.code).map((r) =>
                    <option key={r.code} value={r.code}>{"\u00a0\u00a0\u00a0"}{r.name} ({r.n})</option>),
                ])}
              </select>
            </label>
          )}
          <label className="flex items-center gap-2 text-muted">Jobs per batch
            <select className="input h-9 w-[72px] px-2" value={data.size} onChange={(e) => setSize(Number(e.target.value))}>
              {[...new Set([...SIZES, data.size])].sort((a, b) => a - b).map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
          <label className="flex items-center gap-2 text-muted">Per company
            <select className="input h-9 w-[64px] px-2" value={data.per_company} onChange={(e) => setPerCompany(Number(e.target.value))}>
              {[1, 2, 3, 5].map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
        </div>
      </div>
      <ol className="space-y-3">
        {shown.map((b, i) => {
          const first = i === 0;
          const needs = b.jobs.length - b.auto;
          return (
            <li key={b.number} className={`card relative overflow-hidden ${first ? "p-5" : "p-4"}`}>
              {first && <BorderBeam size={120} duration={10} />}
              <div className="relative flex flex-wrap items-center gap-x-5 gap-y-3">
                <div className={`grid shrink-0 place-items-center rounded-2xl font-semibold ${first ? "size-14 bg-deep text-lg text-white" : "size-11 bg-teal-900/[.06] text-ink/70"}`} aria-hidden>{b.number}</div>
                <div className="min-w-[220px] flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="font-semibold">Batch {b.number}</h3>
                    <span className="text-sm text-muted">{b.jobs.length} jobs</span>
                    {first && <span className="chip bg-emerald-50 text-emerald-800">Highest priority</span>}
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-ink/75">
                    {b.countries.map((c) => <span key={c.country} title={`${c.name}: ${c.n} jobs`} className="inline-flex items-center gap-1 text-[14px]">{flag(c.country, true)}<span className="tabular-nums">{c.n}</span></span>)}
                  </div>
                  <div className="mt-1 text-xs text-muted">
                    {b.own_roles === b.jobs.length ? "All in your roles" : `${b.own_roles} in your roles, ${b.jobs.length - b.own_roles} open to anyone`}
                    {" · "}{b.auto ? `${b.auto} Visaly can submit itself, ${needs} will likely need your click` : "these forms will likely need your click to submit"}
                  </div>
                </div>
                <button onClick={() => setOpen(open === b.number ? null : b.number)} className="btn btn-ghost h-10" aria-expanded={open === b.number}>
                  {open === b.number ? "Hide jobs" : "See jobs"}<ChevronDown className={`size-4 transition-transform ${open === b.number ? "rotate-180" : ""}`} />
                </button>
                <button onClick={() => start(b)} disabled={busy} className={`btn h-10 ${first ? "btn-primary px-5" : "btn-ghost"}`}><Send className="size-4" />{first ? `Apply to batch ${b.number}` : "Apply to this batch"}</button>
              </div>
              {open === b.number && (
                <ol className="relative mt-4 divide-y divide-line border-t border-line">
                  {b.jobs.map((j, n) => (
                    <li key={j.id} className="flex items-center gap-3 py-2 text-[13px]">
                      <span className="w-5 shrink-0 text-right tabular-nums text-faint">{n + 1}</span>
                      <span aria-hidden>{flag(j.country)}</span>
                      <span className="min-w-0 flex-1 truncate"><b className="font-medium">{j.company}</b> <span className="text-muted">· {j.title}</span></span>
                      {j.lane === "program" && <span className="chip bg-emerald-50 text-emerald-700">Program</span>}
                      {j.close === 2 && <span className="chip bg-teal-50 text-teal-800">Your role</span>}
                      {!!j.matched && <span className="hidden shrink-0 text-xs text-faint md:inline" title="Achievements on your CV that support what this ad asks for">{j.matched} CV matches</span>}
                      <span className="hidden shrink-0 text-xs text-faint sm:inline">{j.sendable ? "Submits itself" : "Your click"}</span>
                    </li>
                  ))}
                </ol>
              )}
            </li>
          );
        })}
      </ol>
      {data.batches.length > 4 && (
        <button onClick={() => setAll((a) => !a)} className="mt-3 text-sm font-semibold text-teal-700 hover:underline">{all ? "Show fewer" : `Show all ${data.batches.length} batches`}</button>
      )}
      {consent && runState && <StartRun status={runState} onClose={() => setConsent(false)} />}
    </section>
  );
}
