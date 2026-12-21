import { Check, ChevronDown, CircleAlert, Clock3, FileUp, FolderUp, Loader2, RefreshCw, Sparkles } from "lucide-react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, useApi, type Task } from "../api";
import { Spinner, useToast } from "../components/ui";
import ActionButton from "../components/ActionButton";
import ExtensionInstall from "../components/ExtensionInstall";
import WriterPicker from "../components/WriterPicker";
import { fromDrop, fromInput, send, summary, type Picked } from "../files";

/** First-run setup: the same steps as `ja setup`, for someone who opens Visaly for the first
 * time on a Mac or a Windows PC. Each step is saved as soon as it is done. */

export type SetupStatus = {
  server_build?: string;
  started: boolean; done: boolean; step: string | null; candidate?: string;
  system: "mac" | "windows" | "other"; writers: { codex: boolean; claude: boolean };
  build: { state: "idle" | "running" | "done" | "error"; error: string | null;
    stage?: string | null; elapsed?: number | null; host?: string | null;
    attempt?: number | null; documents?: number | null;
    stage_elapsed?: number | null; heartbeat_age?: number | null;
    stale?: boolean };
  steps?: Record<string, boolean>; answers?: Record<string, any>; consent_text?: string;
  skipped?: boolean; missing?: string[]; knowledge?: "missing" | "unconfirmed" | "confirmed";
  details?: { found: Found; by: string; at?: string };
  salary?: Salary | null;
  fill?: Record<"details" | "salary" | "common", { state: string; error: string | null }>;
  countries?: [string, string][];
  draft?: null | {
    digest: string; name: string; city: string; languages: Record<string, string>; titles: string[];
    roles: { title: string; company: string; start: string; end: string | null; achievements: string[] }[];
    other: string[];
  };
};

export type Found = { city?: string; country?: string; phone?: string; linkedin?: string; nationality?: string;
  languages?: Record<string, string>; role_families?: string[]; notice_period?: string; current_title?: string; years_experience?: number };
export type Salary = { estimates: { country: string; currency: string; low: number; typical: number; high: number }[];
  floor: Record<string, number>; sources: string[]; note: string; by: string; at: string };
const CURRENCY: Record<string, string> = { GB: "GBP", CH: "CHF", CA: "CAD", US: "USD", AU: "AUD", NZ: "NZD", SG: "SGD",
  AE: "AED", SE: "SEK", DK: "DKK", NO: "NOK", PL: "PLN", CZ: "CZK", RO: "RON", JP: "JPY", IN: "INR" };
const currencyOf = (c: string) => CURRENCY[c] ?? "EUR";
const busyJob = (s?: { state: string }) => s?.state === "queued" || s?.state === "running";

// Documents first: after Chrome connects, the person adds their CV and
// documents, then meets the writer who reads them. Name/email live on
// the Documents screen (they make the private folder) and You/Goals
// stay reachable any time without blocking upload.
const STEPS = [
  { key: "documents", label: "Documents" }, { key: "writer", label: "Writer" },
  { key: "profile", label: "Profile" }, { key: "start", label: "You" },
  { key: "answers", label: "Goals" }, { key: "knowledge", label: "What Visaly knows" }, { key: "sending", label: "Sending" },
];
const COUNTRIES: [string, string][] = [["GB", "United Kingdom"], ["IE", "Ireland"], ["NL", "Netherlands"],
  ["DE", "Germany"], ["CH", "Switzerland"], ["FR", "France"], ["IT", "Italy"], ["CA", "Canada"], ["FI", "Finland"],
  ["SE", "Sweden"], ["NO", "Norway"], ["DK", "Denmark"], ["LU", "Luxembourg"], ["PT", "Portugal"],
  ["AE", "United Arab Emirates"], ["SA", "Saudi Arabia"], ["QA", "Qatar"], ["KW", "Kuwait"], ["OM", "Oman"], ["BH", "Bahrain"]];
const LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"];
const FAMILIES: [string, string, string][] = [
  ["project_delivery", "Project delivery and coordination", "Project manager, delivery manager, coordinator, operations"],
  ["business_development_sales", "Business development and sales", "Account executive, business development, customer success"],
];

type Screen = { kind: "setup" } | { kind: "summary" }
  | { kind: "details"; section?: string };

/** Option C (Bit 69): the whole set-up on ONE screen of compact rows.
 * Done steps fold to one line with their proof, the current step
 * expands in place, future steps stay quiet. Tapping any row opens
 * its help inside that row only. Your details (Documents first,
 * name/email inline there) and the Summary stay one tap away, and
 * Chrome finishing still routes straight to Add your CV and documents. */
export default function Setup({ status, reload }: { status: SetupStatus; reload: () => void }) {
  const guide = useApi<Guide>("/setup/checks", 15000);
  const [screen, setScreen] = useState<Screen>({ kind: "setup" });
  const [direction, setDirection] = useState(1);
  const reduce = useReducedMotion();
  const go = (next: Screen, dir = 1) => { setDirection(dir); setScreen(next); };
  const steps = guide.data?.steps ?? [];
  const firstOpen = steps.findIndex((s) => s.state !== "done");
  // null = follow the current step by itself; a key = the row the
  // person tapped open; "none" = they folded everything.
  const [expandedKey, setExpandedKey] = useState<string | null>(null);
  const expanded = expandedKey === "none" ? null
    : expandedKey ?? (firstOpen === -1 ? null : steps[firstOpen]?.key ?? null);
  const jumpToExtension = () => {
    setExpandedKey("extension");
    requestAnimationFrame(() => document
      .getElementById("setup-row-extension")
      ?.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" }));
  };

  // Auto-advance is an offer, not a yank: when Chrome turns Done
  // while the person is on this screen, a banner names the move to
  // Documents, "Stay here" cancels it, and touching anything pauses
  // it too. Only doing nothing moves on. Other steps simply fold
  // and the next row expands in place — nobody is moved anywhere.
  const extensionState = steps.find((s) => s.key === "extension")?.state;
  const wasExtension = useRef<string | undefined>(undefined);
  const [advance, setAdvance] = useState(false);
  useEffect(() => {
    const was = wasExtension.current;
    wasExtension.current = extensionState;
    if (screen.kind === "setup" && was && was !== "done"
        && extensionState === "done")
      setAdvance(true);
  }, [screen, extensionState]);
  useEffect(() => {
    if (!advance || screen.kind !== "setup") return;
    const t = setTimeout(() => {
      setAdvance(false); go({ kind: "details", section: "documents" });
    }, reduce ? 6000 : 5000);
    return () => clearTimeout(t);
  }, [advance, screen, reduce]); // eslint-disable-line
  const pauseAdvance = () => { if (advance) setAdvance(false); };

  const pct = guide.data
    ? Math.round((guide.data.done_count / guide.data.total) * 100) : 0;
  return (
    <div className="min-h-screen bg-canvas px-4 py-8">
      <div className="mx-auto max-w-[920px]">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <img src="/icon.svg" alt="" aria-hidden className="size-10 rounded-[10px]" />
            <div>
              <h1 className="text-[22px] font-bold leading-tight">Welcome to Visaly</h1>
              <p className="mt-0.5 text-sm text-muted">
                Set up Visaly — everything on one screen. Done steps fold away.</p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {guide.data && (
              <span className="chip bg-teal-700 px-3 py-1 text-xs text-white" role="status">
                {guide.data.done_count} of {guide.data.total} done</span>)}
            {status.started && <SkipButton reload={reload} />}
          </div>
        </div>

        <nav aria-label="Set-up progress" className="mt-4">
          <div className="h-1.5 overflow-hidden rounded-full bg-white ring-1 ring-inset ring-line"
            role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}
            aria-label="Set-up progress">
            <motion.div className="h-full rounded-full bg-teal-700"
              animate={{ width: `${pct}%` }}
              transition={reduce ? { duration: 0 }
                : { type: "spring", stiffness: 90, damping: 20 }} />
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <p className="mr-auto text-xs text-muted" role="status">
              {guide.data
                ? `${guide.data.done_count} of ${guide.data.total} set-up steps done`
                  + (guide.data.needs_you_count
                    ? ` · ${guide.data.needs_you_count} need you` : "")
                  + (guide.data.waiting_count
                    ? ` · ${guide.data.waiting_count} waiting` : "")
                  + ". Visaly checks again by itself."
                : "Visaly is checking itself…"}</p>
            <button type="button" onClick={() => go({ kind: "summary" })}
              aria-current={screen.kind === "summary" ? "step" : undefined}
              className={`chip min-h-9 px-3 text-xs transition ${screen.kind === "summary"
                ? "bg-teal-700 text-white"
                : "bg-white text-muted ring-1 ring-line hover:ring-teal-400"}`}>
              Summary</button>
            <button type="button" onClick={() => go({ kind: "details" })}
              aria-current={screen.kind === "details" ? "step" : undefined}
              className={`chip min-h-9 px-3 text-xs transition ${screen.kind === "details"
                ? "bg-teal-700 text-white"
                : "bg-white text-muted ring-1 ring-line hover:ring-teal-400"}`}>
              Your details</button>
            {screen.kind !== "setup" && (
              <button type="button" onClick={() => go({ kind: "setup" }, -1)}
                className="chip min-h-9 bg-white px-3 text-xs text-muted ring-1 ring-line transition hover:ring-teal-400">
                Set-up steps</button>)}
          </div>
        </nav>

        {guide.error && guide.data && (
          <p role="alert" className="mt-3 rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-900 ring-1 ring-inset ring-amber-200">
            Visaly could not check again just now, so this may be out of date.{" "}
            <button type="button" className="font-semibold underline" onClick={() => guide.reload()}>Check again</button>
          </p>)}
        {advance && screen.kind === "setup" && (
          <div role="status" className="mt-4 flex flex-wrap items-center gap-2 rounded-xl bg-emerald-50 px-4 py-3 text-sm ring-1 ring-inset ring-emerald-200">
            <p className="min-w-[200px] flex-1 font-medium text-emerald-900">
              Done. Next: add your CV and documents — moving there in a
              few seconds, or stay and read this screen.</p>
            <button type="button" className="btn btn-ghost h-9" onClick={pauseAdvance}>Stay here</button>
            <button type="button" className="btn btn-solid h-9"
              onClick={() => { setAdvance(false); go({ kind: "details", section: "documents" }); }}>
              Add your CV and documents now</button>
          </div>)}
        <div onPointerDownCapture={pauseAdvance} onKeyDownCapture={pauseAdvance}>
          <AnimatePresence mode="wait" initial={false} custom={direction}>
            <motion.div key={screen.kind} custom={direction}
              initial={reduce ? false : { opacity: 0, x: 16 * direction }}
              animate={{ opacity: 1, x: 0 }}
              exit={reduce ? undefined : { opacity: 0, x: -16 * direction }}
              transition={{ duration: reduce ? 0 : 0.22, ease: "easeOut" }}>
              {screen.kind === "setup" && (
                <OneScreenSetup guide={guide} go={go} expanded={expanded}
                  setExpandedKey={setExpandedKey} firstOpen={firstOpen}
                  jumpToExtension={jumpToExtension} reloadStatus={reload} />)}
              {screen.kind === "summary" && (
                <SetupSummary guide={guide} go={go} />)}
              {screen.kind === "details" && (
                <DetailsScreen status={status} reload={reload} go={go}
                  initialSection={screen.section} />)}
            </motion.div>
          </AnimatePresence>
        </div>
      </div>
    </div>
  );
}

