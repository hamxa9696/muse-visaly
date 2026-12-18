import { Check, CircleAlert, Clock3, FileUp, FolderUp, Loader2, RefreshCw, Sparkles } from "lucide-react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, useApi, type Task } from "../api";
import { Spinner, useToast } from "../components/ui";
import ExtensionInstall from "../components/ExtensionInstall";
import WriterPicker from "../components/WriterPicker";
import { fromDrop, fromInput, send, summary, type Picked } from "../files";

/** First-run setup: the same steps as `ja setup`, for someone who opens Visaly for the first
 * time on a Mac or a Windows PC. Each step is saved as soon as it is done. */

export type SetupStatus = {
  started: boolean; done: boolean; step: string | null; candidate?: string;
  system: "mac" | "windows" | "other"; writers: { codex: boolean; claude: boolean };
  build: { state: "idle" | "running" | "done" | "error"; error: string | null };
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

const STEPS = [
  { key: "start", label: "You" }, { key: "documents", label: "Documents" },
  { key: "answers", label: "Goals" }, { key: "writer", label: "Writer" },
  { key: "profile", label: "Profile" }, { key: "knowledge", label: "What Visaly knows" }, { key: "sending", label: "Sending" },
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

type Screen = { kind: "welcome" } | { kind: "setup"; index: number }
  | { kind: "summary" } | { kind: "details" };

export default function Setup({ status, reload }: { status: SetupStatus; reload: () => void }) {
  const guide = useApi<Guide>("/setup/checks", 15000);
  const [screen, setScreen] = useState<Screen>({ kind: "welcome" });
  const [direction, setDirection] = useState(1);
  const reduce = useReducedMotion();
  const go = (next: Screen, dir = 1) => { setDirection(dir); setScreen(next); };
  const steps = guide.data?.steps ?? [];
  const firstOpen = steps.findIndex((s) => s.state !== "done");
  const startIndex = firstOpen === -1 ? Math.max(steps.length - 1, 0) : firstOpen;

  // Auto-advance: when the dedicated screen the person is looking at turns
  // Done by a system check, celebrate briefly, then move to the next open
  // step (or the summary). Back always returns; nothing is skipped silently.
  const viewedState = useRef<{ index: number; state: string } | null>(null);
  // Auto-advance is an offer, not a yank: a banner names it, "Stay
  // here" cancels it, and touching anything on the screen (reading,
  // copying, clicking) pauses it too. Only doing nothing moves on.
  const [advance, setAdvance] = useState<{ from: number; to: Screen } | null>(null);
  useEffect(() => {
    if (screen.kind !== "setup" || !steps[screen.index]) {
      viewedState.current = null;
      setAdvance(null);
      return;
    }
    const now = steps[screen.index].state;
    const was = viewedState.current;
    viewedState.current = { index: screen.index, state: now };
    // Only a change seen while staying on this screen advances.
    // Arriving on a Done step (Back, stepper, welcome list) must
    // never bounce the person straight off it again.
    if (was && was.index === screen.index && was.state !== "done" && now === "done") {
      const next = steps.findIndex((s, i) => i > screen.index && s.state !== "done");
      setAdvance({ from: screen.index,
        to: next === -1 ? { kind: "summary" } : { kind: "setup", index: next } });
    }
  }, [screen, steps]); // eslint-disable-line
  useEffect(() => {
    if (!advance || screen.kind !== "setup" || screen.index !== advance.from) return;
    const t = setTimeout(() => { setAdvance(null); go(advance.to); }, reduce ? 6000 : 5000);
    return () => clearTimeout(t);
  }, [advance, screen, reduce]); // eslint-disable-line
  const pauseAdvance = () => { if (advance) setAdvance(null); };

  const screenKey = screen.kind === "setup" ? `setup-${screen.index}` : screen.kind;
  return (
    <div className="min-h-screen bg-canvas px-4 py-10">
      <div className="mx-auto max-w-2xl">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <img src="/icon.svg" alt="" aria-hidden className="size-11 rounded-xl" />
            <div>
            <h1 className="text-2xl font-bold">Welcome to Visaly</h1>
            <p className="mt-1 text-sm text-muted">A few minutes, once. Everything you give stays on this computer.</p>
            </div>
          </div>
          {status.started && <SkipButton reload={reload} />}
        </div>
        <SetupStepper guide={guide.data} screen={screen} go={go} />
        {guide.error && guide.data && (
          <p role="alert" className="mt-3 rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-900 ring-1 ring-inset ring-amber-200">
            Visaly could not check again just now, so this may be out of date.{" "}
            <button type="button" className="font-semibold underline" onClick={() => guide.reload()}>Check again</button>
          </p>)}
        {advance && screen.kind === "setup" && screen.index === advance.from && (
          <div role="status" className="mt-4 flex flex-wrap items-center gap-3 rounded-2xl bg-emerald-50 px-4 py-3 text-sm ring-1 ring-inset ring-emerald-200">
            <p className="min-w-[200px] flex-1 font-medium text-emerald-900">
              Done. Moving to the next step in a few seconds — or stay and read this screen.</p>
            <button type="button" className="btn btn-ghost h-9" onClick={pauseAdvance}>Stay here</button>
            <button type="button" className="btn btn-primary h-9"
              onClick={() => { const to = advance.to; setAdvance(null); go(to); }}>Next step now</button>
          </div>)}
        <div onPointerDownCapture={pauseAdvance} onKeyDownCapture={pauseAdvance}>
        <AnimatePresence mode="wait" initial={false} custom={direction}>
          <motion.div key={screenKey} custom={direction}
            initial={reduce ? false : { opacity: 0, x: 28 * direction }}
            animate={{ opacity: 1, x: 0 }}
            exit={reduce ? undefined : { opacity: 0, x: -28 * direction }}
            transition={{ duration: reduce ? 0 : 0.28, ease: "easeOut" }}>
            {screen.kind === "welcome" && (
              <SetupWelcome guide={guide} go={go} startIndex={startIndex} />)}
            {screen.kind === "setup" && steps[screen.index] && (
              <DedicatedSetupScreen step={steps[screen.index]} guide={guide} go={go}
                reloadStatus={reload} total={steps.length} />)}
            {screen.kind === "setup" && !steps[screen.index] && (
              <CheckingCard guide={guide} />)}
            {screen.kind === "summary" && (
              <SetupSummary guide={guide} go={go} />)}
            {screen.kind === "details" && (
              <DetailsScreen status={status} reload={reload} go={go} />)}
          </motion.div>
        </AnimatePresence>
        </div>
      </div>
    </div>
  );
}

/** Progress header on every screen: Welcome, the 7 set-up steps, Summary,
 * Your details. Only the later set-up steps are locked (they open in
 * order): Summary can be viewed any time and Your details can be filled
 * in any time, so both stay clickable whatever step is current. */
function SetupStepper({ guide, screen, go }:
  { guide: Guide | null | undefined; screen: Screen; go: (s: Screen, d?: number) => void }) {
  const steps = guide?.steps ?? [];
  const pct = guide ? Math.round((guide.done_count / guide.total) * 100) : 0;
  const firstOpen = steps.findIndex((s) => s.state !== "done");
  const item = (label: string, active: boolean, onClick: () => void, mark?: ReactNode,
    disabled = false, why = "") => (
    <li key={label}>
      <button type="button" onClick={onClick} disabled={disabled} title={why || undefined}
        aria-current={active ? "step" : undefined}
        className={`chip min-h-9 px-3 text-xs transition ${active
          ? "bg-teal-700 text-white" : "bg-white text-muted ring-1 ring-line hover:ring-teal-400"}`}>
        {mark}{label}</button>
    </li>
  );
  return (
    <nav aria-label="Set-up progress" className="mt-6">
      <ol className="flex flex-wrap gap-2">
        {item("Welcome", screen.kind === "welcome", () => go({ kind: "welcome" }, -1))}
        {steps.map((s, i) => {
          const locked = firstOpen !== -1 && i > firstOpen;
          return item(`${s.number}. ${s.title}`,
            screen.kind === "setup" && screen.index === i,
            () => go({ kind: "setup", index: i }, screen.kind === "setup" && i < screen.index ? -1 : 1),
            s.state === "done" ? <Check className="size-3 text-emerald-600" aria-hidden />
              : s.state === "needs_you" ? <CircleAlert className="size-3 text-amber-600" aria-hidden /> : undefined,
            locked, locked
              ? `Locked for now. Finish "${steps[firstOpen].title}" first. Summary and Your details stay open.`
              : "");
        })}
        {item("Summary", screen.kind === "summary", () => go({ kind: "summary" }),
          undefined, false, "You can view the summary any time.")}
        {item("Your details", screen.kind === "details", () => go({ kind: "details" }),
          undefined, false, "You can fill in your details any time.")}
      </ol>
      <div className="mt-3 h-2 overflow-hidden rounded-full bg-white ring-1 ring-inset ring-line"
        role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}
        aria-label="Set-up progress">
        <motion.div className="h-full rounded-full brand-gradient"
          animate={{ width: `${pct}%` }}
          transition={{ type: "spring", stiffness: 90, damping: 20 }} />
      </div>
      {firstOpen !== -1 && steps.length > firstOpen + 1 && (
        <p className="mt-2 text-xs text-muted">
          Only the later set-up steps are locked: steps after
          “{steps[firstOpen].title}” open once it is done. Summary can be
          viewed any time, and Your details can be filled in any time —
          neither of those waits.</p>)}
      {guide && <p className="mt-2 text-xs text-muted" role="status">
        {guide.done_count} of {guide.total} set-up steps done
        {guide.needs_you_count ? ` · ${guide.needs_you_count} need you` : ""}
        {guide.waiting_count ? ` · ${guide.waiting_count} waiting` : ""}.
        Visaly checks again by itself every 15 seconds.</p>}
    </nav>
  );
}

function ScreenHeading({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => { ref.current?.focus(); }, []);
  return <h2 ref={ref} tabIndex={-1} className="text-xl font-semibold outline-none">{children}</h2>;
}

function CheckingCard({ guide }: { guide: ReturnType<typeof useApi<Guide>> }) {
  return (
    <section aria-label="Set-up checks" className="card relative mt-6 overflow-hidden p-6">
      <ScreenHeading>Visaly is checking itself…</ScreenHeading>
      <p className="mt-2 text-sm text-muted" role={guide.loading ? "status" : "alert"}>
        {guide.loading
          ? "Checking this computer, your writing helper, Chrome and your profile. You do not need to do anything yet."
          : `Visaly could not finish its checks${guide.error ? `: ${guide.error}` : ""}.`}</p>
      {guide.loading && <div className="indeterminate mt-4 h-2 rounded-full bg-canvas" aria-hidden="true" />}
      {!guide.loading && <button className="btn btn-primary mt-4" onClick={() => guide.reload()}>
        <RefreshCw className="size-4" />Check again</button>}
    </section>
  );
}

/** Screen 0: the welcome map. Every step, its live state, one Start button. */
function SetupWelcome({ guide, go, startIndex }:
  { guide: ReturnType<typeof useApi<Guide>>; go: (s: Screen, d?: number) => void; startIndex: number }) {
  const reduce = useReducedMotion();
  if (!guide.data) return <CheckingCard guide={guide} />;
  const data = guide.data;
  const extensionDone = data.steps.find((s) => s.key === "extension")?.state === "done";
  return (
    <section aria-label="Welcome map" className="card relative mt-6 overflow-hidden p-6">
      <motion.div aria-hidden="true"
        className="pointer-events-none absolute -right-16 -top-24 size-64 rounded-full bg-teal-300/20 blur-3xl"
        animate={reduce ? undefined : { x: [0, -18, 0], y: [0, 12, 0] }}
        transition={{ duration: 9, repeat: Infinity, ease: "easeInOut" }} />
      <motion.div aria-hidden="true"
        className="pointer-events-none absolute -bottom-28 -left-16 size-56 rounded-full bg-blue-300/20 blur-3xl"
        animate={reduce ? undefined : { x: [0, 16, 0], y: [0, -10, 0] }}
        transition={{ duration: 11, repeat: Infinity, ease: "easeInOut" }} />
      <div className="relative">
        <p className="text-xs font-semibold uppercase tracking-wide text-muted">
          Welcome · one step on each screen</p>
        <ScreenHeading>{data.headline}</ScreenHeading>
        <p className="mt-2 text-sm text-muted">
          Visaly has checked itself. Each step below gets its own screen:
          what it is, whether it is Done, Needs you, or Waiting, the proof,
          and the one thing needed from you — if anything.</p>
        <ol className="mt-5 space-y-2">
          {data.steps.map((step, i) => (
            <motion.li key={step.key}
              initial={reduce ? false : { opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: reduce ? 0 : i * 0.05, duration: 0.3 }}>
              <button type="button" disabled={!data.ready && i > startIndex}
                title={!data.ready && i > startIndex
                  ? `Locked for now. Finish "${data.steps[startIndex].title}" first. Summary and Your details stay open.`
                  : undefined}
                onClick={() => go({ kind: "setup", index: i })}
                className="flex w-full items-center gap-3 rounded-2xl bg-white/80 p-3 text-left ring-1 ring-inset ring-line transition hover:ring-teal-400 disabled:cursor-not-allowed disabled:opacity-60">
                <StepMark state={step.state} />
                <span className="min-w-0 flex-1">
                  <span className="block font-semibold">{step.number}. {step.title}</span>
                  <span className="block break-words text-sm text-muted">{step.plain}</span>
                  {!data.ready && i > startIndex && (
                    <span className="block text-xs font-medium text-amber-800">
                      Locked for now — finish “{data.steps[startIndex].title}” first.</span>)}
                </span>
                <span className={`chip ${STATE_STYLE[step.state]}`}>{step.status_label}</span>
              </button>
            </motion.li>
          ))}
        </ol>
        <div className="mt-5 flex flex-wrap gap-2">
          <button className="btn btn-primary !whitespace-normal text-left"
            onClick={() => go(data.ready ? { kind: "summary" } : { kind: "setup", index: startIndex })}>
            {data.ready ? "See the final summary"
              : data.done_count ? `Continue: ${data.steps[startIndex].title}` : "Start set-up"}</button>
          <button className="btn btn-ghost" onClick={() => go({ kind: "details" })}>
            Go to your details</button>
        </div>
        {!data.ready && (
          <p className="mt-3 text-xs text-muted">
            Only the later set-up steps are locked, and they open in order.
            You can view the Summary any time, and fill in Your details any
            time — neither waits for the steps above.</p>)}
        {!extensionDone && (
          <div className="mt-5">
            <button className="btn btn-quiet !whitespace-normal text-left font-semibold text-teal-800 underline underline-offset-4"
              onClick={() => go({ kind: "setup",
                index: data.steps.findIndex((s) => s.key === "extension") })}>
              Or jump to: Add Visaly to Chrome</button>
          </div>)}
      </div>
    </section>
  );
}

/** One dedicated screen per set-up step: status, proof, one primary
 * action, Back/Next. Done is proven by system checks, never a tick. */
function DedicatedSetupScreen({ step, guide, go, reloadStatus, total }:
  { step: GuideStep; guide: ReturnType<typeof useApi<Guide>>;
    go: (s: Screen, d?: number) => void; reloadStatus: () => void; total: number }) {
  const toast = useToast();
  const reduce = useReducedMotion();
  const [copied, setCopied] = useState(false);
  const [checking, setChecking] = useState(false);
  const index = step.number - 1;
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
  const next = () => go(index + 1 < total
    ? { kind: "setup", index: index + 1 } : { kind: "summary" });
  const back = () => go(index === 0 ? { kind: "welcome" } : { kind: "setup", index: index - 1 }, -1);
  // Extension step: the guide IS the screen. One micro-step, one still
  // picture, one line, one button — nothing stacked above or below.
  if (step.key === "extension" && step.state !== "done") {
    return (
      <div className="mt-6">
        <ExtensionInstall onChange={guide.reload}
          onContinue={() => go({ kind: "details" })} />
        <div className="flex flex-wrap gap-2">
          <button className="btn btn-ghost" onClick={back}>← Back to set-up steps</button>
          <button className="btn btn-ghost" onClick={next}>Skip to next step →</button>
          <button className="btn btn-ghost"
            onClick={() => go({ kind: "details" })}>
            Continue to your details →</button>
        </div>
      </div>
    );
  }
  return (
    <section aria-label={`Set-up step ${step.number}: ${step.title}`}
      className="card relative mt-6 overflow-hidden p-6">
      <div aria-hidden="true" className="pointer-events-none absolute -right-16 -top-24 size-56 rounded-full bg-teal-300/20 blur-3xl" />
      <div className="relative">
        <p className="text-xs font-semibold uppercase tracking-wide text-muted">
          Step {step.number} of {total}</p>
        <div className="mt-2 flex items-start gap-3">
          <StepMark state={step.state} />
          <div>
            <ScreenHeading><span aria-hidden="true">{step.icon} </span>{step.title}</ScreenHeading>
            <p className="mt-1 flex flex-wrap items-center gap-2 text-sm">
              <span className={`chip ${STATE_STYLE[step.state]}`}>{step.status_label}</span>
              <span className="text-muted">
                {step.state === "done" ? "Visaly checked this itself — proof below."
                  : step.who === "you" ? "This one needs your click."
                  : "Your helper does this; Visaly keeps checking."}</span>
            </p>
          </div>
        </div>
        <p className="mt-4 text-sm text-muted">{step.plain}</p>
        {step.key !== "extension" && (<>
        <div className="mt-4 rounded-2xl bg-canvas p-4 text-center text-sm" aria-hidden="true">
          {step.visual.map((line, i) => (
            <motion.p key={i} initial={reduce ? false : { opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }} transition={{ delay: reduce ? 0 : i * 0.12 }}>
              {line}</motion.p>))}
        </div>
        {(step.key !== "extension" || step.state === "done") && (<>
        <h3 className="mt-5 font-semibold">
          {step.state === "done" ? "Proof it is done" : "What Visaly found"}</h3>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
          {step.proof.map((line, i) => <li key={i}>{line}</li>)}
        </ul></>)}
        {step.permission && step.state !== "done" && (
          <p className="mt-4 rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
            {step.permission}</p>)}
        {step.state !== "done" && step.manual.length > 0 && (
          <ol className="mt-4 list-decimal space-y-1 pl-5 text-sm">
            {step.manual.map((line, i) => <li key={i}>{line}</li>)}
          </ol>)}
        {step.action && step.state !== "done" && (
          <p className="mt-4 text-sm font-semibold">{step.action}</p>)}
        </>)}

        <div className="mt-5">
          {step.key === "writer" && step.state !== "done" && (
            <WriterPicker onPicked={() => { guide.reload(); reloadStatus(); }} />)}
          {step.key === "about-you" && step.state !== "done" && (
            <button className="btn btn-primary" onClick={() => go({ kind: "details" })}>
              Go to your details</button>)}
        </div>

        <div className="mt-6 flex flex-wrap items-center gap-2">
          <button className="btn btn-ghost" onClick={back}>← Back</button>
          {step.state === "done"
            ? <button className="btn btn-primary" onClick={next}>
                {index + 1 < total ? "Next step →" : "See the final summary →"}</button>
            : <button className={`btn ${(step.key === "writer" || step.key === "about-you") ? "btn-ghost" : "btn-primary"}`} disabled={checking} onClick={recheck}>
                {checking ? <Spinner className="size-4" /> : <RefreshCw className="size-4" />}
                {checking ? "Checking…" : "I did it — check again"}</button>}
          {step.state !== "done" && index + 1 < total && (
            <button className="btn btn-ghost" onClick={next}>Skip to next step →</button>)}
          <button className="btn btn-ghost h-9 text-sm" onClick={copy}>
            {copied ? "Copied — paste it to Claude Code or Codex"
              : "Stuck? Copy help words"}</button>
        </div>
        <p className="mt-3 text-xs text-muted">
          Visaly checks again by itself every 15 seconds. If this step
          turns Done while you are here, it moves you on — Back always
          returns here and stays here.</p>
      </div>
    </section>
  );
}

/** Final screen: every step and its proof, ready or honestly not. */
function SetupSummary({ guide, go }:
  { guide: ReturnType<typeof useApi<Guide>>; go: (s: Screen, d?: number) => void }) {
  const reduce = useReducedMotion();
  if (!guide.data) return <CheckingCard guide={guide} />;
  const data = guide.data;
  return (
    <section aria-label="Set-up summary" className="card relative mt-6 overflow-hidden p-6">
      <div aria-hidden="true" className="pointer-events-none absolute -right-16 -top-24 size-56 rounded-full bg-teal-300/20 blur-3xl" />
      <div className="relative">
        <p className="text-xs font-semibold uppercase tracking-wide text-muted">Final check</p>
        <ScreenHeading>{data.ready ? "Visaly is ready" : "Not quite ready yet"}</ScreenHeading>
        <p className="mt-2 text-sm text-muted" role="status">
          {data.ready
            ? "Every check passed. Here is the proof, step by step."
            : `${data.done_count} of ${data.total} steps are done. The steps that still need you are marked below. You can view this summary any time, and fill in your details any time.`}
        </p>
        <ol className="mt-5 space-y-3">
          {data.steps.map((step, i) => (
            <motion.li key={step.key}
              initial={reduce ? false : { opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: reduce ? 0 : i * 0.05, duration: 0.3 }}
              className="rounded-2xl bg-white/80 p-4 ring-1 ring-inset ring-line">
              <button type="button" className="flex w-full items-center gap-3 text-left"
                onClick={() => go({ kind: "setup", index: i }, -1)}>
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
          <button className="btn btn-ghost" onClick={() => go({ kind: "welcome" }, -1)}>
            ← Welcome map</button>
          <button className="btn btn-primary" onClick={() => go({ kind: "details" })}>
            {data.ready ? "Go to your details →" : "Continue with your details →"}</button>
          <button className="btn btn-ghost" onClick={() => guide.reload()}>
            <RefreshCw className="size-4" />Check again</button>
        </div>
      </div>
    </section>
  );
}

/** Your details: its own dedicated screen per section, saved as you go,
 * with the same progress language as set-up. */
function DetailsScreen({ status, reload, go }:
  { status: SetupStatus; reload: () => void; go: (s: Screen, d?: number) => void }) {
  const current = status.started ? status.step : "start";
  const currentAt = current ? STEPS.findIndex((s) => s.key === current) : STEPS.length;
  const [picked, setPicked] = useState<string | null>(null);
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
  return (
    <section aria-label="Your details" className="mt-6">
      <p className="text-xs font-semibold uppercase tracking-wide text-muted">
        Your details · fill these in any time · saved as you go — you can leave and come back</p>
      <ol className="mb-4 mt-3 flex flex-wrap gap-2 text-xs" aria-label="Your details progress">
        {STEPS.map((s, i) => {
          const reachable = i <= currentAt;
          return (
          <li key={s.key}>
            <button type="button" disabled={!reachable}
              title={reachable ? undefined : `Finish "${STEPS[Math.max(0, currentAt)].label}" first.`}
              aria-current={i === at ? "step" : undefined}
              onClick={() => setPicked(s.key)}
              className={`chip min-h-9 px-3 ${i < currentAt ? "bg-emerald-50 text-emerald-700"
                : i === at ? "bg-teal-700 text-white" : "bg-white text-muted ring-1 ring-line"}`}>
              {i < currentAt && <Check className="size-3" aria-hidden />}{i + 1}. {s.label}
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
          className="card p-6">
          {step === "start" && <Start status={status} reload={reload} />}
          {step === "documents" && <Documents reload={reload} />}
          {step === "answers" && <><Answers status={status} reload={reload} /><InferenceCards /></>}
          {step === "writer" && <Writer status={status} reload={reload} />}
          {step === "profile" && <ProfileStep status={status} reload={reload} />}
          {step === "knowledge" && <KnowledgeStep status={status} reload={reload} />}
          {step === "sending" && <Sending status={status} reload={reload} />}
          {!step && (
            <>
              <h2 className="text-lg font-semibold">Your details are saved</h2>
              <p className="mt-1 text-sm text-muted">Every section above is done. Pick a section to check it, or see the set-up proof.</p>
            </>)}
        </motion.div>
      </AnimatePresence>
      <div className="mt-4 flex flex-wrap gap-2">
        <button className="btn btn-ghost" onClick={() => go({ kind: "welcome" }, -1)}>
          ← Back to the welcome map</button>
        <button className="btn btn-ghost" onClick={() => go({ kind: "summary" }, -1)}>
          See set-up proof</button>
      </div>
      <p className="mt-3 text-xs text-muted">
        Each section is saved when you press Continue. If something is
        missing, Visaly says so in plain words on that screen.</p>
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
        : <p className="mt-2 text-sm text-rose-700" role="alert">Visaly could not load this: {error || "no answer."}{" "}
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
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setBusy(""); }
  };
  const confirm = async (keys: string[]) => {
    if (busy) return;
    setBusy(keys.join(","));
    try { await api("/setup/inference/confirm", { keys }); reload(); }
    catch (e) { toast((e as Error).message, "error"); }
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
  const toast = useToast();
  return (
    <button className="btn btn-ghost h-9 text-sm" title="Search and look at jobs now. Visaly prepares and sends applications once set-up is finished."
      onClick={async () => { try { await api("/setup/skip", {}); reload(); } catch (e) { toast((e as Error).message, "error"); } }}>
      Skip for now: look at jobs first
    </button>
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

function useSave(reload: () => void) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const save = async (path: string, body: unknown) => {
    setBusy(true);
    try { await api(path, body); } catch (e) { toast((e as Error).message, "error"); } finally { reload(); setBusy(false); }
  };
  return { busy, save };
}

function Start({ status, reload }: { status: SetupStatus; reload: () => void }) {
  const [name, setName] = useState(status.answers?.name ?? "");
  const [email, setEmail] = useState(status.answers?.email ?? "");
  const [touched, setTouched] = useState(false);
  const { busy, save } = useSave(reload);
  const nameError = name.trim().length < 2 ? "Write your full name as it is on your CV." : "";
  const emailError = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim()) ? "" : "Write the email address you apply with.";
  return (
    <form noValidate onSubmit={(e) => {
      e.preventDefault(); setTouched(true);
      if (!nameError && !emailError) save("/setup/start", { name: name.trim(), email: email.trim() });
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
      <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Saving…" : "Continue"}</button>
    </form>
  );
}

function Documents({ reload }: { reload: () => void }) {
  const toast = useToast();
  const [busy, setBusy] = useState("");
  const [added, setAdded] = useState<string[]>([]);
  const [stuck, setStuck] = useState("");
  const [checking, setChecking] = useState(false);
  // Continue must move or say why not: ask Visaly whether the
  // documents step is actually done instead of reloading blindly
  // and leaving the person on the same screen with no words.
  const continueOn = async () => {
    if (checking) return;
    setChecking(true); setStuck("");
    try {
      const now = await api<SetupStatus>("/setup");
      if (now.step === "documents") {
        setStuck("Visaly has your files, but could not read any of them yet. "
          + "Add your CV as a PDF, Word or text file, then press Continue again.");
      }
      reload();
    } catch (e) { setStuck((e as Error).message); }
    finally { setChecking(false); }
  };
  // Documents from an earlier visit count too: reload the list
  // instead of demanding a fresh upload to enable Continue.
  const existing = useApi<{ documents: { name: string }[] }>("/documents");
  const already = (existing.data?.documents ?? []).map((d) => d.name);
  const have = [...new Set([...already, ...added])];
  const pick = useRef<HTMLInputElement>(null);
  const pickFolder = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);
  async function upload(picked: Picked[]) {
    if (busy || !picked.length) return;
    const sent = await send(picked, setBusy);
    setAdded((a) => [...a, ...sent.added, ...sent.same]);
    existing.reload();
    toast(summary(sent), sent.failed.length || sent.warnings.length ? "error" : undefined);
    sent.failed.concat(sent.warnings).slice(0, 3).forEach((line) => toast(line, "error"));
  }
  return (
    <>
      <h2 className="text-lg font-semibold">Your documents</h2>
      <p className="mb-4 mt-1 text-sm text-muted">Your CV, past cover letters, certificates, references or notes about your work (PDF, Word, text). Give whole folders if your documents are already sorted: Visaly reads every file inside, learns your facts and stories from them, and asks you about anything they leave out. Every CV and letter Visaly writes uses only facts from these.</p>
      <div onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
        onDrop={async (e) => { e.preventDefault(); setDrag(false); upload(await fromDrop(e.dataTransfer)); }}
        className={`flex flex-wrap items-center gap-2 rounded-2xl border-2 border-dashed p-4 ${drag ? "border-teal bg-teal-50/60" : "border-line"}`}>
        <button className="btn btn-primary" onClick={() => pick.current?.click()} disabled={!!busy}><FileUp className="size-4" />Upload files</button>
        <button className="btn btn-ghost" onClick={() => pickFolder.current?.click()} disabled={!!busy}><FolderUp className="size-4" />Upload folder</button>
        <span className="text-sm text-muted">{busy || "or drop files and folders here"}</span>
      </div>
      <input ref={pick} type="file" multiple accept=".pdf,.docx,.txt,.md" className="hidden" onChange={(e) => { upload(fromInput(e.target.files)); e.target.value = ""; }} />
      <input ref={pickFolder} type="file" className="hidden" {...{ webkitdirectory: "", directory: "" }} onChange={(e) => { upload(fromInput(e.target.files)); e.target.value = ""; }} />
      {existing.loading && !existing.data && <p className="mt-3 flex items-center gap-2 text-sm text-muted" role="status"><Spinner className="size-4" />Checking documents you already gave Visaly…</p>}
      {existing.error && !existing.data && <p className="mt-3 text-sm text-rose-700" role="alert">Visaly could not check your documents: {existing.error} <button type="button" className="font-semibold underline" onClick={existing.reload}>Try again</button></p>}
      {have.length > 0 && <ul className="mt-3 space-y-1 text-sm">{have.map((n) => <li key={n}><Check className="mr-1 inline size-3.5 text-emerald-600" aria-hidden />{n}</li>)}</ul>}
      {stuck && <p className="mt-4 rounded-xl bg-rose-50 p-3 text-sm text-rose-800" role="alert">{stuck}</p>}
      <div className="mt-5 flex flex-wrap items-center gap-3">
        <button className="btn btn-primary" disabled={!!busy || checking || have.length === 0} onClick={continueOn}
          title={have.length === 0 ? "Add at least your CV first." : undefined}>{checking ? "Checking…" : "Continue"}</button>
        {have.length === 0 && !existing.loading && <span className="text-sm text-muted">Add at least your CV first — then Continue opens.</span>}
        {!!busy && <span className="text-sm text-muted" role="status">{busy}</span>}
      </div>
    </>
  );
}

function Answers({ status, reload }: { status: SetupStatus; reload: () => void }) {
  const a = status.answers ?? {};
  const found = status.details?.found ?? {};
  const toast = useToast();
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
  const estimate = async () => {
    if (!form.target_countries.length) { toast("Pick your countries first", "error"); return; }
    try { await api("/fill/salary", { countries: form.target_countries }); reload(); } catch (e) { toast((e as Error).message, "error"); }
  };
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
            {pricing ? <><Spinner className="size-3.5" />Looking up market pay…</> : <><Sparkles className="size-4" />{status.salary ? "Estimate again" : "Estimate from market pay"}</>}</button>
          {status.fill?.salary?.state === "failed" && <span className="text-xs text-rose-700">{status.fill.salary.error}</span>}
        </div>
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
      <button className="btn btn-primary" disabled={busy} onClick={() => {
        setTried(true);
        if (!form.city.trim() || !form.target_countries.length
          || !form.role_families.length
          || !form.languages.some((l) => /^[A-Za-z]{2}$/.test(l.code.trim()))) return;
        save("/setup/answers", { ...form, salary_floor: Object.fromEntries(Object.entries(form.salary).filter(([, v]) => String(v).trim())) });
      }}>{busy ? "Saving…" : "Continue"}</button>
    </>
  );
}

function Writer({ reload }: { status: SetupStatus; reload: () => void }) {
  return (
    <>
      <h2 className="text-lg font-semibold">Your writer</h2>
      <p className="mb-4 mt-1 text-sm text-muted">Visaly writes with Codex (your ChatGPT plan) or Claude (your Claude plan): no API key, and your computer needs little memory. If one reaches its plan limit, Visaly uses the other, and the writer on this computer is the free backup. Pick one that says Ready; the others show what they need.</p>
      <WriterPicker onPicked={reload} />
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <button className="btn btn-primary" onClick={reload}>Continue</button>
        <span className="text-sm text-muted">Pick a writer that says Ready, then press Continue. If you just signed in, Continue checks again.</span>
      </div>
    </>
  );
}

function ProfileStep({ status, reload }: { status: SetupStatus; reload: () => void }) {
  const { busy, save } = useSave(reload);
  const running = status.build.state === "running";
  useEffect(() => { if (!running) return; const t = setInterval(reload, 3000); return () => clearInterval(t); }, [running, reload]);
  const d = status.draft;
  if (running) return (
    <>
      <h2 className="text-lg font-semibold">Your profile</h2>
      <p className="mt-2 flex items-center gap-3 text-sm" role="status"><Spinner label="Drafting your profile" />Your writer is reading your documents and drafting your profile. This takes a minute or two.</p>
    </>);
  if (!d) return (
    <>
      <h2 className="text-lg font-semibold">Your profile</h2>
      <p className="mb-4 mt-1 text-sm text-muted">Your writer reads your documents once and lists your roles and achievements. You check it; nothing is claimed that is not in your documents.</p>
      {status.build.state === "error" && <p className="mb-3 rounded-xl bg-rose-50 p-3 text-sm text-rose-800" role="alert">{status.build.error}</p>}
      <button className="btn btn-primary" disabled={busy} onClick={() => save("/setup/profile", {})}><Sparkles className="size-4" />Build my profile</button>
    </>
  );
  return (
    <>
      <h2 className="text-lg font-semibold">Is this you?</h2>
      <p className="mb-4 mt-1 text-sm text-muted">Every CV and letter is built only from this. If something is wrong or missing, add a document that says it right and build it again.</p>
      {status.build.state === "error" && <p className="mb-3 rounded-xl bg-rose-50 p-3 text-sm text-rose-800" role="alert">{status.build.error} The draft below is still here.</p>}
      <p className="font-medium">{d.name} · {d.city}</p>
      {!d.roles.length && <p className="mt-3 text-sm text-muted">No roles found yet. Add a document that lists your work, then build it again.</p>}
      {d.titles.length > 0 && <p className="mt-1 text-sm text-muted">Applying as: {d.titles.join(", ")}</p>}
      <div className="mt-4 space-y-3">{d.roles.map((r, i) => (
        <div key={i} className="rounded-xl bg-canvas p-3 text-sm">
          <div className="font-medium">{r.title} at {r.company} <span className="text-xs text-muted">{r.start} – {r.end ?? "now"}</span></div>
          <ul className="mt-1 list-disc pl-5 text-ink/80">{r.achievements.map((x, j) => <li key={j}>{x}</li>)}</ul>
        </div>))}</div>
      {d.other.length > 0 && <ul className="mt-3 list-disc pl-5 text-sm text-ink/80">{d.other.map((x, i) => <li key={i}>{x}</li>)}</ul>}
      <div className="mt-5 flex flex-wrap gap-2">
        <button className="btn btn-primary" disabled={busy} onClick={() => save("/setup/confirm", { digest: d.digest })}>Yes, this is right</button>
        <button className="btn btn-ghost" disabled={busy} onClick={() => save("/setup/profile", {})}>Build it again</button>
      </div>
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
function KnowledgeStep({ status, reload }: { status: SetupStatus; reload: () => void }) {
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
    catch (e) { toast((e as Error).message, "error"); }
    finally { setBuilding(false); }
  };
  // organised automatically once the profile is confirmed; started here if that did not happen
  useEffect(() => { if (known && !known.built && tasks && !job) build(); }, [known?.built, tasks === undefined]); // eslint-disable-line

  if (!known || running || !known.built) return (
    <>
      <h2 className="text-lg font-semibold">What Visaly knows about you</h2>
      <p className="mt-1 text-sm text-muted">Your writer is organising your documents into facts and stories: your results, the problems you solved, what you are good at. It takes a few minutes, once.</p>
      {(knownError || tasksError) && !known
        ? <div className="mt-4 rounded-xl bg-rose-50 p-3 text-sm text-rose-800" role="alert">
            Visaly could not load this: {knownError || tasksError}
            <button className="btn btn-ghost mt-2 min-h-10" onClick={() => { again(); reloadTasks(); }}>Try again</button></div>
        : job?.status === "failed"
        ? <div className="mt-4 rounded-xl bg-rose-50 p-3 text-sm text-rose-800" role="alert">{job.error}<button className="btn btn-ghost mt-2 min-h-10" disabled={building} onClick={build}>{building ? "Starting…" : "Try again"}</button></div>
        : <p className="mt-4 flex items-center gap-2 text-sm text-teal-800" role="status"><Spinner className="size-4" label="Organising your documents" />{job?.progress || "Organising your documents…"}</p>}
    </>
  );
  const facts = Object.values(known.facts ?? {}).flat();
  const confirm = async () => {
    setBusy(true);
    try { await api("/knowledge/confirm", {}); reload(); } catch (e) { toast((e as Error).message, "error"); } finally { setBusy(false); }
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
      <div className="mt-5 flex flex-wrap gap-2">
        <button className="btn btn-primary" disabled={busy} onClick={confirm}>{busy ? "Saving…" : "Yes, use this"}</button>
        <button className="btn btn-ghost" disabled={busy || building} onClick={build}>{building ? "Starting…" : "Organise it again"}</button>
      </div>
      {status.knowledge === "unconfirmed" && known.confirmed === false && known.unconfirmed ? <p className="mt-2 text-xs text-muted">{known.unconfirmed} items are new since you last looked.</p> : null}
    </>
  );
}

function Sending({ status, reload }: { status: SetupStatus; reload: () => void }) {
  const { busy, save } = useSave(reload);
  return (
    <>
      <h2 className="text-lg font-semibold">Sending applications</h2>
      <p className="mb-3 mt-1 text-sm text-muted">Visaly can send applications for you when every check passes, or prepare them for you to look at first. You can change this any time in Settings.</p>
      <blockquote className="mb-4 rounded-xl bg-canvas p-3 text-sm">{status.consent_text}</blockquote>
      <div className="flex flex-wrap gap-2">
        <button className="btn btn-primary" disabled={busy} onClick={() => save("/setup/sending", { auto: true })}>I agree: send for me</button>
        <button className="btn btn-ghost" disabled={busy} onClick={() => save("/setup/sending", { auto: false })}>Let me review first</button>
      </div>
    </>
  );
}
