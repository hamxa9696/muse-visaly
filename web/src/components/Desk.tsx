import {
  Check, CheckCheck, CircleSlash, Clock, Copy, ExternalLink, FolderOpen, FileText, HelpCircle, KeyRound, ListChecks, Loader2, Mail,
  MousePointerClick, Pause, Play, RotateCw, SearchCheck, ShieldAlert,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ago, api, useApi } from "../api";
import { Empty, LoadError, Spinner, flag, folderApp, onWindows, statusLabel, useToast } from "./ui";

type Tone = "teal" | "amber" | "green" | "grey";
type Code = "working" | "queued" | "answer" | "signin" | "robot" | "submit" | "email" | "confirm" | "sent" | "sent_you" | "skipped";
type Doc = { file: string; name: string };
type Base = { app_id: string | null; vacancy_id?: string | null; company: string; title: string; country?: string | null; url?: string | null; documents: Doc[]; code: Code };
type NowRow = Base & { task_id: string | null; step: string; progress: string | null; since: string | null };
type Action = "answer" | "open" | "retry" | "mail" | "sent" | "own" | "files";
export type AppStatus = {
  state: string; headline: string; detail: string; tone: string; needs_you: boolean;
  actions: string[]; parked_count: number; host: string; progress: string;
  parked: { key: string; label: string; count: number; labels: string[]; more: number }[];
  ai: { label: string; source: string }[];
};
export type TrustItem = { label: string; value: string; provenance: string; provenance_words: string; flags: string[] };
export type NeedsYouItem = {
  label: string; kind: "yesno" | "choice" | "text" | "date" | "number" | "confirm-only";
  options: string[]; answerable: boolean; sensitive: string; why: string;
};
export type TrustCheck = {
  ready: boolean; headline: string; detail: string; blockers: string[]; warnings: string[];
  needs_you?: NeedsYouItem[];
  groups: { key: string; label: string; count: number; collapsed: boolean; items: TrustItem[] }[];
  counts: { answers: number; check_first: number; ai: number; best_guess: number; changed_since_review: number };
  duplicates: { kind: string; level: string; words: string }[];
  attachments: { kind: string; label: string; attached: boolean | null; name: string; version: string; date: string }[];
  declarations: { label: string; ticked: boolean; ticked_by_candidate: boolean }[];
  fingerprint: string;
};
type NeedRow = Base & {
  trust?: TrustCheck;
  headline: string; todo: string; actions: Action[]; questions: string[]; at: string | null;
  status?: AppStatus;
  tab: { state: string; filled: number; missing: string[]; note: string; home?: string | null } | null;
  answers: { label: string; value: string; source?: string; ai?: boolean }[];
};
type SentRow = Base & { at: string; status: string; proof: string | null; can_take_back: boolean };
type SkippedRow = Base & { reason: string };
export type DeskView = {
  codes: Record<Code, { label: string; tone: Tone }>;
  steps: { id: string; label: string }[];
  run: { batch: number | null; status: string; started_at: string | null; sent: number } | null;
  now: NowRow[]; needs_you: NeedRow[]; later: { app_id: string; company: string }[]; sent: SentRow[]; skipped: SkippedRow[];
  log: { at: string; text: string; level: string }[];
  counts: { working: number; needs_you: number; sent: number; skipped: number };
  declines?: { code: string; label: string }[];
};

export const useDesk = (every = 2000) => useApi<DeskView>("/desk", every);

const TONE: Record<Tone, { chip: string; dot: string; edge: string }> = {
  teal: { chip: "bg-teal-500/10 text-teal-800 ring-teal-600/20", dot: "bg-teal-500", edge: "before:bg-teal-500" },
  amber: { chip: "bg-amber-400/20 text-amber-900 ring-amber-500/30", dot: "bg-amber-500", edge: "before:bg-amber-400" },
  green: { chip: "bg-emerald-500/10 text-emerald-800 ring-emerald-600/20", dot: "bg-emerald-500", edge: "before:bg-emerald-500" },
  grey: { chip: "bg-slate-500/10 text-slate-600 ring-slate-500/15", dot: "bg-slate-400", edge: "before:bg-slate-300" },
};
const ICON: Record<Code, typeof Check> = {
  working: Loader2, queued: Clock, answer: HelpCircle, signin: KeyRound, robot: ShieldAlert, submit: MousePointerClick,
  email: Mail, confirm: SearchCheck, sent: Check, sent_you: CheckCheck, skipped: CircleSlash,
};

/** A <details> whose starting state is set once, on mount: polling
 *  re-renders must never snap it open or shut under the person. */
function OnceDetails({ startOpen, className, children }:
  { startOpen: boolean; className?: string; children: React.ReactNode }) {
  const ref = useRef<HTMLDetailsElement>(null);
  useEffect(() => { if (ref.current) ref.current.open = startOpen; }, []); // eslint-disable-line
  return <details ref={ref} className={className}>{children}</details>;
}