function ScreenHeading({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => { ref.current?.focus(); }, []);
  return <h2 ref={ref} tabIndex={-1} className="text-lg font-semibold outline-none">{children}</h2>;
}

function CheckingCard({ guide }: { guide: ReturnType<typeof useApi<Guide>> }) {
  return (
    <section aria-label="Set-up checks" className="card mt-4 p-5">
      <ScreenHeading>Visaly is checking itself…</ScreenHeading>
      <p className="mt-2 text-sm text-muted" role={guide.loading ? "status" : "alert"}>
        {guide.loading
          ? "Checking this computer, your writing helper, Chrome and your profile. You do not need to do anything yet."
          : `Visaly could not finish its checks${guide.error ? `: ${guide.error}` : ""}.`}</p>
      {guide.loading && <div className="indeterminate mt-4 h-1.5 rounded-full bg-canvas" aria-hidden="true" />}
      {!guide.loading && <button className="btn btn-solid mt-4" onClick={() => guide.reload()}>
        <RefreshCw className="size-4" />Check again</button>}
    </section>
  );
}

/** The one screen: every set-up step as a compact row. Done folds to
 * one line with proof, the current step expands, future stays quiet.
 * Nothing is locked — tapping a row opens its help inside that row. */
function OneScreenSetup({ guide, go, expanded, setExpandedKey, firstOpen,
  jumpToExtension, reloadStatus }:
  { guide: ReturnType<typeof useApi<Guide>>; go: (s: Screen, d?: number) => void;
    expanded: string | null; setExpandedKey: (k: string | null) => void;
    firstOpen: number; jumpToExtension: () => void; reloadStatus: () => void }) {
  const reduce = useReducedMotion();
  if (!guide.data) return <CheckingCard guide={guide} />;
  const data = guide.data;
  const extensionDone = data.steps.find((s) => s.key === "extension")?.state === "done";
  return (
    <section aria-label="Set up Visaly" className="mt-4">
      <ol className="grid gap-2">
        {data.steps.map((step, i) => {
          const open = expanded === step.key;
          const current = i === firstOpen;
          const future = firstOpen !== -1 && i > firstOpen && !open;
          return (
            <li key={step.key} id={`setup-row-${step.key}`}
              className={`card scroll-mt-4 ${open ? "ring-1 ring-teal-600" : ""}`}>
              <button type="button" aria-expanded={open}
                aria-current={current ? "step" : undefined}
                onClick={() => setExpandedKey(open ? "none" : step.key)}
                className="flex w-full items-center gap-3 px-4 py-3 text-left">
                <StepMark state={step.state} />
                <span className="min-w-0 flex-1">
                  <span className={`block truncate text-[15px] font-semibold ${future ? "text-muted" : ""}`}>
                    {step.number}. {step.title}</span>
                  {!open && (
                    <span className="block truncate text-[13px] text-muted">
                      {step.state === "done"
                        ? step.proof[0] ?? step.plain
                        : current ? step.plain : step.plain}</span>)}
                </span>
                {current && !open && (
                  <span className="chip shrink-0 bg-teal-700 px-2.5 py-1 text-white">Now</span>)}
                <span className={`chip shrink-0 ${STATE_STYLE[step.state]}`}>
                  {step.status_label}</span>
                <ChevronDown aria-hidden
                  className={`size-4 shrink-0 text-muted transition-transform ${open ? "rotate-180" : ""}`} />
              </button>
              {open && (
                <motion.div
                  initial={reduce ? false : { opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: reduce ? 0 : 0.2, ease: "easeOut" }}
                  className="border-t border-line px-4 py-4">
                  {step.key === "extension" ? (
                    <>
                      <ExtensionInstall embedded onChange={guide.reload}
                        onContinue={() => go({ kind: "details", section: "documents" })} />
                      {step.state !== "done" && (
                      <div className="mt-3 flex flex-wrap gap-2 border-t border-line pt-3">
                        <button className="btn btn-ghost h-9 text-sm"
                          onClick={() => setExpandedKey(
                            data.steps[i + 1]?.key ?? "none")}>
                          Skip to next step →</button>
                        <button className="btn btn-ghost h-9 text-sm"
                          onClick={() => go({ kind: "details", section: "documents" })}>
                          Add your CV and documents →</button>
                      </div>)}
                    </>
                  ) : (
                    <SetupRowDetail step={step} guide={guide} go={go}
                      reloadStatus={reloadStatus}
                      onNext={() => {
                        const next = data.steps[i + 1];
                        if (next) setExpandedKey(next.key);
                        else go({ kind: "summary" });
                      }}
                      nextLabel={data.steps[i + 1]
                        ? `Next step: ${data.steps[i + 1].title} →`
                        : "See the final summary →"} />
                  )}
                </motion.div>)}
            </li>);
        })}
      </ol>
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <button className="btn btn-solid"
          onClick={() => go({ kind: "details", section: "documents" })}>
          Add your CV and documents</button>
        {!extensionDone && expanded !== "extension" && (
          <button className="btn btn-quiet font-semibold text-teal-800 underline underline-offset-4"
            onClick={jumpToExtension}>
            Or jump to: Add Visaly to Chrome</button>)}
        {data.ready && (
          <button className="btn btn-ghost" onClick={() => go({ kind: "summary" })}>
            See the final summary</button>)}
      </div>
      <p className="mt-3 text-center text-[13px] text-muted">
        Stuck on a step? Tap it — help opens inside that row only.</p>
    </section>
  );
}

/** Inside an expanded row (every step except Chrome, which has its
 * own guide): plain words, the proof, and the one action. Done is
 * proven by system checks, never a tick the person makes. */
function SetupRowDetail({ step, guide, go, reloadStatus, onNext, nextLabel }:
  { step: GuideStep; guide: ReturnType<typeof useApi<Guide>>;
    go: (s: Screen, d?: number) => void; reloadStatus: () => void;
    onNext: () => void; nextLabel: string }) {
  const toast = useToast();
  const [copied, setCopied] = useState(false);
  const [checking, setChecking] = useState(false);
  const recheck = async () => {
    setChecking(true);
    try { await api("/setup/checks", {}); await guide.reload(); reloadStatus(); }
    catch (e) { toast((e as Error).message, "error"); }
    finally { setChecking(false); }
  };
  const copy = async () => {
    try { await navigator.clipboard.writeText(step.prompt); setCopied(true); }
    catch { toast("Copy did not work. Select the words below and copy them.", "error"); }
  };
  return (
    <div>
      <p className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-semibold">
          {step.state === "done" ? "Done — Visaly checked this itself."
            : step.who === "you" ? "Needs you — this one needs your click."
            : "Waiting — your helper does this; Visaly keeps checking."}</span>
      </p>
      <p className="mt-1 text-sm leading-relaxed text-muted">{step.plain}</p>
      <h3 className="mt-3 text-sm font-semibold">
        {step.state === "done" ? "Proof it is done" : "What Visaly found"}</h3>
      <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm leading-relaxed">
        {step.proof.map((line, i) => <li key={i}>{line}</li>)}
      </ul>
      {step.permission && step.state !== "done" && (
        <p className="mt-3 rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
          {step.permission}</p>)}
      {step.state !== "done" && step.manual.length > 0 && (
        <ol className="mt-3 list-decimal space-y-0.5 pl-5 text-sm leading-relaxed">
          {step.manual.map((line, i) => <li key={i}>{line}</li>)}
        </ol>)}
      {step.action && step.state !== "done" && (
        <p className="mt-3 text-sm font-semibold">{step.action}</p>)}
      <div className="mt-3">
        {step.key === "writer" && step.state !== "done" && (
          <WriterPicker onPicked={() => { guide.reload(); reloadStatus(); }} />)}
        {step.key === "about-you" && step.state !== "done" && (
          <button className="btn btn-solid"
            onClick={() => go({ kind: "details", section: "documents" })}>
            Add your CV and documents</button>)}
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-2">
        {step.state === "done"
          ? <button className="btn btn-solid h-9" onClick={onNext}>{nextLabel}</button>
          : <button className={`btn h-9 ${(step.key === "writer" || step.key === "about-you") ? "btn-ghost" : "btn-solid"}`}
              disabled={checking} onClick={recheck}>
              {checking ? <Spinner className="size-4" /> : <RefreshCw className="size-4" />}
              {checking ? "Checking…" : "I did it — check again"}</button>}
        {step.state !== "done" && (
          <button className="btn btn-ghost h-9" onClick={onNext}>Skip to next step →</button>)}
        <button className="btn btn-ghost h-9 text-sm" onClick={copy}>
          {copied ? "Copied — paste it to Claude Code or Codex"
            : "Stuck? Copy help words"}</button>
      </div>
    </div>
  );
}

/** Final screen: every step and its proof, ready or honestly not. */
function SetupSummary({ guide, go }:
  { guide: ReturnType<typeof useApi<Guide>>; go: (s: Screen, d?: number) => void }) {
  const reduce = useReducedMotion();
  if (!guide.data) return <CheckingCard guide={guide} />;
  const data = guide.data;
  return (
    <section aria-label="Set-up summary" className="card mt-4 p-5">
      <div>
        <p className="text-xs font-semibold uppercase tracking-wide text-muted">Final check</p>
        <ScreenHeading>{data.ready ? "Visaly is ready" : "Not quite ready yet"}</ScreenHeading>
        <p className="mt-2 text-sm text-muted" role="status">
          {data.ready
            ? "Every check passed. Here is the proof, step by step."
            : `${data.done_count} of ${data.total} steps are done. The steps that still need you are marked below. You can view this summary any time, and fill in your details any time.`}
        </p>
        <ol className="mt-4 grid gap-2">
          {data.steps.map((step, i) => (
            <motion.li key={step.key}
              initial={reduce ? false : { opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: reduce ? 0 : i * 0.05, duration: 0.3 }}
              className="rounded-xl bg-white p-3 ring-1 ring-inset ring-line">
              <button type="button" className="flex w-full items-center gap-3 text-left"
                onClick={() => go({ kind: "setup" }, -1)}>
                <StepMark state={step.state} />
                <span className="flex-1 font-semibold">{step.number}. {step.title}</span>
                <span className={`chip ${STATE_STYLE[step.state]}`}>{step.status_label}</span>
              </button>
              <ul className="mt-2 list-disc space-y-1 pl-12 text-sm text-muted">
                {step.proof.map((line, j) => <li key={j}>{line}</li>)}
              </ul>
            </motion.li>
          ))}
        </ol>
        <div className="mt-6 flex flex-wrap gap-2">
          <button className="btn btn-ghost" onClick={() => go({ kind: "setup" }, -1)}>
            ← Back to set-up steps</button>
          <button className="btn btn-solid"
            onClick={() => go({ kind: "details", section: "documents" })}>
            Add your CV and documents →</button>
          <button className="btn btn-ghost" onClick={() => guide.reload()}>
            <RefreshCw className="size-4" />Check again</button>
        </div>
      </div>
    </section>
  );
}

/** Your details: its own dedicated screen per section, saved as you go,
 * with the same progress language as set-up. */
function DetailsScreen({ status, reload, go, initialSection }:
  { status: SetupStatus; reload: () => void; go: (s: Screen, d?: number) => void;
    initialSection?: string }) {
  const current = status.started ? status.step : "documents";
  const [picked, setPicked] = useState<string | null>(initialSection ?? null);
  const prevInitial = useRef(initialSection);
  useEffect(() => {
    if (prevInitial.current !== initialSection) {
      prevInitial.current = initialSection;
      if (initialSection) setPicked(initialSection);
    }
  }, [initialSection]);
  // When a save moves the current section on, follow it: a section
  // picked earlier for checking must never pin the screen in place
  // while Continue saves the same section again and nothing moves.
  const prevCurrent = useRef(current);
  useEffect(() => {
    if (prevCurrent.current !== current) {
      prevCurrent.current = current;
      setPicked(null);
    }
  }, [current]);
  // A finished details flow has no current section: show proof, not
  // a blank card or the first section again. Earlier sections stay
  // clickable so a saved answer can be checked.
  const step = picked ?? current;
  const at = step ? STEPS.findIndex((s) => s.key === step) : STEPS.length;
  const reduce = useReducedMotion();
  // One navigation contract for every section: Back bottom-left, the
  // primary Continue bottom-right naming the next section. Advance is
  // local as well as saved, so a section the person chose to skip
  // (Documents is all-optional) never pins them in place; when the
  // saved step moves on by itself, the effect above clears the pick
  // and both agree on the same next section.
  const nextStep = STEPS[at + 1];
  const nav: DetailsNav = {
    backLabel: at > 0 ? `← Back to ${STEPS[at - 1].label}` : "← Back to welcome",
    onBack: () => at > 0 ? setPicked(STEPS[at - 1].key) : go({ kind: "setup" }, -1),
    nextLabel: nextStep ? `Continue to ${nextStep.label} →`
      : status.steps?.documents === false
        ? "Finish — Documents still to add →" : "Finish →",
    advance: () => setPicked(nextStep ? nextStep.key : null),
    goTo: (key) => setPicked(key),
  };
  return (
    <section aria-label="Your details" className="setup-details mt-4">
      <p className="text-xs font-semibold uppercase tracking-wide text-muted">
        Your details · fill these in any time · saved as you go — you can leave and come back</p>
      <ol className="mb-4 mt-3 flex flex-wrap gap-2 text-xs" aria-label="Your details progress">
        {STEPS.map((s, i) => {
          const done = s.key === "start" ? status.started
            : Boolean(status.steps?.[s.key]);
          return (
          <li key={s.key}>
            <button type="button"
              aria-current={i === at ? "step" : undefined}
              onClick={() => setPicked(s.key)}
              className={`chip min-h-9 px-3 ${done && i !== at ? "bg-emerald-50 text-emerald-700"
                : i === at ? "bg-teal-700 text-white" : "bg-white text-muted ring-1 ring-line"}`}>
              {done && <Check className="size-3" aria-hidden />}{i + 1}. {s.label}
            </button>
          </li>);
        })}
      </ol>
      <AnimatePresence mode="wait" initial={false}>
        <motion.div key={step ?? "done"}
          initial={reduce ? false : { opacity: 0, x: 28 }}
          animate={{ opacity: 1, x: 0 }}
          exit={reduce ? undefined : { opacity: 0, x: -28 }}
          transition={{ duration: reduce ? 0 : 0.28, ease: "easeOut" }}
          className="card p-5">
          {step === "start" && <Start status={status} reload={reload} nav={nav} />}
          {step === "documents" && <Documents status={status} reload={reload} nav={nav} />}
          {step === "answers" && <><Answers status={status} reload={reload} nav={nav} /><InferenceCards /></>}
          {step === "writer" && <Writer status={status} reload={reload} nav={nav} />}
          {step === "profile" && <ProfileStep status={status} reload={reload} nav={nav} />}
          {step === "knowledge" && <KnowledgeStep status={status} reload={reload} nav={nav} />}
          {step === "sending" && <Sending status={status} reload={reload} nav={nav} />}
          {!step && (
            <>
              <h2 className="text-lg font-semibold">Your details are saved</h2>
              <p className="mt-1 text-sm text-muted">Every section above is done. Pick a section to check it, or see the set-up proof.</p>
              <StepFooter nav={nav} primaryLabel="See set-up proof →"
                onPrimary={() => go({ kind: "summary" })} />
            </>)}
        </motion.div>
      </AnimatePresence>
      <p className="mt-3 text-xs text-muted">
        Back is always at the bottom left. Continue is always at the
        bottom right and names the next section. Each section is saved
        when you press it; if something is missing, Visaly says so in
        plain words on that screen.</p>
    </section>
  );
}


type Inference = { key: string; value: any; reasoning: string; confidence: number;
  sensitive: boolean; confirmed: boolean; needs_confirmation: boolean };
type InferenceState = { facts: any; inferences: Inference[]; contradictions: string[];
  questions: { key: string; group: string; words: string }[] };

/** Bit 34: tell Visaly a few facts once; it works out the rest safely and
 * only asks what cannot be worked out. Sensitive answers need one tap. */
const humanKey = (key: string) => key.replace(/[_-]+/g, " ")
  .replace(/\b\w/g, (c) => c.toUpperCase());

function InferenceCards() {
  const { data, error, loading, reload } = useApi<InferenceState>("/setup/inference");
  const [busy, setBusy] = useState("");
  const toast = useToast();
  const [citizen, setCitizen] = useState("");
  const [live, setLive] = useState("");
  const [gender, setGender] = useState("");
  const [religion, setReligion] = useState("");
  const [noPermits, setNoPermits] = useState(false);
  const [factsLoaded, setFactsLoaded] = useState(false);
  useEffect(() => {
    if (!data || factsLoaded) return;
    const f = data.facts ?? {};
    setCitizen((f.citizenships?.[0] ?? "") as string);
    setLive((f.residence_country ?? "") as string);
    setGender((f.gender ?? "") as string);
    setReligion((f.religion ?? "") as string);
    setNoPermits(Boolean(f.no_permits_elsewhere));
    setFactsLoaded(true);
  }, [data, factsLoaded]);
  if (!data) return (
    <section className="card mt-4 p-6" aria-label="Answers Visaly can work out">
      <h2 className="text-lg font-semibold">Tell Visaly a few facts — it works out the rest</h2>
      {loading
        ? <p className="mt-2 flex items-center gap-2 text-sm text-muted" role="status"><Spinner className="size-4" />Loading what Visaly can work out…</p>
        : <p className="mt-2 text-sm text-rose-700" role="alert">Visaly could not load this: {plainSetupError(error, "Visaly did not answer.")}{" "}
            <button type="button" className="font-semibold underline" onClick={reload}>Try again</button></p>}
    </section>);
  const saveFacts = async () => {
    if (busy) return;
    if ((citizen && !/^[A-Za-z]{2}$/.test(citizen.trim()))
        || (live && !/^[A-Za-z]{2}$/.test(live.trim()))) {
      toast("Country codes are two letters, for example PK.", "error");
      return;
    }
    setBusy("facts");
    try {
      await api("/setup/inference/facts", {
        citizenships: citizen ? [citizen.toUpperCase()] : undefined,
        residence_country: live ? live.toUpperCase() : undefined,
        gender: gender || undefined, religion: religion || undefined,
        no_permits_elsewhere: noPermits,
      });
      reload(); toast("Saved. Visaly worked out what it safely can.", "ok");
    } catch (e) { toast(plainSetupError(e, "Those facts could not be saved. Try again."), "error"); }
    finally { setBusy(""); }
  };
  const confirm = async (keys: string[]) => {
    if (busy) return;
    setBusy(keys.join(","));
    try { await api("/setup/inference/confirm", { keys }); reload(); }
    catch (e) { toast(plainSetupError(e, "That could not be saved. Try again."), "error"); }
    finally { setBusy(""); }
  };
  const pending = data.inferences.filter((i) => i.needs_confirmation);
  return (
    <section className="card mt-4 p-6" aria-label="Answers Visaly can work out">
      <h2 className="text-lg font-semibold">Tell Visaly a few facts — it works out the rest</h2>
      <p className="mb-4 mt-1 text-sm text-muted">
        Only facts you state are used. Nothing is guessed from your name or photo.
        Sensitive answers are shown to you for one tap before they are ever used.
      </p>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Country you are a citizen of" hint="Two letters, for example PK">
          <input className={input} maxLength={2} autoComplete="country" disabled={!!busy} value={citizen}
            onChange={(e) => setCitizen(e.target.value)} /></Field>
        <Field label="Country you live in now" hint="Two letters, for example PK">
          <input className={input} maxLength={2} autoComplete="country" disabled={!!busy} value={live}
            onChange={(e) => setLive(e.target.value)} /></Field>
        <Field label="Your gender" hint="Optional — only used if you confirm below">
          <input className={input} autoComplete="sex" disabled={!!busy} value={gender}
            onChange={(e) => setGender(e.target.value)} /></Field>
        <Field label="Your religion or belief" hint="Optional — only used if you confirm below">
          <input className={input} autoComplete="off" disabled={!!busy} value={religion}
            onChange={(e) => setReligion(e.target.value)} /></Field>
      </div>
      <label className="mb-4 mt-3 flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={noPermits}
          onChange={(e) => setNoPermits(e.target.checked)} />
        I hold no visa or work permit for any other country
      </label>
      <button className="btn btn-ghost" disabled={!!busy} onClick={saveFacts}>{busy === "facts" ? "Saving…" : "Save these facts"}</button>
      {data.contradictions.map((c) => (
        <p key={c} className="mt-4 rounded-xl bg-rose-50 p-3 text-sm text-rose-800">{c}</p>))}
      {data.inferences.length > 0 && (
        <div className="mt-5">
          <h3 className="font-medium">What Visaly worked out, and why</h3>
          <ul className="mt-2 space-y-2">
            {data.inferences.map((i) => (
              <li key={i.key} className="rounded-xl bg-canvas p-3 text-sm">
                <b>{humanKey(i.key)}</b>: {String(i.value)}
                <span className="block text-muted">{i.reasoning}</span>
                {i.needs_confirmation && (
                  <button className="btn btn-ghost mt-2 min-h-10" disabled={!!busy} onClick={() => confirm([i.key])}>
                    {busy === i.key ? "Saving…" : "Yes, use this answer"}</button>)}
                {i.sensitive && i.confirmed && (
                  <span className="mt-1 flex items-center gap-1 text-emerald-700">
                    <Check className="size-3" />Confirmed by you</span>)}
              </li>))}
          </ul>
          {pending.length > 1 && (
            <button className="btn btn-ghost mt-3" disabled={!!busy}
              onClick={() => confirm(pending.map((i) => i.key))}>
              {busy ? "Saving…" : "Yes, use all of these answers"}</button>)}
        </div>)}
      {data.questions.length > 0 && (
        <div className="mt-5">
          <h3 className="font-medium">Only you can say — Visaly never guesses these</h3>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-muted">
            {data.questions.slice(0, 8).map((q) => <li key={q.key}>{q.words}</li>)}
          </ul>
        </div>)}
    </section>
  );
}