/** The status code of a row: one colour and one short label, the same everywhere. */
function CodeChip({ code, view }: { code: Code; view: DeskView }) {
  const { label, tone } = view.codes[code];
  const Icon = ICON[code];
  return (
    <span className={`inline-flex h-6 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-[11.5px] font-semibold ring-1 ring-inset ${TONE[tone].chip}`}>
      <Icon className={`size-3.5 ${code === "working" ? "animate-spin" : ""}`} />{label}
    </span>
  );
}

const who = (r: Base) => <>{r.country ? <span aria-hidden className="mr-1.5">{flag(r.country)}</span> : null}<span className="font-semibold">{r.company}</span>{r.company && r.title ? <span className="text-ink/70"> · {r.title}</span> : r.title}</>;

function Band({ id, tone, title, count, hint, children }: { id: string; tone: Tone; title: string; count: number; hint: string; children: React.ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="scroll-mt-6">
      <div className="mb-3 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h3 id={`${id}-title`} className="flex items-center gap-2.5 text-[17px] font-semibold tracking-[-0.01em]">
          <span className={`size-2.5 rounded-full ${TONE[tone].dot}`} />{title}
          <span className="text-[15px] font-normal tabular-nums text-muted">{count}</span>
        </h3>
        <p className="text-[13px] text-muted">{hint}</p>
      </div>
      {children}
    </section>
  );
}

/** The four steps of one application, with the one in hand lit. */
function Steps({ view, row }: { view: DeskView; row: NowRow }) {
  const pressing = /pressing submit/i.test(row.progress ?? "");
  const at = pressing ? 3 : Math.max(0, view.steps.findIndex((s) => s.id === row.step));
  return (
    <ol className="flex flex-wrap items-center gap-x-1.5 gap-y-2 text-[12.5px]" aria-label="Steps of this application">
      {view.steps.map((s, i) => (
        <li key={s.id} className="flex items-center gap-1.5" aria-current={i === at ? "step" : undefined}>
          {i > 0 && <span className={`h-px w-5 ${i <= at ? "bg-teal-500/70" : "bg-teal-900/15"}`} />}
          <span className={`grid size-5 place-items-center rounded-full text-[10.5px] font-semibold ${i < at ? "bg-emerald-700 text-white" : i === at ? "bg-deep text-white" : "bg-teal-900/[.07] text-muted"}`}>
            {i < at ? <Check className="size-3" strokeWidth={3} /> : i + 1}
          </span>
          <span className={i === at ? "font-semibold text-ink" : i < at ? "text-ink/70" : "text-muted"}>{s.label}</span>
        </li>
      ))}
    </ol>
  );
}

function Docs({ row }: { row: Base }) {
  const docs = row.documents.filter((d) => d.file.endsWith(".pdf"));
  const answers = row.documents.some((d) => d.file === "answers.json");
  if (!row.app_id) return null;
  return (
    <span className="flex flex-wrap items-center gap-x-3.5 gap-y-1 text-xs">
      {docs.map((d) => <a key={d.file} href={`/api/files/${row.app_id}/${d.file}`} target="_blank" rel="noreferrer" className="flex items-center gap-1 font-medium text-teal-700 hover:underline"><FileText className="size-3.5" />{d.name}</a>)}
      {answers && <Link to={`/applications/${row.app_id}`} className="flex items-center gap-1 font-medium text-teal-700 hover:underline"><ListChecks className="size-3.5" />Answers</Link>}
      {row.url && <a href={row.url} target="_blank" rel="noreferrer" className="flex items-center gap-1 text-muted hover:text-ink"><ExternalLink className="size-3.5" />Posting</a>}
    </span>
  );
}


/** Answer one parked question right here (Bit 68): Yes/No buttons, the
 *  form's own options, or a typed value. Sensitive answers take one
 *  explicit Save tap after choosing. Declarations, signatures and
 *  assessments never get a control — only the candidate, on the form. */
function AnswerControl({ item, appId, reload }: { item: NeedsYouItem; appId: string | null; reload: () => void }) {
  const toast = useToast();
  const [picked, setPicked] = useState("");
  const [typed, setTyped] = useState("");
  const [saving, setSaving] = useState(false);
  const save = async (value: string) => {
    if (!value.trim() || saving || !appId) return;
    setSaving(true);
    try {
      const r = await api<{ saved: { banked: boolean }[] }>(
        `/applications/${appId}/answer-inline`, { answers: { [item.label]: value } });
      toast(r.saved.some((x) => x.banked)
        ? "Saved. Visaly puts it in the form and will not ask again."
        : "Saved for this application. Visaly puts it in the form.");
      reload();
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setSaving(false); }
  };
  if (!item.answerable) return null;
  if (item.kind === "yesno" || item.kind === "choice") {
    return (
      <span className="mt-2 flex flex-wrap items-center gap-2">
        {item.options.map((o) => (
          <button key={o} disabled={saving} aria-pressed={picked === o}
            onClick={() => { setPicked(o); if (!item.sensitive) void save(o); }}
            className={`btn h-9 px-4 ${picked === o ? "btn-primary" : "btn-ghost"}`}>{o}</button>
        ))}
        {item.sensitive && picked && (
          <button disabled={saving} onClick={() => void save(picked)} className="btn btn-primary h-9 px-4">
            {saving ? <Loader2 className="size-4 animate-spin" /> : null}Save my answer</button>
        )}
        {item.sensitive && <span className="text-[12px] text-muted">Your answer, saved for this application.</span>}
      </span>
    );
  }
  return (
    <span className="mt-2 flex flex-wrap items-center gap-2">
      <input type={item.kind === "date" ? "date" : item.kind === "number" ? "number" : "text"}
        value={typed} onChange={(e) => setTyped(e.target.value)}
        aria-label={`Your answer to ${item.label}`} placeholder="Your answer"
        className="input h-10 min-w-52 flex-1" />
      <button disabled={saving || !typed.trim()} onClick={() => void save(typed)}
        className="btn btn-primary h-10 px-4">
        {saving ? <Loader2 className="size-4 animate-spin" /> : null}Save my answer</button>
    </span>
  );
}