type GuideStep = { key: string; icon: string; title: string; plain: string; who: string;
  permission: string | null; visual: string[]; manual: string[]; prompt: string;
  number: number; done: boolean; state: "done" | "needs_you" | "waiting" | "checking";
  status_label: string; proof: string[]; action: string | null };
type Guide = { headline: string; ready: boolean; done_count: number;
  needs_you_count: number; waiting_count: number; total: number;
  checked_at: string; steps: GuideStep[];
  next: GuideStep | null; help_prompt: string };

const STATE_STYLE = {
  done: "bg-emerald-50 text-emerald-700",
  needs_you: "bg-amber-50 text-amber-800",
  waiting: "bg-canvas text-muted",
  checking: "bg-teal-50 text-teal-800",
} as const;

function DoneMark() {
  const reduce = useReducedMotion();
  return (
    <span className="grid size-7 shrink-0 place-items-center rounded-full bg-emerald-700 text-white">
      <svg viewBox="0 0 24 24" className="size-4" fill="none" aria-hidden="true">
        <motion.path d="M5 12.5l4.5 4.5L19 7.5" stroke="currentColor" strokeWidth="3"
          strokeLinecap="round" strokeLinejoin="round"
          initial={reduce ? false : { pathLength: 0 }}
          animate={{ pathLength: 1 }}
          transition={{ duration: reduce ? 0 : 0.45, ease: "easeOut" }} />
      </svg>
    </span>
  );
}

function StepMark({ state }: { state: GuideStep["state"] }) {
  if (state === "done") return <DoneMark />;
  if (state === "needs_you") return (
    <span className="relative grid size-7 shrink-0 place-items-center rounded-full bg-amber-100 text-amber-700">
      <span className="absolute inset-0 animate-ping rounded-full bg-amber-300/50 motion-reduce:hidden" />
      <CircleAlert className="relative size-4" /></span>);
  if (state === "checking") return (
    <span className="grid size-7 shrink-0 place-items-center rounded-full bg-teal-50 text-teal-700">
      <Loader2 className="size-4 animate-spin motion-reduce:animate-none" /></span>);
  return (
    <span className="grid size-7 shrink-0 place-items-center rounded-full bg-canvas text-muted">
      <Clock3 className="size-4" /></span>);
}

/** Look around first: search jobs now, finish set-up before applying. */
function SkipButton({ reload }: { reload: () => void }) {
  return (
    <ActionButton className="btn btn-ghost h-9 text-sm" title="Search and look at jobs now. Visaly prepares and sends applications once set-up is finished."
      pendingLabel="Skipping…" successLabel="Skipped"
      action={async () => { await api("/setup/skip", {}); reload(); }}>
      Skip for now: look at jobs first
    </ActionButton>
  );
}

/** One question. A single box is a <label>; a group of buttons or boxes is a <fieldset>, so a
 * click on one never also clicks the first (the "pick at least one" bug of the goals step). */
function Field({ label, hint, error, children, group = false }:
  { label: string; hint?: string; error?: string; children: ReactNode; group?: boolean }) {
  const head = <><span className="font-medium">{label}</span>{hint && <span className="block text-xs text-muted">{hint}</span>}</>;
  const body = <><div className="mt-1">{children}</div>
    {error && <span role="alert" className="mt-1 block text-xs font-medium text-rose-700">{error}</span>}</>;
  return group
    ? <fieldset className="mb-4 block text-sm" aria-invalid={error ? true : undefined}><legend className="contents">{head}</legend>{body}</fieldset>
    : <label className="mb-4 block text-sm">{head}{body}</label>;
}
const input = "w-full rounded-xl border border-line bg-white px-3 py-2 text-sm";

/** Any error the journey can meet — a writer limit, a sign-in that
 * lapsed, a raw TASK_FAILED from the task runner, a stack-flavoured
 * string — as one plain sentence with a way forward. Raw codes are
 * never shown to the person; already-plain backend words pass through. */
function plainSetupError(raw: unknown, fallback: string): string {
  const text = String((raw as Error)?.message ?? raw ?? "").trim();
  if (!text) return fallback;
  const low = text.toLowerCase();
  if (/quota|too many requests|rate.?limit|(plan|usage).{0,20}limit|limit.{0,20}(reached|exceeded)/.test(low))
    return "Your writer's plan has reached its limit. Try again later, or pick the other writer in the Writer section.";
  if (/not signed in|sign in|log ?in|auth|unauthori[sz]ed|\b401\b/.test(low))
    return "Your writer is not signed in. Sign in to it once (the Writer section shows how), then try again.";
  if (/timed? ?out|took too long/.test(low))
    return "That took too long and Visaly stopped waiting. Nothing is lost — try again.";
  if (/task_failed|traceback|exception|exit code|\.py\b|stack trace/.test(low)
      || /^[A-Z][A-Z0-9_]+(:|\s|$)/.test(text)
      || text.startsWith("{") || text.length > 600)
    return fallback;
  return text;
}

/** How a Your-details section moves: Back (bottom left) and the one
 * primary Continue (bottom right, naming the next section) are the
 * same on every screen, so the way forward is never hunted for. */
type DetailsNav = {
  backLabel: string; onBack: () => void; nextLabel: string;
  advance: () => void; goTo: (key: string) => void;
};

function StepFooter({ nav, primaryLabel, onPrimary, primaryType = "button",
  primaryDisabled = false, secondary }:
  { nav: DetailsNav; primaryLabel: string; onPrimary?: () => void;
    primaryType?: "button" | "submit"; primaryDisabled?: boolean;
    secondary?: ReactNode }) {
  return (
    <nav aria-label="Section navigation" className="setup-footer">
      <button type="button" className="btn btn-ghost !whitespace-normal text-left"
        onClick={nav.onBack}>{nav.backLabel}</button>
      {secondary}
      <button type={primaryType} disabled={primaryDisabled} onClick={onPrimary}
        className="btn btn-solid setup-footer-primary !whitespace-normal">
        {primaryLabel}</button>
    </nav>
  );
}

function useSave(reload: () => void) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const save = async (path: string, body: unknown): Promise<boolean> => {
    setBusy(true);
    try { await api(path, body); return true; }
    catch (e) {
      toast(plainSetupError(e, "That could not be saved. Try again."), "error");
      return false;
    } finally { reload(); setBusy(false); }
  };
  return { busy, save };
}

function Start({ status, reload, nav }:
  { status: SetupStatus; reload: () => void; nav: DetailsNav }) {
  const [name, setName] = useState(status.answers?.name ?? "");
  const [email, setEmail] = useState(status.answers?.email ?? "");
  const [touched, setTouched] = useState(false);
  const { busy, save } = useSave(reload);
  const nameError = name.trim().length < 2 ? "Write your full name as it is on your CV." : "";
  const emailError = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim()) ? "" : "Write the email address you apply with.";
  return (
    <form noValidate onSubmit={async (e) => {
      e.preventDefault(); setTouched(true);
      if (!nameError && !emailError
          && await save("/setup/start", { name: name.trim(), email: email.trim() }))
        nav.advance();
    }}>
      <h2 className="mb-4 text-lg font-semibold">Who are you?</h2>
      <Field label="Full name, as on your CV" error={touched ? nameError : ""}>
        <input className={input} value={name} autoComplete="name" autoFocus
          aria-invalid={touched && !!nameError} disabled={busy}
          onChange={(e) => setName(e.target.value)} /></Field>
      <Field label="Email address you apply with" hint="Employers answer here. Visaly never asks for its password."
        error={touched ? emailError : ""}>
        <input className={input} type="email" value={email} autoComplete="email"
          inputMode="email" aria-invalid={touched && !!emailError} disabled={busy}
          onChange={(e) => setEmail(e.target.value)} /></Field>
      <StepFooter nav={nav} primaryType="submit" primaryDisabled={busy}
        primaryLabel={busy ? "Saving…" : nav.nextLabel} />
    </form>
  );
}

/** One slot per kind of document, each optional. The slot is tagged
 * through the upload API's existing `folder` field (files.ts sends
 * {name, folder, data}; the backend stores the folder and reads
 * "Certificates/…" as a certificate when the file name alone does
 * not say). No backend change: a file whose name itself says another
 * kind (a "cv.pdf" put in Certificates) is still classified by its
 * name on the Documents page, but this screen groups by the slot it
 * was given in, which is the proof the person needs here. */
const DOC_SLOTS = [
  { key: "cv", title: "Your CV", folder: "CV",
    hint: "The main one: your roles, dates and achievements. PDF, Word or text.",
    missing: "No CV yet — Visaly cannot learn your roles and achievements, so building your profile will probably fail, and applications cannot be prepared until you add one. You can add it here later, or on the Documents page." },
  { key: "letter", title: "Cover letters", folder: "Cover letters",
    hint: "Letters you have sent before. Visaly learns your voice from them.",
    missing: "No cover letter — Visaly will write letters from your profile, without your own past letters to learn your voice from." },
  { key: "certificate", title: "Certificates", folder: "Certificates",
    hint: "Course, degree and award certificates. Save photos of them as PDF first.",
    missing: "No certificates — qualifications you mention will not be backed by certificate proof." },
  { key: "other", title: "Other documents", folder: "Other documents",
    hint: "References, a LinkedIn export, or notes about your work.",
    missing: "No other documents — nothing is lost; add references or notes any time." },
] as const;
type DocSlotKey = typeof DOC_SLOTS[number]["key"];
type DocRow = { name: string; kind?: string; folder?: string | null;
  readable?: boolean; confidence?: number; reasons?: string[];
  duplicate_of?: string | null; primary_cv?: boolean; override?: boolean };

function slotOf(doc: DocRow): DocSlotKey {
  // Content sorting wins over the slot/folder it arrived in (Bit 62):
  // a letter inside a folder given against Your CV lands in Cover letters.
  if (doc.kind === "cv" || doc.kind === "letter" || doc.kind === "certificate")
    return doc.kind;
  return "other";
}

function Documents({ status, reload, nav }:
  { status: SetupStatus; reload: () => void; nav: DetailsNav }) {
  const [name, setName] = useState(status.answers?.name ?? "");
  const [email, setEmail] = useState(status.answers?.email ?? "");
  const [touched, setTouched] = useState(false);
  const startSave = useSave(reload);
  const nameError = name.trim().length < 2 ? "Write your full name as it is on your CV." : "";
  const emailError = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim()) ? "" : "Write the email address you apply with.";
  const saveStart = async () => {
    setTouched(true);
    if (nameError || emailError) return false;
    return startSave.save("/setup/start", { name: name.trim(), email: email.trim() });
  };
  const toast = useToast();
  const [busy, setBusy] = useState("");
  const [added, setAdded] = useState<{ slot: DocSlotKey; name: string }[]>([]);
  const [skipped, setSkipped] = useState<DocSlotKey[]>([]);
  const [slotNote, setSlotNote] = useState<Partial<Record<DocSlotKey, string>>>({});
  const [dragSlot, setDragSlot] = useState<DocSlotKey | null>(null);
  const fileInputs = useRef<Partial<Record<DocSlotKey, HTMLInputElement | null>>>({});
  const folderInputs = useRef<Partial<Record<DocSlotKey, HTMLInputElement | null>>>({});
  // Documents from an earlier visit count too, grouped into the slot
  // they were given in (or the kind Visaly read from them).
  const existing = useApi<{ documents: DocRow[]; primary_cv?: string | null; cv_choice_needed?: boolean; cv_candidates?: string[] }>(status.started ? "/documents" : null);
  const grouped = new Map<DocSlotKey, DocRow[]>(
    DOC_SLOTS.map((s) => [s.key, []]));
  for (const doc of existing.data?.documents ?? [])
    grouped.get(slotOf(doc))!.push(doc);
  const known = new Set((existing.data?.documents ?? []).map((d) => d.name));
  for (const a of added)
    if (!known.has(a.name)) grouped.get(a.slot)!.push({ name: a.name });
  const missing = DOC_SLOTS.filter((s) => grouped.get(s.key)!.length === 0);
  const all = DOC_SLOTS.flatMap((s) => grouped.get(s.key)!);
  const noneReadable = all.length > 0 && all.every((d) => d.readable === false);

  async function upload(slot: typeof DOC_SLOTS[number], picked: Picked[]) {
    if (busy || !picked.length) return;
    setSlotNote((n) => ({ ...n, [slot.key]: undefined }));
    // Tag the slot through the existing folder field, keeping any
    // folder the files came from inside it: "Certificates/2024".
    const tagged = picked.map((p) => ({
      ...p, folder: p.folder ? `${slot.folder}/${p.folder}` : slot.folder }));
    const sent = await send(tagged, setBusy);
    setAdded((a) => [...a,
      ...[...sent.added, ...sent.same]
        .filter((name) => !a.some((x) => x.slot === slot.key && x.name === name))
        .map((name) => ({ slot: slot.key, name }))]);
    if (sent.added.length || sent.same.length)
      setSkipped((s) => s.filter((k) => k !== slot.key));
    const notes: string[] = [];
    const moved = sent.sorted.filter((item) => item.kind !== slot.key);
    if (sent.sorted.length > 1 || moved.length) {
      const counts = new Map<string, number>();
      for (const item of sent.sorted) counts.set(item.label, (counts.get(item.label) ?? 0) + 1);
      notes.push(`Visaly sorted ${sent.sorted.length} ${sent.sorted.length === 1 ? "file" : "files"} by what each one says: ${[...counts].map(([label, n]) => `${n} ${label}`).join(", ")}.` +
        (moved.length ? ` ${moved.length} moved out of ${slot.title} into the right slot below.` : ""));
    }
    if (sent.skipped.length)
      notes.push(`${sent.skipped.length} ${sent.skipped.length === 1 ? "file was" : "files were"} left out — Visaly reads PDF, Word and text. Save photos or scans as PDF first, then add them again.`);
    notes.push(...sent.failed, ...sent.warnings);
    if (notes.length) setSlotNote((n) => ({ ...n, [slot.key]: notes.join(" ") }));
    existing.reload();
    toast(summary(sent), sent.failed.length || sent.warnings.length ? "error" : undefined);
  }

  return (
    <>
      <h2 className="text-lg font-semibold">Your documents</h2>
      <p className="mb-4 mt-1 text-sm text-muted">
        Four slots, every one optional. Add files or a whole folder to
        any slot — even a mixed folder of CVs, letters and certificates.
        Visaly reads each file and sorts it into the right slot by what
        it says, then learns your facts
        and stories, and writes only from what they say. Skip any slot
        you do not have; you can add documents later on the Documents
        page.</p>
      {!status.started && (
        <div className="mb-4 rounded-2xl bg-canvas p-4">
          <h3 className="font-semibold">First, your name and email</h3>
          <p className="mb-3 mt-1 text-sm text-muted">
            They make your private folder on this computer, so your
            documents have somewhere to go. Save them, then add your
            CV below on this same screen.</p>
          <Field label="Full name, as on your CV" error={touched ? nameError : ""}>
            <input className={input} value={name} autoComplete="name" autoFocus
              aria-invalid={touched && !!nameError} disabled={startSave.busy}
              onChange={(e) => setName(e.target.value)} /></Field>
          <Field label="Email address you apply with"
            hint="Employers answer here. Visaly never asks for its password."
            error={touched ? emailError : ""}>
            <input className={input} type="email" value={email} autoComplete="email"
              inputMode="email" aria-invalid={touched && !!emailError}
              disabled={startSave.busy}
              onChange={(e) => setEmail(e.target.value)} /></Field>
          <button type="button" className="btn btn-solid" disabled={startSave.busy}
            onClick={saveStart}>
            {startSave.busy ? "Saving…" : "Save name and email"}</button>
        </div>)}
      {existing.loading && !existing.data && <p className="mb-3 flex items-center gap-2 text-sm text-muted" role="status"><Spinner className="size-4" />Checking documents you already gave Visaly…</p>}
      {existing.error && !existing.data && <p className="mb-3 text-sm text-rose-700" role="alert">Visaly could not check your documents: {plainSetupError(existing.error, "Visaly did not answer.")} <button type="button" className="font-semibold underline" onClick={existing.reload}>Try again</button></p>}
      <div className="space-y-3">
        {DOC_SLOTS.map((slot) => {
          const docs = grouped.get(slot.key)!;
          const isSkipped = skipped.includes(slot.key) && docs.length === 0;
          return (
            <section key={slot.key} aria-label={slot.title}
              onDragOver={(e) => { e.preventDefault(); setDragSlot(slot.key); }}
              onDragLeave={() => setDragSlot(null)}
              onDrop={async (e) => { e.preventDefault(); setDragSlot(null);
                upload(slot, await fromDrop(e.dataTransfer)); }}
              className={`rounded-2xl border-2 border-dashed p-4 ${dragSlot === slot.key ? "border-teal bg-teal-50/60" : "border-line"}`}>
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="font-semibold">{slot.title}</h3>
                <span className="chip bg-canvas text-muted">Optional</span>
                {docs.length > 0 && (
                  <span className="chip bg-emerald-50 text-emerald-700">
                    <Check className="size-3" aria-hidden />
                    {docs.length} received</span>)}
                {isSkipped && <span className="chip bg-amber-50 text-amber-800">Skipped for now</span>}
              </div>
              <p className="mt-1 text-sm text-muted">{slot.hint}</p>
              {docs.length > 0 ? (
                <ul className="mt-2 space-y-1 text-sm" aria-label={`${slot.title} received`}>
                  {docs.map((d) => (
                    <li key={d.name}>
                      <Check className="mr-1 inline size-3.5 text-emerald-600" aria-hidden />
                      {d.name}
                      {d.primary_cv && <span className="ml-2 chip bg-teal-50 text-teal-800">Main CV</span>}
                      {d.duplicate_of && <span className="block pl-5 text-xs text-muted">Same text as {d.duplicate_of} — kept, but Visaly reads it once.</span>}
                      {d.reasons?.length ? <span className="block pl-5 text-xs text-muted">Sorted here because it {d.reasons.join(", ")}.</span> : null}
                      {d.readable === false && (
                        <span className="block pl-5 text-xs text-amber-800">
                          Visaly could read almost no text from this — a
                          scanned image? Save it as a PDF with real text.</span>)}
                      <span className="mt-1 flex flex-wrap items-center gap-2 pl-5">
                        <label className="text-xs text-muted">This is
                          <select aria-label={`Kind of ${d.name}`} value={slot.key}
                            className="ml-1 rounded-lg border border-line bg-white px-1.5 py-0.5 text-xs"
                            onChange={async (e) => {
                              try { await api("/documents/kind", { name: d.name, kind: e.target.value }); existing.reload(); }
                              catch (err) { toast((err as Error).message, "error"); }
                            }}>
                            <option value="cv">a CV</option>
                            <option value="letter">a cover letter</option>
                            <option value="certificate">a certificate</option>
                            <option value="other">something else</option>
                          </select></label>
                        {slot.key === "cv" && !d.primary_cv && (
                          <ActionButton className="text-xs font-semibold text-teal-800 underline"
                            pendingLabel="Making it your main CV…" successLabel="Main CV"
                            action={async () => {
                              await api("/documents/kind", { name: d.name, primary: true }); existing.reload();
                            }}>Make this my main CV</ActionButton>)}
                      </span>
                    </li>))}
                </ul>
              ) : (
                <p className="mt-2 text-sm text-muted" role="status">
                  {isSkipped
                    ? "Skipped — nothing received in this slot. You can add it later."
                    : "Nothing received in this slot yet."}</p>
              )}
              {slotNote[slot.key] && (
                <p className="mt-2 rounded-xl bg-amber-50 p-3 text-sm text-amber-900" role="alert">
                  {slotNote[slot.key]}</p>)}
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <button type="button" className="btn btn-ghost h-9" disabled={!!busy || !status.started}
                  title={status.started ? undefined : "Save your name and email above first."}
                  onClick={() => fileInputs.current[slot.key]?.click()}>
                  <FileUp className="size-4" />Add files to {slot.title}</button>
                <button type="button" className="btn btn-ghost h-9" disabled={!!busy || !status.started}
                  title={status.started ? undefined : "Save your name and email above first."}
                  onClick={() => folderInputs.current[slot.key]?.click()}>
                  <FolderUp className="size-4" />Add a folder</button>
                {docs.length === 0 && !isSkipped && (
                  <button type="button" className="btn btn-quiet h-9" disabled={!!busy}
                    onClick={() => setSkipped((s) => [...s, slot.key])}>
                    Skip {slot.title}</button>)}
                {isSkipped && (
                  <button type="button" className="btn btn-quiet h-9" disabled={!!busy}
                    onClick={() => setSkipped((s) => s.filter((k) => k !== slot.key))}>
                    Add instead</button>)}
                <span className="text-xs text-muted">or drop files here</span>
              </div>
              <input ref={(el) => { fileInputs.current[slot.key] = el; }}
                type="file" multiple accept=".pdf,.docx,.txt,.md" className="hidden"
                aria-label={`Upload files for ${slot.title}`}
                onChange={(e) => { upload(slot, fromInput(e.target.files)); e.target.value = ""; }} />
              <input ref={(el) => { folderInputs.current[slot.key] = el; }}
                type="file" className="hidden"
                aria-label={`Upload a folder for ${slot.title}`}
                {...{ webkitdirectory: "", directory: "" }}
                onChange={(e) => { upload(slot, fromInput(e.target.files)); e.target.value = ""; }} />
            </section>
          );
        })}
      </div>
      {existing.data?.cv_choice_needed && (
        <div className="mt-4 rounded-2xl bg-amber-50 p-4 text-sm ring-1 ring-inset ring-amber-200" role="status">
          <h3 className="font-semibold">You gave Visaly more than one CV</h3>
          <p className="mt-1">Visaly will lead with <strong>{existing.data.primary_cv}</strong> — it looks most current. If another CV is the right main one, use “Make this my main CV” beside it above. Every CV is still read for facts.</p>
        </div>)}
      <div className={`mt-4 rounded-2xl p-4 text-sm ring-1 ring-inset ${missing.some((s) => s.key === "cv") || noneReadable ? "bg-amber-50 ring-amber-200" : "bg-canvas ring-line"}`}
        role="status" aria-label="What Visaly has and what is missing">
        <h3 className="font-semibold">Before you continue</h3>
        {existing.loading && !existing.data ? (
          <p className="mt-1">Checking documents you already gave Visaly…</p>
        ) : (<>
        {noneReadable && (
          <p className="mt-1">Visaly has your files, but could not read any of them yet. Add your CV as a PDF, Word or text file with real text — or continue and add it later.</p>)}
        <ul className="mt-2 space-y-1">
          {DOC_SLOTS.map((slot) => {
            const docs = grouped.get(slot.key)!;
            return docs.length > 0 ? (
              <li key={slot.key}>
                <Check className="mr-1 inline size-3.5 text-emerald-600" aria-hidden />
                {slot.title}: {docs.length} {docs.length === 1 ? "file" : "files"} received.</li>
            ) : (
              <li key={slot.key}>{slot.missing}
                {skipped.includes(slot.key) ? " (You skipped this slot for now.)" : ""}</li>
            );
          })}
        </ul>
        <p className="mt-2 text-muted">
          Every slot is optional, so Continue always works. Anything
          missing can be added later — but a profile and applications
          are only as strong as the documents behind them.</p>
        </>)}
      </div>
      {!!busy && <p className="mt-3 text-sm text-muted" role="status">{busy}</p>}
      <StepFooter nav={nav} primaryDisabled={!!busy || startSave.busy}
        primaryLabel={busy ? "Uploading…"
          : missing.some((s) => s.key === "cv")
            ? "Continue to Writer without a CV →" : nav.nextLabel}
        onPrimary={async () => {
          if (!status.started && !(await saveStart())) return;
          reload(); nav.advance();
        }} />
    </>
  );
}