/** Bit 18: the pre-submit trust check. Information only — Visaly never
    submits from here. Groups collapse with true counts; the verdict is
    announced once per change (keyed by its fingerprint). */
function TrustCheck({ row, reload }: { row: NeedRow; reload: () => void }) {
  const toast = useToast();
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const trust = row.trust;
  if (!trust || (!trust.counts.answers && !trust.blockers.length)) return null;
  const needsYou = trust.needs_you ?? [];
  const answeredHere = new Set(needsYou.map((i) => i.label.toLowerCase()));
  // Blockers already shown as answer-here cards or declaration lines
  // never repeat as error text underneath them.
  const otherBlockers = [...new Set(trust.blockers)].filter((b) =>
    ![...answeredHere].some((label) => b.toLowerCase().startsWith(label))
    && !/only you can tick|check this declaration/i.test(b));
  const warnings = [...new Set(trust.warnings)];
  const saveExport = async () => {
    if (saving) return;
    setSaving(true);
    try {
      const r = await api<{ export: string }>(`/applications/${row.app_id}/trust-check`);
      const url = URL.createObjectURL(new Blob([r.export], { type: "text/markdown" }));
      const a = document.createElement("a");
      a.href = url; a.download = "pre-submit-check.md"; a.click();
      URL.revokeObjectURL(url);
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setSaving(false); }
  };
  return (
    <section aria-label="Pre-submit check" className="mt-4 border-t border-line pt-3">
      <div key={trust.fingerprint}>
        <p className={`text-[13.5px] font-semibold ${trust.ready ? "text-emerald-800" : "text-amber-900"}`}>
          {trust.headline}
        </p>
        <p className="mt-0.5 max-w-[70ch] text-[13px] leading-relaxed text-ink/75">{trust.detail}</p>
      </div>
      {needsYou.length > 0 && (
        <div className="mt-3 space-y-2">
          <p className="text-[13px] font-semibold text-ink">Answer here ({needsYou.length})</p>
          {needsYou.map((item) => (
            <div key={item.label} className="rounded-2xl bg-amber-50/70 px-4 py-3 ring-1 ring-inset ring-amber-500/15">
              <p className="text-[13.5px] font-medium leading-snug text-ink">{item.label}</p>
              <p className="mt-0.5 text-[12.5px] text-ink/65">{item.why}</p>
              <AnswerControl item={item} appId={row.app_id} reload={reload} />
            </div>
          ))}
        </div>
      )}
      {otherBlockers.length > 0 && (
        <ul className="mt-3 space-y-1">
          {otherBlockers.slice(0, 3).map((b) => (
            <li key={b} className="flex gap-1.5 text-[12.5px] leading-snug text-amber-900">
              <ShieldAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />{b}
            </li>))}
          {otherBlockers.length > 3 && <li className="text-[12px] text-muted">+{otherBlockers.length - 3} more in the check below</li>}
        </ul>
      )}
      {warnings.length > 0 && (
        <ul className="mt-2 space-y-1">
          {warnings.slice(0, 3).map((w) => (
            <li key={w} className="flex gap-1.5 text-[12.5px] text-amber-900">
              <ShieldAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />{w}
            </li>))}
          {warnings.length > 3 && <li className="text-[12px] text-muted">+{warnings.length - 3} more warnings in the check below</li>}
        </ul>
      )}
      {trust.attachments.length > 0 && (
        <p className="mt-2 text-[12.5px] text-ink/75">
          {trust.attachments.map((a) => `${a.label}: ${a.attached ? "attached" : a.attached === false ? "not attached" : "written for this application"}${a.name ? ` (${a.name}${a.version ? `, ${a.version}` : ""}${a.date ? `, ${a.date}` : ""})` : ""}`).join(" · ")}
        </p>
      )}
      {trust.declarations.length > 0 && (
        <ul className="mt-2 space-y-1 text-[12.5px] text-ink/75">
          {[...new Map(trust.declarations.map((d) => [d.label, d])).values()].map((d) => (
            <li key={d.label}>Declaration — only you can tick it: {d.ticked_by_candidate ? "ticked by you" : d.ticked ? "ticked — check who ticked it" : "not ticked"}<details className="inline"><summary className="ml-1 inline cursor-pointer text-teal-700">Read it</summary><span className="block pt-1">{d.label}</span></details></li>))}
        </ul>
      )}
      {trust.groups.map((g) => (
        <OnceDetails key={g.key} className="group mt-2" startOpen={!g.collapsed && g.key === "check-first"}>
          <summary className="cursor-pointer list-none text-[12.5px] font-semibold text-ink/80 focus-visible:outline-2 focus-visible:outline-teal-700">
            {g.label} ({g.count})<span className="ml-2 font-normal text-teal-700 group-open:hidden">Show</span>
          </summary>
          <ul className="mt-1.5 divide-y divide-line">
            {g.items.map((item) => (
              <li key={item.label} className="flex items-start gap-3 py-2">
                <div className="min-w-0 flex-1">
                  <div className="text-xs text-muted">
                    {item.label}
                    <span className="ml-2 font-medium text-teal-800">{item.provenance_words}</span>
                    {item.flags.includes("changed-since-review") && <span className="ml-2 font-semibold text-amber-900">Changed since the review page was checked</span>}
                    {item.flags.includes("check-this") && <span className="ml-2 font-semibold text-amber-900">Check this</span>}
                  </div>
                  {editing === item.label ? (
                    <span className="mt-1.5 flex flex-wrap items-start gap-2">
                      <textarea rows={2} value={draft} autoFocus onChange={(e) => setDraft(e.target.value)}
                        aria-label={`Edit your answer to ${item.label}`} className="input min-h-[44px] min-w-56 flex-1" />
                      <button className="btn btn-primary h-9 px-3" onClick={async () => {
                        try {
                          await api(`/applications/${row.app_id}/answer-inline`, { answers: { [item.label]: draft } });
                          toast("Your answer now stands. The check above has been updated.");
                          setEditing(null); reload();
                        } catch (e) { toast((e as Error).message, "error"); }
                      }}>Save my answer</button>
                      <button className="btn btn-ghost h-9 px-3" onClick={() => setEditing(null)}>Cancel</button>
                    </span>
                  ) : (
                    <div className="mt-0.5 whitespace-pre-wrap break-words text-[13.5px] text-ink">{item.value}</div>
                  )}
                </div>
                <button onClick={() => { setEditing(item.label); setDraft(item.value); }}
                  className="btn btn-ghost h-8 shrink-0 px-2.5 text-xs" aria-label={`Edit the answer to ${item.label}`}>Edit</button>
              </li>))}
          </ul>
        </OnceDetails>
      ))}
      <button onClick={saveExport} className="mt-3 h-9 rounded-xl px-2.5 text-[13px] font-medium text-teal-700 hover:underline">
        Keep a copy of this check (.md)
      </button>
    </section>
  );
}