function Answers({ status, reload, nav }:
  { status: SetupStatus; reload: () => void; nav: DetailsNav }) {
  const a = status.answers ?? {};
  const found = status.details?.found ?? {};
  const reading = busyJob(status.fill?.details);
  const pricing = busyJob(status.fill?.salary);
  const [tried, setTried] = useState(false);
  const [form, setForm] = useState({
    city: a.city ?? found.city ?? "", phone: a.phone ?? found.phone ?? "", linkedin: a.linkedin ?? found.linkedin ?? "",
    languages: Object.entries(a.languages ?? found.languages ?? { en: "C1" }).map(([code, level]) => ({ code, level: String(level) })),
    target_countries: (a.target_countries ?? []) as string[], target_cities: (a.target_cities ?? []).join(", "),
    role_families: (a.role_families ?? found.role_families ?? []) as string[],
    needs_sponsorship: a.needs_sponsorship?.default ?? true, willing_to_relocate: a.willing_to_relocate ?? true,
    notice_period: a.notice_period ?? found.notice_period ?? "1 month", earliest_start: a.earliest_start ?? "",
    salary: { ...(a.salary_floor ?? {}) } as Record<string, string | number>, accept_privacy_notices: a.accept_privacy_notices ?? true,
  });
  const set = (k: string, v: unknown) => setForm((f) => ({ ...f, [k]: v }));
  const toggle = (k: "target_countries" | "role_families", v: string) =>
    set(k, form[k].includes(v) ? form[k].filter((x) => x !== v) : [...form[k], v]);
  const { busy, save } = useSave(reload);
  const asked = useRef(false);

  // read the CV once, as soon as this step opens (one AI call; code's quick read is already in)
  useEffect(() => {
    if (asked.current || status.details?.by !== "code" || reading || status.fill?.details?.state === "failed") return;
    asked.current = true;
    api("/fill/details", {}).then(reload).catch(() => undefined);
  }, []); // eslint-disable-line
  // while the AI reads or prices, look again every few seconds
  useEffect(() => { if (!reading && !pricing) return; const t = setInterval(reload, 3000); return () => clearInterval(t); }, [reading, pricing, reload]);
  // what the CV says fills the boxes that are still empty
  useEffect(() => {
    setForm((f) => ({
      ...f, city: f.city || found.city || "", phone: f.phone || found.phone || "", linkedin: f.linkedin || found.linkedin || "",
      languages: !a.languages && found.languages && Object.keys(found.languages).length ? Object.entries(found.languages).map(([code, level]) => ({ code, level })) : f.languages,
      role_families: f.role_families.length ? f.role_families : found.role_families ?? [],
      notice_period: a.notice_period ? f.notice_period : found.notice_period || f.notice_period,
    }));
  }, [status.details?.at]); // eslint-disable-line
  // the market estimate fills the salary boxes that are still empty
  useEffect(() => {
    const floor = status.salary?.floor; if (!floor) return;
    setForm((f) => ({ ...f, salary: { ...Object.fromEntries(Object.entries(floor).map(([c, n]) => [c, n])), ...Object.fromEntries(Object.entries(f.salary).filter(([, v]) => String(v).trim())) } }));
  }, [status.salary?.at]); // eslint-disable-line

  const all = status.countries ?? COUNTRIES;
  const main = COUNTRIES.map(([c]) => c);
  const shown = [...main, ...form.target_countries.filter((c) => !main.includes(c))];
  const name = (c: string) => all.find(([k]) => k === c)?.[1] ?? c;
  const currencies = [...new Set([...form.target_countries.map(currencyOf), "USD"])];
  const [salaryError, setSalaryError] = useState("");
  const estimate = async () => {
    if (!form.target_countries.length) {
      setSalaryError("Pick your countries first, then try the estimate again.");
      return;
    }
    setSalaryError("");
    try { await api("/fill/salary", { countries: form.target_countries }); reload(); }
    catch (e) {
      setSalaryError(plainSetupError(e,
        "Visaly could not estimate market pay just now."));
    }
  };
  const salaryFailed = status.fill?.salary?.state === "failed";
  const salaryProblem = salaryError || (salaryFailed
    ? plainSetupError(status.fill?.salary?.error,
        "Visaly could not estimate market pay just now.")
    : "");
  const fromCv = Object.keys(found).length > 0;

  return (
    <>
      <h2 className="text-lg font-semibold">Your goals</h2>
      <p className={`mb-4 mt-1 flex items-center gap-2 text-sm ${reading ? "text-teal-800" : "text-muted"}`}>
        {reading ? <><Spinner className="size-3.5" />Reading your CV to fill in what it already says…</>
          : fromCv ? <><Check className="size-4 text-emerald-600" />Filled in from your CV where it says so. Check each answer and change what is wrong.</>
          : "Answer once; Visaly uses these on every application."}
      </p>
      <Field label="City you live in now" error={tried && !form.city.trim() ? "Write the city you live in now." : ""}><input className={input} autoComplete="address-level2" value={form.city} onChange={(e) => set("city", e.target.value)} /></Field>
      <Field label="Phone, with country code" hint="Optional"><input className={input} type="tel" autoComplete="tel" inputMode="tel" value={form.phone} onChange={(e) => set("phone", e.target.value)} /></Field>
      <Field label="LinkedIn address" hint="Optional"><input className={input} type="url" autoComplete="url" inputMode="url" placeholder="https://www.linkedin.com/in/…" value={form.linkedin} onChange={(e) => set("linkedin", e.target.value)} /></Field>
      <Field group label="Languages" hint="Two-letter code (en, fr, de, ur…) and level: C2 native, C1 fluent, B2 professional, B1 intermediate, A2 basic">
        {form.languages.map((l, i) => (
          <div key={i} className="mb-2 flex gap-2">
            <input aria-label="Language code" className={`${input} w-24`} maxLength={2} autoComplete="off" value={l.code} onChange={(e) => set("languages", form.languages.map((x, j) => j === i ? { ...x, code: e.target.value } : x))} />
            <select aria-label="Level" className={`${input} w-28`} value={l.level} onChange={(e) => set("languages", form.languages.map((x, j) => j === i ? { ...x, level: e.target.value } : x))}>
              {LEVELS.map((v) => <option key={v}>{v}</option>)}</select>
            <button type="button" className="btn btn-ghost h-9" onClick={() => set("languages", form.languages.filter((_, j) => j !== i))}>Remove</button>
          </div>))}
        <button type="button" className="btn btn-ghost h-9" onClick={() => set("languages", [...form.languages, { code: "", level: "B2" }])}>Add a language</button>
      </Field>
      <Field group label="Countries you want to work in" hint="Pick as many as you like. Jobs are searched in these countries." error={tried && !form.target_countries.length ? "Pick at least one country you want to work in." : ""}>
        <div className="flex flex-wrap gap-2">{shown.map((c) => (
          <button type="button" key={c} aria-pressed={form.target_countries.includes(c)} onClick={() => toggle("target_countries", c)}
            className={`chip h-8 px-3 text-xs ${form.target_countries.includes(c) ? "bg-teal-700 text-white" : "bg-white ring-1 ring-line hover:ring-teal-400"}`}>
            {form.target_countries.includes(c) && <Check className="size-3" />}{name(c)}</button>))}</div>
        <select aria-label="Add another country" className={`${input} mt-2 w-full sm:w-72`} value="" onChange={(e) => { if (e.target.value) set("target_countries", [...new Set([...form.target_countries, e.target.value])]); }}>
          <option value="">Add another country…</option>
          {all.filter(([c]) => !shown.includes(c)).map(([c, n]) => <option key={c} value={c}>{n}</option>)}
        </select>
      </Field>
      <Field label="Preferred cities" hint="Optional, separated by commas"><input className={input} value={form.target_cities} onChange={(e) => set("target_cities", e.target.value)} /></Field>
      <Field group label="The kind of roles you want" hint={found.role_families?.length ? "Ticked from the roles on your CV" : undefined} error={tried && !form.role_families.length ? "Tick the kind of roles you want." : ""}>
        {FAMILIES.map(([k, label, hint]) => (
          <label key={k} className="mb-2 flex items-start gap-2"><input type="checkbox" className="mt-1" checked={form.role_families.includes(k)} onChange={() => toggle("role_families", k)} />
            <span>{label}<span className="block text-xs text-muted">{hint}</span></span></label>))}
      </Field>
      <label className="mb-2 flex items-center gap-2 text-sm"><input type="checkbox" checked={form.needs_sponsorship} onChange={(e) => set("needs_sponsorship", e.target.checked)} />I need visa sponsorship to work in these countries</label>
      <label className="mb-4 flex items-center gap-2 text-sm"><input type="checkbox" checked={form.willing_to_relocate} onChange={(e) => set("willing_to_relocate", e.target.checked)} />I am willing to relocate</label>
      <Field label="Notice period"><input className={input} value={form.notice_period} onChange={(e) => set("notice_period", e.target.value)} /></Field>
      <Field label="Earliest start date" hint="Optional"><input className={input} type="date" value={form.earliest_start} onChange={(e) => set("earliest_start", e.target.value)} /></Field>

      <fieldset className="mb-5 rounded-2xl p-4 ring-1 ring-inset ring-line">
        <legend className="px-1 text-sm font-medium">Lowest yearly salary you would accept</legend>
        <p className="text-xs text-muted">One figure per currency, before tax. Visaly can estimate them from current market pay for your roles in your countries.</p>
        <div className="mt-3 grid gap-2 sm:grid-cols-2">
          {currencies.map((c) => (
            <label key={c} className="flex items-center gap-2 text-sm"><span className="w-12 font-medium">{c}</span>
              <input className={input} inputMode="numeric" placeholder={status.salary?.floor?.[c] ? String(status.salary.floor[c]) : "For example: 45000"}
                value={form.salary[c] ?? ""} onChange={(e) => set("salary", { ...form.salary, [c]: e.target.value.replace(/\D/g, "") })} /></label>))}
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <button type="button" className="btn btn-ghost h-9" disabled={pricing} onClick={estimate}>
            {pricing ? <><Spinner className="size-3.5" />Looking up market pay…</> : <><Sparkles className="size-4" />{status.salary ? "Estimate again" : salaryFailed || salaryError ? "Try the estimate again" : "Estimate from market pay"}</>}</button>
        </div>
        {salaryProblem && !pricing && (
          <div className="mt-3 rounded-xl bg-rose-50 p-3 text-sm text-rose-800" role="alert">
            <p>{salaryProblem}</p>
            <p className="mt-1">The estimate is optional: type your own
              figures above and continue, or try the estimate again.</p>
            <button type="button" className="btn btn-ghost mt-2 min-h-10"
              onClick={estimate}>
              <RefreshCw className="size-4" />Try the estimate again</button>
          </div>)}
        {status.salary && !pricing && (
          <div className="mt-3 rounded-xl bg-canvas p-3 text-xs">
            <ul className="space-y-1">{status.salary.estimates.map((s) => (
              <li key={s.country}><b className="font-semibold">{name(s.country)}</b>: typically {s.typical.toLocaleString()} {s.currency} (range {s.low.toLocaleString()} to {s.high.toLocaleString()})</li>))}</ul>
            <p className="mt-1.5 text-muted">{status.salary.note} Sources: {status.salary.sources.join(", ")}.</p>
          </div>
        )}
      </fieldset>
      <label className="mb-5 flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={form.accept_privacy_notices} onChange={(e) => set("accept_privacy_notices", e.target.checked)} />Visaly may tick an employer's privacy-notice box for me when a form needs it</label>
      {tried && (!form.city.trim() || !form.target_countries.length
        || !form.role_families.length
        || !form.languages.some((l) => /^[A-Za-z]{2}$/.test(l.code.trim()))) && (
        <p className="mb-3 rounded-xl bg-rose-50 p-3 text-sm text-rose-800" role="alert">
          A few answers above still need you — each one is marked in red.
          Fill those in, then press Continue again. Nothing you typed is lost.</p>)}
      <StepFooter nav={nav} primaryDisabled={busy}
        primaryLabel={busy ? "Saving…" : nav.nextLabel}
        onPrimary={async () => {
          setTried(true);
          if (!form.city.trim() || !form.target_countries.length
            || !form.role_families.length
            || !form.languages.some((l) => /^[A-Za-z]{2}$/.test(l.code.trim()))) return;
          if (await save("/setup/answers", { ...form, salary_floor: Object.fromEntries(Object.entries(form.salary).filter(([, v]) => String(v).trim())) }))
            nav.advance();
        }} />
    </>
  );
}