/** One application that waits for the candidate: the code, what to do in one sentence, one main button. */
function NeedCard({ row, view, reload }: { row: NeedRow; view: DeskView; reload: () => void }) {
  const toast = useToast();
  const [busy, setBusy] = useState<Action | null>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [copied, setCopied] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const filling = !!row.tab && ["opening", "filling", "queued"].includes(row.tab.state);
  const act = async (a: Action) => {
    if (busy) return;
    setBusy(a);
    try {
      if (a === "retry") { await api(`/queue/${row.app_id}/retry`, {}); toast("Visaly is sending it again. Watch it under Working on now."); }
      if (a === "sent") { await api(`/applications/${row.app_id}/outcome`, { status: "submitted" }); toast("Marked as sent."); }
      if (a === "mail") { await api("/run/mail", { app_id: row.app_id }); toast(onWindows() ? "The email is ready in your mailbox. Read it and press Send." : "The email is open in your mail app. Read it and press Send."); }
      // A1: "open" and "own" are the same filled-form opening; both must work.
      if (a === "open" || a === "own") { await api(`/handoff/${row.app_id}/fill`, {}); toast("Visaly is opening the form in your Chrome and filling it in. It takes under a minute."); }
      if (a === "files") { await api(`/applications/${row.app_id}/reveal`, {}); toast("Your CV and cover letter are showing in their folder. Drag the CV onto the form."); }
      if (a === "answer") {
        const r = await api<{ saved: { banked: boolean; reason: string }[] }>(
          `/applications/${row.app_id}/answer-inline`, { answers });
        toast(r.saved.some((x) => !x.banked)
          ? "Answers saved for this application. Open the form: Visaly fills them in."
          : "Answers saved. Open the form: Visaly fills them in and will not ask again.");
      }
      reload();
    } catch (e) { toast((e as Error).message, "error"); } finally { setBusy(null); }
  };
  const label: Record<Action, string> = {
    answer: "Save answers", mail: onWindows() ? "Open the email" : "Open in your mail app", own: row.tab?.state === "ready" ? "Open the filled form again" : "Open the filled form", files: `Show my CV in ${folderApp()}`,
    open: filling ? "Filling the form…" : row.tab ? "Go to the filled form" : "Open the filled form",
    retry: row.code === "confirm" ? "No, send it again" : "Let Visaly try again",
    sent: row.code === "confirm" ? "Yes, it was sent" : "I already sent it",
  };
  const answered = row.questions.some((q) => answers[q]?.trim());
  // only actions this page knows how to draw: a button never shows without its label
  const unique = [...new Set(row.actions.filter((a) => a in label))]
    .filter((a, _i, all) => !(a === "open" && all.includes("own")));
  const [first, ...rest] = unique;
  return (
    <li className={`card relative overflow-hidden p-5 pl-6 before:absolute before:inset-y-0 before:left-0 before:w-1 ${TONE.amber.edge}`}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <CodeChip code={row.code} view={view} />
        <div className="min-w-0 flex-1 truncate text-[14.5px]">{who(row)}</div>
        {row.at && <span className="text-xs text-faint">{ago(row.at)}</span>}
      </div>
      <h4 className="mt-3 text-[16px] font-semibold">{row.headline}</h4>
      <p className="mt-1 max-w-[70ch] text-[13.5px] leading-relaxed text-ink/75">{row.todo}</p>
      {row.status && (
        <div className="mt-3 border-t border-line pt-3">
          <p className="text-[13px] leading-relaxed text-ink/80">
            <span className="font-semibold">{row.status.headline}.</span> {row.status.detail}
          </p>
          {row.status.parked.length > 0 && (
            <OnceDetails className="group mt-2" startOpen={row.status.parked_count <= 5}>
              <summary className="cursor-pointer list-none text-[12.5px] font-semibold text-amber-800">
                Left for you ({row.status.parked_count})
                <span className="ml-2 font-normal text-teal-700 group-open:hidden">Show grouped reasons</span>
              </summary>
              <ul className="mt-1.5 space-y-1.5">
                {row.status.parked.map((g) => (
                  <li key={g.key} className="text-[12.5px] text-ink/75">
                    <span className="font-medium text-ink">{g.label} ({g.count}):</span>{" "}
                    {g.labels.join("; ")}{g.more ? `; and ${g.more} more` : ""}
                  </li>
                ))}
              </ul>
            </OnceDetails>
          )}
        </div>
      )}
      {row.tab && !filling && (row.tab.filled > 0 || row.tab.note) && (
        <p className="mt-2 max-w-[70ch] text-[13px] text-ink/75">
          {row.tab.filled > 0 ? (row.actions.includes("own")
            ? `In ${row.tab.home === "extension" ? "your Chrome" : "Visaly's browser"}, Visaly filled in ${row.tab.filled} fields${row.actions.includes("files") ? "" : " and attached your CV"}. Closed that tab? Open it again below.`
            : `In the open form, ${row.tab.filled} fields are filled in.`) : row.tab.note}
          {row.tab.missing.length > 0 && <> Left for you there: <span className="font-medium text-ink">{row.tab.missing.slice(0, 3).map((m) => m.replace(/^\*/, "")).join("; ")}{row.tab.missing.length > 3 ? ` and ${row.tab.missing.length - 3} more` : ""}</span>.</>}
        </p>
      )}
      {row.code === "answer" && row.questions.length > 0 && (
        <div className="mt-4 space-y-3">
          {row.questions.map((q) => {
            const clean = q.replace(/^\*|\*\s*$/g, "").trim();
            const yesNo = /^(are|do|does|did|have|has|will|would|can|could|is|was|were)\b.*\?$/i.test(clean)
              || /work authori|authori[sz]ed to work|right to work|sponsor|visa|work permit/i.test(clean);
            return yesNo ? (
              <div key={q}>
                <span className="mb-1.5 block text-[13px] font-medium">{clean}</span>
                <AnswerControl appId={row.app_id} reload={reload}
                  item={{ label: clean, kind: "yesno", options: ["Yes", "No"], answerable: true,
                          sensitive: /work authori|sponsor|visa|permit/i.test(clean) ? "about work authorisation" : "",
                          why: "" }} />
              </div>
            ) : (
              <label key={q} className="block">
                <span className="mb-1.5 block text-[13px] font-medium">{clean}</span>
                <textarea rows={2} value={answers[q] ?? ""} onChange={(e) => setAnswers({ ...answers, [q]: e.target.value })} placeholder="Your answer" className="input min-h-[44px] w-full" />
              </label>
            );
          })}
        </div>
      )}
      {row.answers.length > 0 && (
        <details className="group mt-4 rounded-2xl bg-teal-900/[.035] px-4 py-3">
          <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-2 text-[13px] font-semibold">
            <ListChecks className="size-4 text-teal-700" />{row.answers.length} {row.answers.length === 1 ? "answer" : "answers"} worked out
            <span className="font-normal text-teal-700 group-open:hidden">Show them</span>
            <span className="hidden font-normal text-muted group-open:inline">Visaly writes these into the form for you. Copy is here if you want to paste one yourself.</span>
          </summary>
          <ul className="mt-2.5 divide-y divide-line">
            {row.answers.map((a) => (
              <li key={a.label} className="flex items-start gap-3 py-2">
                <div className="min-w-0 flex-1">
                  <div className="truncate text-xs text-muted" title={a.label}>
                    {a.label}
                    {a.ai && <span className="ml-2 rounded-full bg-sky-500/10 px-2 py-0.5 text-[11px] font-semibold text-sky-800 ring-1 ring-inset ring-sky-600/20">Written by the AI — check it</span>}
                    {a.source === "candidate" && <span className="ml-2 text-[11px] font-medium text-teal-700">Your answer</span>}
                  </div>
                  {editing === a.label ? (
                    <span className="mt-1.5 flex flex-wrap items-start gap-2">
                      <textarea rows={2} value={draft} onChange={(e) => setDraft(e.target.value)}
                        aria-label={`Edit your answer to ${a.label}`} className="input min-h-[44px] min-w-56 flex-1" />
                      <button className="btn btn-primary h-9 px-3" onClick={async () => {
                        try {
                          await api(`/applications/${row.app_id}/answer-inline`,
                            { answers: { [a.label]: draft } });
                          toast(draft.trim() ? "Your answer now stands. Visaly puts it in the form."
                            : "Answer cleared: that question is left for you again.");
                          setEditing(null); reload();
                        } catch (e) { toast((e as Error).message, "error"); }
                      }}>Save my answer</button>
                      <button className="btn btn-ghost h-9 px-3" onClick={() => setEditing(null)}>Cancel</button>
                    </span>
                  ) : (
                    <div className="mt-0.5 whitespace-pre-wrap break-words text-[13.5px] text-ink">{a.value}</div>
                  )}
                </div>
                <button onClick={() => { setEditing(a.label); setDraft(a.value); }} className="btn btn-ghost h-8 shrink-0 px-2.5 text-xs" aria-label={`Edit the answer to ${a.label}`}>Edit</button>
                <button onClick={async () => {
                  try { await navigator.clipboard.writeText(a.value); setCopied(a.label); }
                  catch { toast("Copy did not work. Select the answer and copy it yourself.", "error"); }
                }} className="btn btn-ghost h-8 shrink-0 px-2.5 text-xs" aria-label={`Copy the answer to ${a.label}`}>
                  {copied === a.label ? <Check className="size-3.5 text-emerald-600" /> : <Copy className="size-3.5" />}{copied === a.label ? "Copied" : "Copy"}
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
      <TrustCheck row={row} reload={reload} />
      {first === "answer" && !answered && (
        <p id={`save-why-${row.app_id}`} className="mt-3 text-[13px] font-medium text-amber-800">
          Write an answer above, then Save answers lights up.</p>)}
      <div className="mt-4 flex flex-wrap items-center gap-2.5">
        {first && <button onClick={() => act(first)} disabled={!!busy || (first === "open" && filling) || (first === "answer" && !answered)}
          aria-describedby={first === "answer" && !answered ? `save-why-${row.app_id}` : undefined}
          className="btn btn-primary h-10 px-4">
          {busy === first || (first === "open" && filling) ? <Loader2 className="size-4 animate-spin" /> : first === "retry" ? <RotateCw className="size-4" /> : first === "sent" ? <Check className="size-4" /> : <ExternalLink className="size-4" />}{label[first]}
        </button>}
        {rest.map((a) => (
          <button key={a} onClick={() => act(a)} disabled={!!busy || (a === "open" && filling)} className="btn btn-ghost h-10 px-3.5">
            {busy === a ? <Loader2 className="size-4 animate-spin" /> : a === "files" ? <FolderOpen className="size-4" /> : null}{label[a]}
          </button>
        ))}
        {row.code !== "confirm" && !unique.includes("sent") && <button onClick={() => act("sent")} disabled={!!busy} className="h-10 rounded-xl px-2.5 text-[13px] font-medium text-muted hover:text-ink">I already sent it</button>}
        <button disabled={!!busy} className="h-10 rounded-xl px-2.5 text-[13px] font-medium text-muted hover:text-ink"
          onClick={async () => {
            try { await api(`/applications/${row.app_id}/dismiss`, {}); toast("Set aside. A new run can bring it back."); reload(); }
            catch (e) { toast((e as Error).message, "error"); }
          }}>Set aside</button>
        {(view.declines?.length ?? 0) > 0 && (
          <select value="" disabled={!!busy} aria-label={`Decline ${row.company}, ${row.title}`}
            onChange={async (e) => {
              const reason = e.target.value;
              e.target.value = "";
              if (!reason) return;
              const labelText = view.declines!.find((d) => d.code === reason)?.label;
              if (!window.confirm(`Decline ${row.company} — ${row.title}? Reason: ${labelText}. Visaly will not send it.`)) return;
              try {
                await api(`/applications/${row.app_id}/decline`, { reason });
                toast(`Declined: ${view.declines!.find((d) => d.code === reason)?.label}. Visaly will not send it.`);
                reload();
              } catch (err) { toast((err as Error).message, "error"); }
            }}
            className="h-10 rounded-xl border border-line bg-transparent px-2.5 text-[13px] font-medium text-muted hover:text-ink">
            <option value="">Decline this job…</option>
            {view.declines!.map((d) => <option key={d.code} value={d.code}>{d.label}</option>)}
          </select>
        )}
        {row.status?.host && (
          <button disabled={!!busy} className="h-10 rounded-xl px-2.5 text-[13px] font-medium text-muted hover:text-ink"
            onClick={async () => {
              try {
                await api("/settings/structure/forget", { host: row.status!.host });
                toast(`Visaly has forgotten what it learned about ${row.status!.host}. Your answers are untouched.`);
              } catch (e) { toast((e as Error).message, "error"); }
            }}>Forget what Visaly learned about this site</button>
        )}
        <span className="ml-auto"><Docs row={row} /></span>
      </div>
    </li>
  );
}

/** The Application desk: what Visaly is doing now, what waits for you, what was sent. */
export default function Desk() {
  const { data: view, error, reload } = useDesk(2000);
  const toast = useToast();
  const [allSent, setAllSent] = useState(false);
  if (!view) return error
    ? <LoadError title="Visaly could not load your applications" error={error} onRetry={reload} />
    : <div className="grid h-64 place-items-center"><Spinner className="size-5" label="Loading your applications" /></div>;
  const { now, needs_you: needs, sent, skipped, run, counts } = view;
  if (!run && !now.length && !needs.length && !sent.length) {
    return <Empty title="Nothing is being applied to yet"
      action={<Link to="/jobs" className="btn btn-primary">Find jobs and pick a batch</Link>}>
      Pick a batch under Find jobs and press Apply. Each application then shows here, step by step.</Empty>;
  }
  const control = async (path: string) => { try { await api(path, {}); reload(); } catch (e) { toast((e as Error).message, "error"); reload(); } };
  const takeBack = async (row: SentRow) => {
    try { await api(`/applications/${row.app_id}/not-sent`, {}); toast(`${row.company} is back under Needs you.`); reload(); }
    catch (e) { toast((e as Error).message, "error"); }
  };
  const [current, ...queued] = now;
  const title = run?.batch ? `Batch ${run.batch}` : "Your applications";
  const state = now.length ? `Visaly is working on ${now.length === 1 ? "one application" : `${now.length} applications`}.`
    : needs.length ? `Nothing is running. ${needs.length === 1 ? "One application waits" : `${needs.length} applications wait`} for you.`
    : "Nothing is running and nothing waits for you.";
  const legend: [Tone, string, number, string][] = [
    ["teal", "Working", counts.working, "#now"], ["amber", "Needs you", counts.needs_you, "#needs"],
    ["green", "Sent", counts.sent, "#sent"], ["grey", "Skipped", counts.skipped, "#skipped"],
  ];
  const shown = allSent ? sent : sent.slice(0, 6);
  return (
    <div className="space-y-10">
      {error && (
        <p role="alert" className="-mb-4 rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-900 ring-1 ring-inset ring-amber-200">
          Visaly could not refresh just now, so this may be out of date.{" "}
          <button type="button" className="font-semibold underline" onClick={reload}>Try again</button>
        </p>)}
      <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
        <div>
          <h2 className="text-lg font-semibold tracking-[-0.01em]">{title}</h2>
          <p className="text-sm text-muted" aria-live="polite">{state}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <nav aria-label="Status codes" className="flex flex-wrap gap-1.5">
            {legend.map(([tone, label, count, href]) => (
              <a key={label} href={href} className={`inline-flex h-8 items-center gap-2 rounded-full px-3 text-[12.5px] font-semibold ring-1 ring-inset transition hover:brightness-95 ${TONE[tone].chip}`}>
                <span className={`size-2 rounded-full ${TONE[tone].dot}`} />{label}<span className="tabular-nums">{count}</span>
              </a>
            ))}
          </nav>
          {run?.status === "running" ? <button className="btn btn-ghost h-9" onClick={() => control("/run/stop")}><Pause className="size-4" />Stop</button>
            : run?.status === "waiting" || run?.status === "stopped" ? <button className="btn btn-ghost h-9" onClick={() => control("/run/resume")}><Play className="size-4" />Resume</button> : null}
        </div>
      </header>

      <Band id="now" tone="teal" title="Working on now" count={now.length} hint="What Visaly is doing at this moment. Nothing here needs you.">
        {!current ? (
          <div className="card flex items-center gap-3 px-5 py-4 text-sm text-muted">
            <span className="size-2 rounded-full bg-teal-900/20" />
            Nothing is running right now.{needs.length === 0 && <> <Link to="/jobs" className="font-semibold text-teal-700 hover:underline">Pick the next batch</Link></>}
          </div>
        ) : (
          <div className="space-y-2.5">
            <article className={`card relative overflow-hidden p-5 pl-6 before:absolute before:inset-y-0 before:left-0 before:w-1 ${TONE.teal.edge}`}>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                <CodeChip code={current.code} view={view} />
                <div className="min-w-0 flex-1 truncate text-[15px]">{who(current)}</div>
                {current.since && <span className="text-xs text-faint">started {ago(current.since)}</span>}
              </div>
              <div className="mt-4"><Steps view={view} row={current} /></div>
              <p className="mt-3.5 flex items-center gap-2 text-[13.5px] text-ink/80">
                <span className="relative flex size-2"><span className="absolute inset-0 animate-ping rounded-full bg-teal-400 motion-reduce:hidden" /><span className="relative size-2 rounded-full bg-teal-500" /></span>
                {current.progress || "Starting…"}
              </p>
            </article>
            {queued.length > 0 && (
              <ul className="card divide-y divide-line overflow-hidden">
                {queued.map((r, i) => (
                  <li key={(r.task_id ?? r.app_id ?? r.vacancy_id ?? "") + i} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-5 py-3">
                    <CodeChip code={r.code} view={view} />
                    <span className="min-w-0 flex-1 truncate text-sm">{who(r)}</span>
                    <span className="text-xs text-muted">{view.steps.find((s) => s.id === r.step)?.label}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </Band>

      <Band id="needs" tone="amber" title="Needs you" count={needs.length} hint="Each one says what to do and has one main button.">
        {needs.length === 0 ? (
          <div className="card flex items-center gap-3 px-5 py-4 text-sm text-muted"><Check className="size-4 text-emerald-600" />Nothing needs you.</div>
        ) : <>
          <ul className="space-y-3">{needs.map((r) => <NeedCard key={r.app_id} row={r} view={view} reload={reload} />)}</ul>
        </>}
        {view.later.length > 0 && <p className="mt-3 text-[13px] text-muted">{view.later.length} earlier {view.later.length === 1 ? "application" : "applications"} ({[...new Set(view.later.map((l) => l.company))].slice(0, 4).join(", ")}) will be tried again by Visaly in the next run.</p>}
      </Band>

      <Band id="sent" tone="green" title="Submitted" count={sent.length} hint="Confirmed by the employer's own page, or marked sent by you.">
        {sent.length === 0 ? (
          <div className="card px-5 py-4 text-sm text-muted">Nothing has been sent yet.</div>
        ) : (
          <>
            <ul className="card divide-y divide-line overflow-hidden">
              {shown.map((r) => (
                <li key={r.app_id} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-5 py-3.5">
                  <CodeChip code={r.code} view={view} />
                  <Link to={`/applications/${r.app_id}`} className="min-w-0 flex-1 truncate text-sm hover:underline">{who(r)}</Link>
                  {r.status !== "submitted" && <span className="rounded-full bg-sky-500/10 px-2 py-0.5 text-[11.5px] font-semibold text-sky-800">{statusLabel(r.status)}</span>}
                  {r.can_take_back && <button onClick={() => takeBack(r)} className="text-xs font-medium text-muted underline-offset-2 hover:text-ink hover:underline">It didn't go through</button>}
                  <span className="w-20 text-right text-xs text-faint">{ago(r.at)}</span>
                </li>
              ))}
            </ul>
            {sent.length > shown.length && <button onClick={() => setAllSent(true)} className="mt-2 text-[13px] font-semibold text-teal-700 hover:underline">Show all {sent.length}</button>}
          </>
        )}
      </Band>

      <div id="skipped" className="scroll-mt-6 space-y-3">
        {skipped.length > 0 && (
          <details className="group">
            <summary className="flex cursor-pointer list-none items-center gap-2.5 text-sm font-semibold text-ink/70"><span className={`size-2.5 rounded-full ${TONE.grey.dot}`} />Skipped <span className="font-normal tabular-nums text-muted">{skipped.length}</span><span className="font-normal text-teal-700 group-open:hidden">Show why</span></summary>
            <ul className="card mt-3 divide-y divide-line overflow-hidden">
              {skipped.map((r, i) => (
                <li key={(r.app_id ?? r.vacancy_id ?? "") + i} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-3">
                  <CodeChip code="skipped" view={view} />
                  <span className="min-w-0 flex-1 truncate text-sm">{who(r)}</span>
                  <span className="w-full text-[13px] text-muted sm:w-auto">{r.reason}</span>
                </li>
              ))}
            </ul>
          </details>
        )}
        {view.log.length > 0 && (
          <details className="group">
            <summary className="cursor-pointer list-none text-sm font-semibold text-ink/70">Full log of this batch <span className="font-normal text-teal-700 group-open:hidden">Show</span></summary>
            <ol className="card scroll-thin mt-3 max-h-[420px] overflow-y-auto p-2">
              {view.log.map((l, i) => (
                <li key={i} className="flex gap-3 rounded-xl px-3 py-2 text-[13px]">
                  <span className="w-12 shrink-0 pt-px text-[11px] tabular-nums text-faint">{new Date(l.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
                  <span className={`mt-1.5 size-1.5 shrink-0 rounded-full ${l.level === "done" ? "bg-emerald-500" : l.level === "warn" ? "bg-amber-500" : "bg-teal-900/20"}`} />
                  <span className="text-ink/80">{l.text}</span>
                </li>
              ))}
            </ol>
          </details>
        )}
      </div>
    </div>
  );
}