function Writer({ reload, nav }:
  { status: SetupStatus; reload: () => void; nav: DetailsNav }) {
  const [checking, setChecking] = useState(false);
  const [stuck, setStuck] = useState("");
  // Continue moves only when a writer really is ready, and says in
  // plain words why not instead of reloading in silence.
  const continueOn = async () => {
    if (checking) return;
    setChecking(true); setStuck("");
    try {
      const now = await api<SetupStatus>("/setup");
      const at = now.step ? STEPS.findIndex((s) => s.key === now.step) : STEPS.length;
      if (now.steps?.writer || at > STEPS.findIndex((s) => s.key === "writer")) {
        reload(); nav.advance();
      } else {
        reload();
        setStuck("No writer is ready yet. Pick one above that says Ready "
          + "— sign in to it if it asks — then press Continue again. "
          + "Visaly needs a writer to build your profile and write applications.");
      }
    } catch (e) {
      setStuck(plainSetupError(e, "Visaly could not check your writer just now. Try again."));
    } finally { setChecking(false); }
  };
  return (
    <>
      <h2 className="text-lg font-semibold">Your writer</h2>
      <p className="mb-4 mt-1 text-sm text-muted">Visaly writes with Codex (your ChatGPT plan) or Claude (your Claude plan): no API key, and your computer needs little memory. If one reaches its plan limit, Visaly uses the other, and the writer on this computer is the free backup. Pick one that says Ready; the others show what they need.</p>
      <WriterPicker onPicked={reload} />
      {stuck && <p className="mt-4 rounded-xl bg-amber-50 p-3 text-sm text-amber-900" role="alert">{stuck}</p>}
      <StepFooter nav={nav} primaryDisabled={checking}
        primaryLabel={checking ? "Checking…" : nav.nextLabel}
        onPrimary={continueOn} />
    </>
  );
}

function ProfileStep({ status, reload, nav }:
  { status: SetupStatus; reload: () => void; nav: DetailsNav }) {
  const { busy, save } = useSave(reload);
  const toast = useToast();
  const [manual, setManual] = useState("");
  const [savingManual, setSavingManual] = useState(false);
  const running = status.build.state === "running";
  // Bit 76: the clock is client-monotonic, anchored to server truth.
  // It starts the moment this screen shows a running build and ticks
  // every second even if a status poll is slow or fails — never a
  // frozen 0:00. A lightweight heartbeat endpoint (no writer probes)
  // refreshes stage/host; full reload only on finish.
  const [liveBuild, setLiveBuild] = useState(status.build);
  const [pollFails, setPollFails] = useState(0);
  const [tick, setTick] = useState(0);
  const anchor = useRef<{ server: number; at: number } | null>(null);
  useEffect(() => { if (!running) { anchor.current = null; return; }
    setLiveBuild((prev) => ({ ...prev, ...status.build }));
    const server = status.build.elapsed ?? 0;
    if (!anchor.current || server > anchor.current.server
        + (performance.now() - anchor.current.at) / 1000 + 2)
      anchor.current = { server, at: performance.now() };
  }, [running, status.build]); // eslint-disable-line
  useEffect(() => { if (!running) return;
    const t = setInterval(() => setTick((n) => n + 1), 500);
    return () => clearInterval(t); }, [running]);
  useEffect(() => { if (!running) return; let stopped = false;
    const poll = async () => {
      try {
        const now = await api<{ build: SetupStatus["build"] }>(
          "/setup/profile/status");
        if (stopped) return;
        setPollFails(0); setLiveBuild(now.build);
        const server = now.build.elapsed ?? 0;
        if (!anchor.current || server >= anchor.current.server)
          anchor.current = { server: Math.max(server,
            anchor.current ? anchor.current.server
              + (performance.now() - anchor.current.at) / 1000 : server),
            at: performance.now() };
        if (now.build.state !== "running") reload();
      } catch { if (!stopped) setPollFails((n) => n + 1); }
    };
    void poll();
    const t = setInterval(poll, 2000);
    return () => { stopped = true; clearInterval(t); };
  }, [running, reload]);
  void tick;
  const d = status.draft;
  const failed = status.build.state === "error";
  const problem = failed ? plainSetupError(status.build.error,
    "Your writer could not finish building your profile.") : "";
  // Manual recovery the existing API supports: the person's own words
  // saved as a document (the same /documents upload, tagged Other
  // documents), then the profile is built again from everything
  // Visaly has. There is no API to type a profile in directly.
  const saveManualAndBuild = async () => {
    if (savingManual || manual.trim().length < 20) return;
    setSavingManual(true);
    try {
      const file = new File(
        [`My role and achievements\n\n${manual.trim()}\n`],
        "My role and achievements.txt", { type: "text/plain" });
      const sent = await send([{ file, folder: "Other documents" }], () => undefined);
      if (!sent.added.length && !sent.same.length) {
        toast(plainSetupError(sent.failed[0],
          "Those words could not be saved. Try again."), "error");
        return;
      }
      toast("Saved as a document. Building your profile from it now.", "ok");
      await save("/setup/profile", {});
    } finally { setSavingManual(false); }
  };
  const manualEntry = (
    <div className="mt-5 rounded-2xl bg-canvas p-4">
      <Field label="Or write it yourself: your main role and achievements"
        hint="Your job title, where you worked, and what you achieved — one achievement per line. Visaly saves these words as a document and builds from them, exactly as it would from a CV.">
        <textarea className={input} rows={5} value={manual}
          disabled={savingManual || busy}
          placeholder={"Delivery manager at a software agency, 2021 to now.\nLed a team of six and shipped 30 products.\nCut client onboarding time by half."}
          onChange={(e) => setManual(e.target.value)} /></Field>
      <button type="button" className="btn btn-ghost" disabled={savingManual || busy || manual.trim().length < 20}
        onClick={saveManualAndBuild}>
        {savingManual ? "Saving…" : "Save these words and build my profile"}</button>
      {manual.trim().length > 0 && manual.trim().length < 20 && (
        <p className="mt-2 text-xs text-muted">Write a little more — your role and at least one achievement.</p>)}
    </div>
  );
  if (running) {
    const build = { ...status.build, ...liveBuild };
    const stage = build.stage;
    const stageWords = stage === "cancelling"
      ? "Stopping — waiting for the writer call to end"
      : stage === "reading-documents" || stage === "documents-ready"
      ? "Reading and sorting your documents"
      : stage === "checking"
        ? "Checking the draft against your documents"
        : `Waiting for ${build.host === "codex" ? "Codex" : build.host === "claude" ? "Claude" : "your writer"} to analyse${build.documents ? ` ${build.documents} documents` : " your documents"}${build.attempt && build.attempt > 1 ? ` (try ${build.attempt})` : ""}`;
    const elapsed = Math.floor(anchor.current
      ? anchor.current.server + (performance.now() - anchor.current.at) / 1000
      : (build.elapsed ?? 0));
    const clock = `${Math.floor(elapsed / 60)}:${String(elapsed % 60).padStart(2, "0")}`;
    return (
    <>
      <h2 className="text-lg font-semibold">Your profile</h2>
      <p className="mt-2 flex items-center gap-3 text-sm" role="status">
        <Spinner label="Drafting your profile" />
        {stageWords}… <span className="tabular-nums text-muted">{clock}</span></p>
      <p className="mt-2 text-sm text-muted">
        One writer call is given up to 4 minutes. If it cannot finish,
        Visaly says why here and you can try again — nothing is lost,
        and your documents stay sorted either way.</p>
      {pollFails >= 3 && (
        <p className="mt-2 rounded-xl bg-amber-50 p-3 text-sm text-amber-900" role="alert">
          Visaly is not answering status checks just now, so the stage
          above may be behind — the clock is still counting. If this
          stays for another minute, Cancel building and try again
          (VIS-WRITER-START).</p>)}
      {pollFails < 3 && build.stale && (
        <p className="mt-2 rounded-xl bg-amber-50 p-3 text-sm text-amber-900" role="alert">
          No heartbeat from the build for a little while. It may be
          stuck — Cancel building and try again if the stage does not
          move in another minute (VIS-WRITER-TIMEOUT).</p>)}
      {pollFails < 3 && !build.stale && elapsed >= 75 && stage !== "cancelling" && (
        <p className="mt-2 text-sm text-muted" role="status">
          Still working — a writer call can take a few minutes. The
          stage above updates by itself; Cancel building stops it
          safely.</p>)}
      <StepFooter nav={nav} primaryDisabled
        primaryLabel="Building your profile…"
        secondary={(
          <ActionButton className="btn btn-ghost"
            pendingLabel="Cancelling…" successLabel="Cancelled"
            action={async () => {
              // Direct api, not save(): save() swallows failure into
              // a toast and returns false, which would let this
              // button claim "Cancelled" for a cancel that failed.
              setLiveBuild((prev) => ({ ...prev, stage: "cancelling" }));
              try { await api("/setup/profile/cancel", {}); }
              finally { reload(); } }}>
            Cancel building</ActionButton>)} />
    </>); }
  if (!d) return (
    <>
      <h2 className="text-lg font-semibold">Your profile</h2>
      <p className="mb-4 mt-1 text-sm text-muted">Your writer reads your documents once and lists your roles and achievements. You check it; nothing is claimed that is not in your documents.</p>
      {failed && (
        <div className="mb-3 rounded-xl bg-rose-50 p-4 text-sm text-rose-800" role="alert">
          <p className="font-semibold">Your profile could not be built.</p>
          <p className="mt-1">{problem}</p>
          <p className="mt-1">Nothing is lost. Try again below, check
            your CV in Documents, or write your role and achievements
            yourself.</p>
        </div>)}
      {manualEntry}
      <StepFooter nav={nav} primaryDisabled={busy || savingManual}
        primaryLabel={busy ? "Starting…"
          : failed ? "Try building again →" : "Build my profile →"}
        onPrimary={() => save("/setup/profile", {})}
        secondary={(
          <button type="button" className="btn btn-ghost !whitespace-normal text-left"
            onClick={() => nav.goTo("documents")}>Check my documents</button>)} />
    </>
  );
  return (
    <>
      <h2 className="text-lg font-semibold">Is this you?</h2>
      <p className="mb-4 mt-1 text-sm text-muted">Every CV and letter is built only from this. If something is wrong or missing, add a document that says it right and build it again.</p>
      {status.build.error && (
        <div className="mb-3 rounded-xl bg-amber-50 p-4 text-sm text-amber-900" role="alert">
          <p>{plainSetupError(status.build.error, "Check this draft carefully.")}</p>
        </div>)}
      <p className="font-medium">{d.name} · {d.city}</p>
      {!d.roles.length && (
        <p className="mt-3 text-sm text-muted">No roles found yet. Add a
          document that lists your work, or write your role yourself
          below, then build it again.</p>)}
      {d.titles.length > 0 && <p className="mt-1 text-sm text-muted">Applying as: {d.titles.join(", ")}</p>}
      <div className="mt-4 space-y-3">{d.roles.map((r, i) => (
        <div key={i} className="rounded-xl bg-canvas p-3 text-sm">
          <div className="font-medium">{r.title} at {r.company} <span className="text-xs text-muted">{r.start} – {r.end ?? "now"}</span></div>
          <ul className="mt-1 list-disc pl-5 text-ink/80">{r.achievements.map((x, j) => <li key={j}>{x}</li>)}</ul>
        </div>))}</div>
      {d.other.length > 0 && <ul className="mt-3 list-disc pl-5 text-sm text-ink/80">{d.other.map((x, i) => <li key={i}>{x}</li>)}</ul>}
      {!d.roles.length && manualEntry}
      <StepFooter nav={nav} primaryDisabled={busy}
        primaryLabel={busy ? "Saving…"
          : `Yes, this is right — ${nav.nextLabel.replace(/^Continue/, "continue")}`}
        onPrimary={async () => {
          if (await save("/setup/confirm", { digest: d.digest })) nav.advance();
        }}
        secondary={(
          <>
            <button type="button" className="btn btn-ghost !whitespace-normal text-left"
              disabled={busy} onClick={() => save("/setup/profile", {})}>
              Build it again</button>
            <button type="button" className="btn btn-ghost !whitespace-normal text-left"
              onClick={() => nav.goTo("documents")}>Check my documents</button>
          </>)} />
    </>
  );
}

type Known = {
  built: boolean; confirmed?: boolean; unconfirmed?: number; current_title?: string;
  facts?: Record<string, { text: string }[]>;
  stories?: { situation: string; action: string; result: string }[];
  inferences?: { claim: string; shown_as?: string }[];
  values?: { text: string }[];
};

/** Every CV and letter is written only from what the candidate confirmed here: the facts,
 *  stories and conclusions Visaly drew from their documents. */
function KnowledgeStep({ status, reload, nav }:
  { status: SetupStatus; reload: () => void; nav: DetailsNav }) {
  const toast = useToast();
  const { data: known, error: knownError, reload: again } = useApi<Known>("/knowledge");
  const { data: tasks, error: tasksError, reload: reloadTasks } = useApi<Task[]>("/tasks", 3000);
  const job = tasks?.find((t) => t.kind === "kb");
  const running = job?.status === "queued" || job?.status === "running";
  const [busy, setBusy] = useState(false);
  const was = useRef(false);
  useEffect(() => { if (was.current && !running) { again(); reload(); } was.current = running; }, [running]); // eslint-disable-line
  const [building, setBuilding] = useState(false);
  const build = async () => {
    if (building) return;
    setBuilding(true);
    try { await api("/knowledge/rebuild", {}); reloadTasks(); }
    catch (e) {
      toast(plainSetupError(e,
        "Visaly could not start organising your documents. Try again."), "error");
    }
    finally { setBuilding(false); }
  };
  // organised automatically once the profile is confirmed; started here if that did not happen
  useEffect(() => { if (known && !known.built && tasks && !job) build(); }, [known?.built, tasks === undefined]); // eslint-disable-line

  if (!known || running || !known.built) {
    const loadFailed = (knownError || tasksError) && !known;
    const jobFailed = job?.status === "failed";
    return (
    <>
      <h2 className="text-lg font-semibold">What Visaly knows about you</h2>
      <p className="mt-1 text-sm text-muted">Your writer is organising your documents into facts and stories: your results, the problems you solved, what you are good at. It takes a few minutes, once.</p>
      {loadFailed
        ? <div className="mt-4 rounded-xl bg-rose-50 p-4 text-sm text-rose-800" role="alert">
            Visaly could not load this. {plainSetupError(knownError || tasksError, "Visaly did not answer.")}
            </div>
        : jobFailed
        ? <div className="mt-4 rounded-xl bg-rose-50 p-4 text-sm text-rose-800" role="alert">
            <p className="font-semibold">Visaly could not organise your documents.</p>
            <p className="mt-1">{plainSetupError(job?.error,
              "Your writer could not finish organising your documents.")}</p>
            <p className="mt-1">Nothing is lost. Try again below, or go
              back to Documents and check your CV is there as a readable
              PDF, Word or text file.</p>
            </div>
        : <p className="mt-4 flex items-center gap-2 text-sm text-teal-800" role="status"><Spinner className="size-4" label="Organising your documents" />{job?.progress || "Organising your documents…"}</p>}
      <StepFooter nav={nav}
        primaryDisabled={!loadFailed && !jobFailed || building}
        primaryLabel={building ? "Starting…"
          : loadFailed || jobFailed ? "Try again →" : "Organising…"}
        onPrimary={loadFailed
          ? () => { again(); reloadTasks(); } : build}
        secondary={jobFailed ? (
          <button type="button" className="btn btn-ghost !whitespace-normal text-left"
            onClick={() => nav.goTo("documents")}>Check my documents</button>
        ) : undefined} />
    </>
    );
  }
  const facts = Object.values(known.facts ?? {}).flat();
  const confirm = async () => {
    setBusy(true);
    try {
      await api("/knowledge/confirm", {});
      reload(); nav.advance();
    } catch (e) {
      toast(plainSetupError(e, "That could not be saved. Try again."), "error");
    } finally { setBusy(false); }
  };
  return (
    <>
      <h2 className="text-lg font-semibold">Is this what you want employers to know?</h2>
      <p className="mt-1 text-sm text-muted">
        Visaly found {facts.length} {facts.length === 1 ? "fact" : "facts"} and {known.stories?.length ?? 0} {(known.stories?.length ?? 0) === 1 ? "story" : "stories"} in your documents. Every CV and letter is written only from these, never from anything else.
        You can change any item later on the Documents page.
      </p>
      {!!known.stories?.length && (
        <div className="mt-4">
          <h3 className="text-sm font-semibold">Your stories</h3>
          <ul className="scroll-thin mt-2 max-h-64 space-y-2 overflow-y-auto pr-1">{known.stories.map((s, i) => (
            <li key={i} className="rounded-xl bg-canvas p-3 text-sm"><span className="text-muted">{s.situation}</span> {s.action} <b className="font-medium">{s.result}</b></li>))}</ul>
        </div>)}
      {!!known.inferences?.length && (
        <div className="mt-4">
          <h3 className="text-sm font-semibold">What Visaly concludes about you</h3>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-ink/85">{known.inferences.slice(0, 8).map((x, i) => <li key={i}>{x.shown_as || x.claim}</li>)}</ul>
        </div>)}
      {status.knowledge === "unconfirmed" && known.confirmed === false && known.unconfirmed ? <p className="mt-2 text-xs text-muted">{known.unconfirmed} items are new since you last looked.</p> : null}
      <StepFooter nav={nav} primaryDisabled={busy}
        primaryLabel={busy ? "Saving…"
          : `Yes, use this — ${nav.nextLabel.replace(/^Continue/, "continue")}`}
        onPrimary={confirm}
        secondary={(
          <button type="button" className="btn btn-ghost !whitespace-normal text-left"
            disabled={busy || building} onClick={build}>
            {building ? "Starting…" : "Organise it again"}</button>)} />
    </>
  );
}

function Sending({ status, reload, nav }:
  { status: SetupStatus; reload: () => void; nav: DetailsNav }) {
  const { busy, save } = useSave(reload);
  const choose = async (auto: boolean) => {
    if (await save("/setup/sending", { auto })) nav.advance();
  };
  return (
    <>
      <h2 className="text-lg font-semibold">Sending applications</h2>
      <p className="mb-3 mt-1 text-sm text-muted">Visaly can send applications for you when every check passes, or prepare them for you to look at first. You can change this any time in Settings.</p>
      <blockquote className="mb-4 rounded-xl bg-canvas p-3 text-sm">{status.consent_text}</blockquote>
      {status.steps?.documents === false && (
        <p className="mb-4 rounded-xl bg-amber-50 p-3 text-sm text-amber-900" role="status">
          Your documents are still missing, so Visaly cannot prepare or
          send applications yet. Finishing takes you back to Documents
          to add them.</p>)}
      <StepFooter nav={nav} primaryDisabled={busy}
        primaryLabel={busy ? "Saving…"
          : `I agree: send for me — ${nav.nextLabel.toLowerCase()}`}
        onPrimary={() => choose(true)}
        secondary={(
          <button type="button" className="btn btn-ghost !whitespace-normal text-left"
            disabled={busy} onClick={() => choose(false)}>
            {`Let me review first — ${nav.nextLabel.toLowerCase()}`}</button>)} />
    </>
  );
}
