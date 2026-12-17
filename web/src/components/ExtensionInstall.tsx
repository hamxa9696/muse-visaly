import { ArrowLeft, Check, Chrome, Copy, FolderOpen, MousePointerClick, Puzzle, RefreshCw } from "lucide-react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, useApi } from "../api";
import { Spinner, useToast } from "./ui";

type Profile = { directory: string; name: string };
type Status = {
  installed: boolean; installed_in_chosen: boolean; profiles: string[];
  chrome_profiles: Profile[]; chosen_profile: Profile | null;
  needs_profile_choice: boolean; developer_mode: boolean | null;
  paired: boolean; permission_state: string | null;
  system: "mac" | "windows" | "other"; store_url: string | null;
  staged_folder: string; chrome_found: boolean; honest_limit: string;
  launch_count?: number; diagnostics?: string;
  guide: { current: string | null; complete: boolean;
    steps: { key: string; state: string }[] };
};
type Placed = { mode: "store" | "unpacked" | "choose-profile";
  opened: boolean; already_open?: boolean; steps?: string[];
  staged_folder?: string; path_copied?: boolean; honest_limit?: string;
  chosen_profile?: Profile | null; chrome_profiles?: Profile[];
  pairing?: { port: number; code: string } };

const LABELS: Record<string, string> = {
  profile: "Your Chrome profile", developer: "Developer mode switch",
  load: "Load unpacked", folder: "Choose the folder",
  add: "Add to Chrome", pair: "Pair with Visaly",
  allow: "Allow on employer sites", done: "Done",
};

/** Guided Chrome-extension install: one click at a time, with an animated
 * picture of the exact Chrome control, in the person's own profile.
 *
 * Chrome opens ONLY from the one explicit button "Open Manage extensions
 * in my Chrome", exactly once per click on it, targeted at the chosen
 * profile (validated --profile-directory) so a running Chrome needs no
 * picker and no sign-in. Preparing, polling, auto-advance, check-again
 * and re-entering this screen never open Chrome. Steps advance on real
 * proof where Chrome exposes it; the one click Chrome cannot report
 * (Load unpacked) is confirmed by the person and labelled as such. */
export default function ExtensionInstall({ onChange }: { onChange?: () => void } = {}) {
  const { data, error, loading, reload } = useApi<Status>("/setup/extension", 3000);
  const toast = useToast();
  const reduce = useReducedMotion();
  const [busy, setBusy] = useState(false);
  const [placed, setPlaced] = useState<Placed | null>(null);
  const [started, setStarted] = useState(false);
  const [manual, setManual] = useState<Set<string>>(new Set());
  const [view, setView] = useState<string | null>(null);
  const copiedForFolder = useRef(false);

  const store = Boolean(data?.store_url);
  const order = useMemo(() => store
    ? ["profile", "add", "pair", "allow", "done"]
    : ["profile", "developer", "load", "folder", "pair", "allow", "done"],
  [store]);

  const done = useMemo(() => {
    const proof: Record<string, boolean> = {};
    for (const s of data?.guide.steps ?? []) proof[s.key] = s.state === "done";
    // Derive from the raw proof fields too, so the guide never stalls
    // on a stale or partial guide payload.
    if (data) {
      proof.profile = Boolean(data.chosen_profile) || !data.needs_profile_choice;
      proof.developer = proof.developer || data.developer_mode === true || data.installed;
      proof.load = proof.load || data.installed;
      proof.folder = proof.folder || data.installed;
      proof.pair = proof.pair || data.paired;
      proof.allow = proof.allow || data.permission_state === "granted";
      proof.done = Boolean(data.installed && data.paired
        && data.permission_state === "granted");
    }
    if (store) proof.add = Boolean(data?.installed);
    for (const key of manual) proof[key] = true;
    // Installed in the chosen profile proves the folder was chosen.
    if (data?.installed_in_chosen) { proof.developer = true; proof.load = true; proof.folder = true; }
    return proof;
  }, [data, manual, store]);

  const firstOpen = order.find((k) => !done[k]) ?? "done";
  const current = view && order.includes(view) ? view : firstOpen;
  const index = order.indexOf(current);

  // Auto-advance: when proof turns the viewed step done, follow it.
  const wasDone = useRef(false);
  useEffect(() => {
    if (done[current] && !wasDone.current && view === current && current !== "done") {
      const t = setTimeout(() => setView(null), reduce ? 0 : 900);
      return () => clearTimeout(t);
    }
    wasDone.current = Boolean(done[current]);
  }, [done, current, view, reduce]);

  // Entering the folder step re-copies the path (the clipboard may have
  // been overwritten). Copying opens nothing — no Chrome, no file window.
  useEffect(() => {
    if (current !== "folder") { copiedForFolder.current = false; return; }
    if (copiedForFolder.current) return;
    copiedForFolder.current = true;
    api("/setup/extension/copy-path", {}).catch(() => undefined);
  }, [current]);

  if (!data) return (
    <section aria-label="Add Visaly to Chrome" className="card mb-4 p-5">
      <h2 className="flex items-center gap-2 text-lg font-semibold">
        <Puzzle className="size-5 text-teal" />Add Visaly to your Chrome</h2>
      <p className="mt-2 flex items-center gap-2 text-sm text-muted" role="status">
        {loading ? <><Spinner className="size-4" />Visaly is checking Chrome…</>
          : <>Visaly could not check Chrome just now{error ? `: ${error}` : ""}.</>}
      </p>
      {!loading && <button className="btn btn-primary mt-3" onClick={() => reload()}>Check again</button>}
    </section>
  );

  const complete = Boolean(done.done);
  const showGuide = started || complete || data.needs_profile_choice
    || (data.installed && !complete) || (data.launch_count ?? 0) > 0
    || data.developer_mode === true;


  // Prepare only: stage, copy the folder path, remember the profile,
  // fetch the pairing code. This never opens Chrome.
  const prepare = async (body: Record<string, unknown>) => {
    if (busy) return;
    setBusy(true);
    try {
      const result = await api<Placed>("/setup/extension/place", body);
      setPlaced(result); setStarted(true); setView(null);
      onChange?.(); await reload();
      toast(result.mode === "choose-profile"
        ? "Pick your Chrome profile first — nothing has opened yet"
        : "Ready. Chrome has not opened yet — the next step shows the one button that opens it", "ok");
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setBusy(false); }
  };

  // The ONE explicit button that opens Chrome, once per click.
  const openChrome = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const result = await api<{ opened: boolean; chosen_profile?: Profile | null;
        error?: string }>("/setup/extension/open", { explicit_open: true });
      setStarted(true);
      onChange?.(); await reload();
      toast(result.opened
        ? `Chrome opened at Manage extensions${result.chosen_profile ? ` in your “${result.chosen_profile.name}” profile` : ""} — follow the picture below`
        : result.error ?? "Chrome did not open", result.opened ? "ok" : "error");
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setBusy(false); }
  };

  const copyPath = async () => {
    try {
      const result = await api<{ copied: boolean; staged_folder: string }>(
        "/setup/extension/copy-path", {});
      if (!result.copied && navigator.clipboard) {
        await navigator.clipboard.writeText(result.staged_folder);
      }
      toast("Folder path copied again — paste it in the folder window", "ok");
    } catch (e) { toast((e as Error).message, "error"); }
  };

  const copyDiagnostics = async () => {
    const text = data.diagnostics ?? "No diagnostics yet.";
    try {
      await navigator.clipboard.writeText(text);
      toast("Diagnostics copied — paste them to whoever is helping you. No emails or history are in them.", "ok");
    } catch { toast(text, "ok"); }
  };

  const checkAgain = async () => { await reload(); onChange?.(); };
  const confirm = (key: string) =>
    setManual((prev) => new Set(prev).add(key));

  return (
    <section aria-label="Add Visaly to Chrome" className="card mb-4 p-5">
      <h2 className="flex items-center gap-2 text-lg font-semibold">
        <Puzzle className="size-5 text-teal" />Add Visaly to your Chrome</h2>
      <p className="mt-1 text-sm text-muted">
        This lets Visaly fill forms in your own Chrome, where you are already
        signed in. Chrome opens only when you click the one button that
        says so, in the profile you already use — no new browser, no
        “which profile?” question. Chrome then asks for a few clicks only
        you can make; Visaly shows <strong>one at a time</strong>, with an
        animated picture of exactly where to go and what to click.
      </p>

      {complete ? (
        <p className="mt-3 flex items-center gap-2 rounded-xl bg-emerald-50 p-3 text-sm text-emerald-800" role="status">
          <Check className="size-4" />Visaly is in your Chrome
          {data.chosen_profile ? ` (“${data.chosen_profile.name}” profile)` : ""},
          paired, and allowed on employer sites. Forms fill as they open.
        </p>
      ) : !showGuide && (
        <>
          {data.chosen_profile && (
            <p className="mt-3 rounded-xl bg-canvas p-3 text-sm">
              Visaly will use your <strong>“{data.chosen_profile.name}”</strong> Chrome
              profile — the one you already use. Nothing opens until you
              click the button that says so.
            </p>)}
          {!data.chrome_found && (
            <p className="mt-2 text-sm text-rose-700">
              Google Chrome was not found on this computer yet. Install Chrome first.</p>)}
          <div className="mt-4 flex flex-wrap gap-2">
            <button className="btn btn-primary" disabled={busy || !data.chrome_found}
              onClick={() => prepare({})}>
              {busy ? <><Spinner className="size-4" />Getting ready…</>
                : <><Chrome className="size-4" />Start — show me the clicks</>}
            </button>
            <button className="btn btn-ghost" onClick={checkAgain}>Check again</button>
          </div>
        </>
      )}

      {showGuide && !complete && (
        <div className="mt-4" data-guide-step={current}>
          <div className="flex items-center justify-between gap-3">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted">
              Step {index + 1} of {order.length} · {LABELS[current]}</p>
            <p className="text-xs text-muted" role="status">
              Visaly checks by itself — this moves on when the click is done.</p>
          </div>
          <ol className="mt-2 flex flex-wrap gap-1.5" aria-label="Chrome set-up progress">
            {order.map((key, i) => (
              <li key={key}>
                <button type="button" disabled={i > index && !done[key]}
                  onClick={() => setView(key)} aria-current={key === current ? "step" : undefined}
                  className={`chip h-7 px-2.5 text-xs transition ${key === current
                    ? "bg-teal-600 text-white"
                    : done[key] ? "bg-emerald-50 text-emerald-800 ring-1 ring-emerald-200"
                      : "bg-white text-muted ring-1 ring-line"}`}>
                  {done[key] && key !== current ? <Check className="size-3" /> : null}
                  {LABELS[key]}
                </button>
              </li>))}
          </ol>
          <div className="mt-2 h-2 overflow-hidden rounded-full bg-canvas ring-1 ring-inset ring-line"
            role="progressbar" aria-valuenow={Math.round(((index) / (order.length - 1)) * 100)}
            aria-valuemin={0} aria-valuemax={100} aria-label="Chrome set-up progress">
            <motion.div className="h-full rounded-full brand-gradient"
              animate={{ width: `${(index / (order.length - 1)) * 100}%` }}
              transition={reduce ? { duration: 0 } : { type: "spring", stiffness: 90, damping: 20 }} />
          </div>

          <AnimatePresence mode="wait" initial={false}>
            <motion.div key={current}
              initial={reduce ? false : { opacity: 0, x: 24 }}
              animate={{ opacity: 1, x: 0 }}
              exit={reduce ? undefined : { opacity: 0, x: -24 }}
              transition={{ duration: reduce ? 0 : 0.25, ease: "easeOut" }}>
              <GuideStep step={current} data={data} placed={placed} busy={busy}
                onPickProfile={(p) => prepare({ profile_directory: p.directory })}
                onConfirm={confirm} onCheck={checkAgain}
                onGetPairing={() => prepare({})}
                onOpenChrome={openChrome} onCopyPath={copyPath} />
            </motion.div>
          </AnimatePresence>

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <button className="btn btn-ghost" disabled={index === 0}
              onClick={() => setView(order[Math.max(0, index - 1)])}>
              <ArrowLeft className="size-4" />Back</button>
            <button className="btn btn-ghost" onClick={checkAgain}>
              <RefreshCw className="size-4" />I did it — check again</button>
            {data.chosen_profile && data.chrome_profiles.length > 1
              && current !== "profile" && (
              <button className="btn btn-ghost text-sm" onClick={() => setView("profile")}>
                Use a different Chrome profile</button>)}
          </div>
          <div className="mt-4 rounded-xl bg-canvas p-3 text-sm">
            <p><strong>If Chrome asks which profile to use, or asks you to
              sign in:</strong> close that window. Do not sign in. Come back
              to this Visaly page — your chosen profile is already running,
              and the button above opens Manage extensions in it.</p>
            <button className="btn btn-ghost mt-2 text-sm" onClick={copyDiagnostics}>
              <Copy className="size-4" />Copy diagnostics to send for help</button>
            <span className="ml-2 text-xs text-muted">
              Profile names and the times Visaly opened Chrome only — no
              emails, cookies or history.</span>
          </div>
          <p className="mt-3 text-xs text-muted">{data.honest_limit}</p>
        </div>
      )}
    </section>
  );
}

function GuideStep({ step, data, placed, busy, onPickProfile, onConfirm,
  onCheck, onGetPairing, onOpenChrome, onCopyPath }: {
  step: string; data: Status; placed: Placed | null; busy: boolean;
  onPickProfile: (p: Profile) => void; onConfirm: (k: string) => void;
  onCheck: () => void; onGetPairing: () => void;
  onOpenChrome: () => void; onCopyPath: () => void;
}) {
  const profileName = data.chosen_profile?.name;
  if (step === "profile") return (
    <div className="mt-4">
      <h3 className="text-base font-semibold">Which Chrome profile do you use for job sites?</h3>
      <p className="mt-1 text-sm text-muted">
        Pick it once. Nothing opens when you pick — the next step has the
        one button that opens Manage extensions in exactly this profile,
        so Chrome will not ask you to choose. Visaly remembers it.</p>
      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        {data.chrome_profiles.map((p) => (
          <button key={p.directory} type="button" disabled={busy}
            onClick={() => onPickProfile(p)}
            className="flex items-center gap-3 rounded-2xl bg-white p-4 text-left ring-1 ring-line transition hover:ring-teal-400 focus-visible:ring-2 focus-visible:ring-teal-500">
            <span aria-hidden="true" className="flex size-11 shrink-0 items-center justify-center rounded-full brand-gradient text-lg font-bold text-white">
              {p.name.trim().charAt(0).toUpperCase() || "?"}</span>
            <span className="min-w-0">
              <span className="block truncate font-semibold">{p.name}</span>
              <span className="block text-xs text-muted">
                {data.chosen_profile?.directory === p.directory
                  ? "Chosen last time — click to keep using this one"
                  : "Click to choose this profile"}</span>
            </span>
          </button>))}
      </div>
      {data.chrome_profiles.length === 0 && (
        <p className="mt-3 text-sm text-muted">
          No Chrome profiles found yet. Open Chrome once, then press
          “I did it — check again”.</p>)}
    </div>
  );

  if (step === "developer") return (
    <StepShell title="Go to Manage extensions, turn ON “Developer mode”"
      body={<>First, get to the right page. Click the button below and
        Visaly opens it for you{profileName ? <> in your <strong>“{profileName}”</strong> profile</> : null}.
        Or do it yourself in Chrome: click the <strong>⋮ menu at the top
        right</strong>, then <strong>Extensions</strong>, then
        <strong> Manage extensions</strong>. (Or click the address bar, type
        <strong> chrome://extensions</strong>, and press Return.)
        On the <strong>Manage extensions</strong> page, turn ON the
        <strong> “Developer mode” switch in the top right corner</strong>.
        Watch the animated picture: frame 1 is the route there, frame 2 is
        the switch. It is just a switch Chrome asks for until Visaly is in
        the Chrome Web Store — you are not becoming a developer, and you
        can turn it off again afterwards.</>}
      picture={<RoutePicture />}>
      <OpenChromeButton busy={busy} onOpenChrome={onOpenChrome} />
      <Waiting text="Visaly is watching for the switch…" />
      {data.developer_mode === null && (
        <ManualConfirm label="I turned it on"
          note="Chrome does not always tell Visaly about this switch, so you can confirm it yourself."
          onConfirm={() => onConfirm("developer")} />)}
    </StepShell>
  );

  if (step === "load") return (
    <StepShell title="Click “Load unpacked”"
      body={<>You are on the <strong>Manage extensions</strong> page, and
        three buttons appeared at its <strong>top left</strong> when you
        turned Developer mode on. Click the first one:
        <strong> “Load unpacked”</strong>. A folder window opens next —
        that is expected, and the next step shows exactly what to do in it.</>}
      picture={<ChromePicture highlight="load" />}>
      <ManualConfirm label="I clicked “Load unpacked”"
        note="Chrome cannot tell Visaly about this click, so confirm it here and Visaly shows the next one."
        onConfirm={() => onConfirm("load")} />
      <OpenChromeButton busy={busy} onOpenChrome={onOpenChrome} />
    </StepShell>
  );

  if (step === "folder") return (
    <StepShell title="Choose the one folder called Visaly-extension"
      body={<><strong>This is not an upload. There is no file to pick, and
        nothing to look for inside the window.</strong> You are choosing
        <strong> one folder called Visaly-extension</strong>, and Visaly
        has already copied where it lives.
        {data.system === "mac"
          ? <> In the folder window: press <strong>⌘ Cmd + Shift + G</strong>,
              paste, press <strong>Return</strong> so the
              Visaly-extension folder is highlighted, then click
              <strong> Select ONCE</strong>. Do not double-click the folder
              and do not look inside it.</>
          : data.system === "windows"
            ? <> In the folder window: paste into the
                <strong> folder box at the bottom</strong>, then click
                <strong> Select Folder ONCE</strong>. Do not double-click
                the folder and do not look inside it.</>
            : <> Paste the copied path, then click <strong>Select ONCE</strong>.
                Do not double-click the folder and do not look inside it.</>}
        {" "}Watch the animated picture — it shows each moment in order.</>}
      picture={<FolderSequence system={data.system}
        path={placed?.staged_folder ?? data.staged_folder} />}>
      <button className="btn btn-primary" onClick={onCopyPath}>
        <Copy className="size-4" />Copy folder path again</button>
      <Waiting text="Visaly is watching for itself to appear in Chrome…" />
      <button className="btn btn-ghost" onClick={onCheck}>Check again</button>
    </StepShell>
  );

  if (step === "add") return (
    <StepShell title="Click “Add to Chrome”"
      body={<>Click the button below to open Visaly's Chrome Web Store
        page{profileName ? <> in your <strong>“{profileName}”</strong> profile</> : null},
        then click <strong>“Add to Chrome”</strong>, then
        <strong> “Add extension”</strong> when Chrome asks.</>}
      picture={<ChromePicture highlight="add" />}>
      <OpenChromeButton busy={busy} onOpenChrome={onOpenChrome} />
      <Waiting text="Visaly is watching for itself to appear in Chrome…" />
    </StepShell>
  );

  if (step === "pair") return (
    <StepShell title="Paste this pairing code in Chrome"
      body={<>Visaly opened its set-up page in Chrome. Paste the code below
        there and click <strong>Save</strong>. It proves the extension is
        talking to Visaly on this computer — the code never leaves it.</>}
      picture={<PairPicture />}>
      {placed?.pairing ? (
        <p className="text-sm">Pairing code:{" "}
          <code className="select-all rounded bg-canvas px-2 py-1 font-semibold">
            {placed.pairing.code}</code>
          <span className="block text-xs text-muted">Port {placed.pairing.port}.</span></p>
      ) : (
        <button className="btn btn-primary" disabled={busy} onClick={onGetPairing}>
          {busy ? <Spinner className="size-4" /> : null}Show my pairing code</button>)}
      <Waiting text="Visaly is listening for the extension to say hello…" />
    </StepShell>
  );

  if (step === "allow") return (
    <StepShell title="Click “Allow Visaly on employer sites”"
      body={<>On Visaly's set-up page in Chrome, click
        <strong> “Allow Visaly on employer sites”</strong>, then click
        <strong> Allow</strong> when Chrome asks. This lets Visaly fill forms
        as they open. You can turn it off any time in Chrome.</>}
      picture={<AllowPicture />}>
      <Waiting text="Visaly is watching for Chrome's Allow…" />
      <button className="btn btn-ghost" onClick={onCheck}>I did it — check again</button>
    </StepShell>
  );

  return (
    <StepShell title="Done — Visaly is in your Chrome"
      body={<>Visaly is installed{profileName ? <> in your <strong>“{profileName}”</strong> profile</> : null},
        paired, and allowed on employer sites. Forms fill as they open;
        you always check and press Submit yourself.</>}
      picture={<DonePicture />}><></></StepShell>
  );
}

function StepShell({ title, body, picture, children }: {
  title: string; body: ReactNode; picture: ReactNode; children: ReactNode;
}) {
  return (
    <div className="mt-4">
      <h3 className="flex items-center gap-2 text-base font-semibold">
        <MousePointerClick className="size-5 text-teal" />{title}</h3>
      <p className="mt-1 text-sm text-muted">{body}</p>
      <div className="mt-3">{picture}</div>
      <div className="mt-3 flex flex-wrap items-center gap-2">{children}</div>
    </div>
  );
}

function Waiting({ text }: { text: string }) {
  return <p className="flex items-center gap-2 text-sm text-muted" role="status">
    <Spinner className="size-4" />{text}</p>;
}

function ManualConfirm({ label, note, onConfirm }: {
  label: string; note: string; onConfirm: () => void;
}) {
  return (
    <span className="flex flex-wrap items-center gap-2">
      <button className="btn btn-primary" onClick={onConfirm}>{label}</button>
      <span className="text-xs text-muted">{note}</span>
    </span>
  );
}

/** The one explicit button that opens Chrome. Nothing else in this
 * guide launches the browser. */
function OpenChromeButton({ busy, onOpenChrome }: {
  busy: boolean; onOpenChrome: () => void;
}) {
  return (
    <button className="btn btn-primary" disabled={busy} onClick={onOpenChrome}>
      {busy ? <Spinner className="size-4" /> : <Chrome className="size-4" />}
      Open Manage extensions in my Chrome</button>
  );
}

/** Cycles animated frames; reduced motion shows frame controls only. */
function useFrame(count: number, ms = 3000) {
  const reduce = useReducedMotion();
  const [frame, setFrame] = useState(0);
  useEffect(() => {
    if (reduce) return;
    const t = setInterval(() => setFrame((f) => (f + 1) % count), ms);
    return () => clearInterval(t);
  }, [count, ms, reduce]);
  return { frame, setFrame, reduce };
}

function FrameTabs({ labels, frame, setFrame }: {
  labels: string[]; frame: number; setFrame: (n: number) => void;
}) {
  return (
    <div className="mt-2 flex flex-wrap gap-1.5" role="tablist"
      aria-label="Animated picture frames">
      {labels.map((label, i) => (
        <button key={label} type="button" role="tab"
          aria-selected={frame === i} onClick={() => setFrame(i)}
          className={`chip h-7 px-2.5 text-xs ${frame === i
            ? "bg-teal-600 text-white" : "bg-white text-muted ring-1 ring-line"}`}>
          {i + 1}. {label}</button>))}
    </div>
  );
}

/** Frame 1: the route — ⋮ menu → Extensions → Manage extensions.
 * Frame 2: Manage extensions page, Developer mode top right corner. */
function RoutePicture() {
  const { frame, setFrame, reduce } = useFrame(2);
  return (
    <div data-route-frame={frame}>
      <motion.div key={frame}
          initial={reduce ? false : { opacity: 0, x: 18 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ duration: reduce ? 0 : 0.3 }}>
          {frame === 0 ? (
            <WindowFrame title="Any Chrome page" url="Click the address bar, type chrome://extensions, press Return">
              <div className="relative min-h-72 rounded-xl bg-white p-4 ring-1 ring-[#e8eaed]">
                <p className="text-sm text-[#5f6368]">
                  In Chrome, look at the <strong>top right corner</strong>:</p>
                <div className="absolute right-3 top-3 flex items-center gap-2">
                  <span aria-hidden="true" className="flex size-7 items-center justify-center rounded-full bg-teal-600 text-[10px] font-bold text-white">You</span>
                  <Highlight><span className="flex size-8 items-center justify-center rounded-full text-lg text-[#3c4043] ring-1 ring-[#dadce0]">⋮</span></Highlight>
                </div>
                <div className="absolute right-3 top-14 w-60 rounded-xl bg-white p-2 shadow-lg ring-1 ring-[#dadce0]">
                  <p className="px-2 py-1.5 text-sm text-[#80868b]">New tab</p>
                  <p className="px-2 py-1.5 text-sm text-[#80868b]">History</p>
                  <Highlight className="w-full">
                    <span className="block w-full rounded-lg bg-[#e8f0fe] px-2 py-1.5 text-left text-sm font-medium text-[#202124]">
                      Extensions&nbsp;&nbsp;›</span>
                  </Highlight>
                  <div className="ml-4 mt-1 rounded-lg bg-[#f8f9fa] p-1 ring-1 ring-[#e8eaed]">
                    <Highlight className="w-full">
                      <span className="block w-full rounded-md bg-white px-2 py-1.5 text-left text-sm font-semibold text-[#1a73e8]">
                        Manage extensions</span>
                    </Highlight>
                  </div>
                  <p className="px-2 py-1.5 text-sm text-[#80868b]">Settings</p>
                </div>
                <p className="mt-16 max-w-52 text-sm text-[#3c4043]">
                  Click <strong>⋮</strong>, then <strong>Extensions</strong>,
                  then <strong>Manage extensions</strong>.</p>
              </div>
            </WindowFrame>
          ) : (
            <div>
              <p className="mb-2 text-sm text-muted">
                Now you are on the <strong>Manage extensions</strong> page.
                The switch is in its <strong>top right corner</strong>:</p>
              <ChromePicture highlight="developer" />
            </div>
          )}
      </motion.div>
      <FrameTabs labels={["⋮ menu → Extensions → Manage extensions",
        "Developer mode, top right corner"]}
        frame={frame} setFrame={setFrame} />
    </div>
  );
}

/** Pulsing ring + moving cursor on the exact control. Reduced motion
 * keeps a still, clearly outlined highlight. */
function Highlight({ children, className = "" }: { children: ReactNode; className?: string }) {
  const reduce = useReducedMotion();
  return (
    <span className={`relative inline-flex ${className}`}>
      <motion.span aria-hidden="true"
        className="pointer-events-none absolute -inset-1.5 rounded-xl ring-[3px] ring-teal-500"
        animate={reduce ? undefined : { scale: [1, 1.07, 1], opacity: [1, 0.55, 1] }}
        transition={{ duration: 1.4, repeat: Infinity, ease: "easeInOut" }} />
      {children}
      <motion.span aria-hidden="true" className="pointer-events-none absolute -bottom-4 -right-3 text-teal-700"
        animate={reduce ? undefined : { x: [6, 0, 6], y: [6, 0, 6] }}
        transition={{ duration: 1.4, repeat: Infinity, ease: "easeInOut" }}>
        <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor">
          <path d="M5 3l14 7-6.5 1.5L9 18z" /></svg>
      </motion.span>
    </span>
  );
}

function WindowFrame({ title, url = "chrome://extensions", children }: { title: string; url?: string; children: ReactNode }) {
  return (
    <figure aria-label={`Picture of ${title}`} className="overflow-hidden rounded-2xl bg-white shadow-sm ring-1 ring-line">
      <div className="flex items-center gap-2 bg-[#dee1e6] px-3 py-2">
        <span aria-hidden="true" className="flex gap-1.5">
          <i className="size-2.5 rounded-full bg-[#f28b82]" />
          <i className="size-2.5 rounded-full bg-[#fdd663]" />
          <i className="size-2.5 rounded-full bg-[#81c995]" /></span>
        <span className="rounded-t-lg bg-white px-3 py-1 text-xs text-[#3c4043]">{title}</span>
      </div>
      <div className="flex items-center gap-2 border-b border-[#e8eaed] px-3 py-1.5">
        <span className="text-[#5f6368]">← → ⟳</span>
        <span className="flex-1 truncate rounded-full bg-[#f1f3f4] px-3 py-1 text-xs text-[#3c4043]">
          {url}</span>
        <span aria-hidden="true" className="flex size-6 items-center justify-center rounded-full bg-teal-600 text-[10px] font-bold text-white">You</span>
      </div>
      <div className="bg-[#f8f9fa] p-4">{children}</div>
    </figure>
  );
}

function Toggle({ on }: { on: boolean }) {
  return (
    <span aria-hidden="true" className={`relative inline-flex h-5 w-9 items-center rounded-full transition ${on ? "bg-[#1a73e8]" : "bg-[#bdc1c6]"}`}>
      <span className={`absolute size-4 rounded-full bg-white shadow transition-all ${on ? "left-[18px]" : "left-0.5"}`} />
    </span>
  );
}

/** Faithful chrome://extensions page: heading, Developer mode switch at
 * the top right, Load unpacked / Pack / Update at the top left. */
function ChromePicture({ highlight }: { highlight: "developer" | "load" | "add" }) {
  if (highlight === "add") return (
    <WindowFrame title="Visaly form filler — Chrome Web Store">
      <div className="flex items-center gap-3 rounded-xl bg-white p-4 ring-1 ring-[#e8eaed]">
        <span className="flex size-12 items-center justify-center rounded-xl brand-gradient text-white">
          <Puzzle className="size-6" /></span>
        <span className="min-w-0 flex-1">
          <span className="block font-semibold text-[#202124]">Visaly form filler</span>
          <span className="block text-xs text-[#5f6368]">Fills forms Visaly prepared. Never presses Submit.</span>
        </span>
        <Highlight><span className="rounded-full bg-[#1a73e8] px-4 py-2 text-sm font-medium text-white">Add to Chrome</span></Highlight>
      </div>
    </WindowFrame>
  );
  const devOn = highlight === "load";
  return (
    <WindowFrame title="Extensions">
      <div className="flex items-center justify-between gap-3">
        <span className="text-lg text-[#202124]">Extensions</span>
        <span className="flex items-center gap-2 text-sm text-[#3c4043]">
          Developer mode
          {highlight === "developer"
            ? <Highlight><Toggle on={false} /></Highlight>
            : <Toggle on={devOn} />}
        </span>
      </div>
      {devOn && (
        <div className="mt-3 flex flex-wrap gap-2">
          <Highlight><span className="rounded-full bg-white px-3 py-1.5 text-sm text-[#1a73e8] ring-1 ring-[#dadce0]">Load unpacked</span></Highlight>
          <span className="rounded-full bg-white px-3 py-1.5 text-sm text-[#1a73e8] ring-1 ring-[#dadce0]">Pack extension</span>
          <span className="rounded-full bg-white px-3 py-1.5 text-sm text-[#1a73e8] ring-1 ring-[#dadce0]">Update</span>
        </div>)}
      <div className="mt-4 grid gap-2 sm:grid-cols-2" aria-hidden="true">
        {["Your other extensions", "Another extension"].map((name, i) => (
          <div key={name} className="rounded-xl bg-white p-3 ring-1 ring-[#e8eaed]">
            <p className="text-sm font-medium text-[#202124]">{i === 0 && !devOn ? "Your extensions live here" : name}</p>
            <p className="mt-1 text-xs text-[#5f6368]">
              {i === 0 && !devOn ? "Visaly will appear here after the next clicks." : "Details · Remove"}</p>
          </div>))}
      </div>
    </WindowFrame>
  );
}

/** Animated folder sequence that kills the "upload" misunderstanding:
 * frame 1 the window (nothing to upload), frame 2 paste the copied
 * path, frame 3 the one folder highlighted, Select clicked ONCE. */
function FolderSequence({ system, path }: { system: string; path: string }) {
  const mac = system === "mac";
  const { frame, setFrame, reduce } = useFrame(3);
  const selectLabel = mac ? "Select" : "Select Folder";
  return (
    <div data-folder-frame={frame}>
      <motion.div key={frame}
          initial={reduce ? false : { opacity: 0, x: 18 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ duration: reduce ? 0 : 0.3 }}>
          <figure aria-label="Animated picture of the folder window"
            className="overflow-hidden rounded-2xl bg-white shadow-sm ring-1 ring-line">
            <div className="flex items-center gap-2 bg-[#dee1e6] px-3 py-2 text-xs text-[#3c4043]">
              <FolderOpen className="size-4" />
              {mac ? "Select the extension directory" : "Select Folder"}
              <span className="ml-auto font-semibold text-teal-800">
                Not an upload — no file to pick</span>
            </div>
            <div className="bg-[#f8f9fa] p-4">
              {frame === 0 && (
                <div className="rounded-xl bg-white p-4 ring-1 ring-[#e8eaed]">
                  <p className="text-sm text-[#3c4043]">
                    This window looks empty because it is waiting for a
                    <strong> folder</strong>, not a file. There is nothing
                    to upload and nothing to find inside it.</p>
                  <p className="mt-2 text-sm text-[#3c4043]">
                    {mac
                      ? <>Press <strong>⌘ Cmd + Shift + G</strong> on your
                          keyboard. A small box appears.</>
                      : <>Look at the <strong>folder box at the bottom</strong>
                          of the window.</>}</p>
                  {mac && (
                    <p className="mt-3 flex gap-1.5" aria-hidden="true">
                      {["⌘ Cmd", "Shift", "G"].map((key) => (
                        <span key={key} className="rounded-md bg-[#f1f3f4] px-2.5 py-1.5 text-sm font-medium text-[#202124] ring-1 ring-[#dadce0]">{key}</span>))}
                    </p>)}
                </div>)}
              {frame === 1 && (
                <div className="rounded-xl bg-white p-3 ring-1 ring-[#e8eaed]">
                  <p className="text-xs text-[#5f6368]">
                    {mac ? <>Paste — Visaly already copied this. Then press <strong>Return</strong>.</>
                      : <>Paste — Visaly already copied this into the folder box.</>}</p>
                  <Highlight className="mt-2 w-full">
                    <span className="block w-full truncate rounded-lg bg-[#f1f3f4] px-3 py-2 text-left text-sm text-[#202124]">{path}</span>
                  </Highlight>
                  <p className="mt-2 text-xs text-muted">
                    Clipboard overwritten? Use “Copy folder path again” below.</p>
                </div>)}
              {frame === 2 && (
                <div className="rounded-xl bg-white p-3 ring-1 ring-[#e8eaed]">
                  <Highlight className="w-full">
                    <span className="flex w-full items-center gap-2 rounded-lg bg-[#e8f0fe] px-3 py-2 text-left text-sm font-semibold text-[#202124]">
                      <FolderOpen className="size-5 text-[#1a73e8]" />
                      Visaly-extension
                      <span className="ml-auto text-xs font-normal text-[#5f6368]">highlighted — this one folder</span>
                    </span>
                  </Highlight>
                  <p className="mt-3 text-sm text-[#3c4043]">
                    Click <strong>{selectLabel} ONCE</strong>. Do not
                    double-click the folder. Do not open it or look inside it.</p>
                  <p className="mt-3 text-right text-sm">
                    <span className="mr-2 rounded-md px-3 py-1.5 ring-1 ring-[#dadce0]">Cancel</span>
                    <Highlight><span className="rounded-md bg-[#1a73e8] px-3 py-1.5 font-medium text-white">{selectLabel}</span></Highlight>
                  </p>
                </div>)}
            </div>
          </figure>
      </motion.div>
      <FrameTabs labels={["The window — not an upload",
        mac ? "Cmd+Shift+G, paste, Return" : "Paste in the folder box",
        `Folder highlighted — ${selectLabel} once`]}
        frame={frame} setFrame={setFrame} />
    </div>
  );
}

function PairPicture() {
  return (
    <WindowFrame title="Visaly pairing" url="Visaly set-up page in Chrome">
      <div className="rounded-xl bg-white p-4 ring-1 ring-[#e8eaed]">
        <p className="font-semibold text-[#202124]">Step 1 — Pair with Visaly on this computer</p>
        <div className="mt-3 flex flex-wrap items-end gap-2">
          <label className="text-xs text-[#5f6368]">Port
            <span className="mt-1 block rounded-lg bg-[#f1f3f4] px-3 py-2 text-sm text-[#202124]">8765</span></label>
          <label className="min-w-44 flex-1 text-xs text-[#5f6368]">Pairing code
            <Highlight className="mt-1 w-full">
              <span className="block w-full rounded-lg bg-[#f1f3f4] px-3 py-2 text-sm text-[#80868b]">Paste the code here</span>
            </Highlight></label>
          <span className="rounded-full bg-[#1a73e8] px-4 py-2 text-sm font-medium text-white">Save and test</span>
        </div>
      </div>
    </WindowFrame>
  );
}

function AllowPicture() {
  return (
    <WindowFrame title="Visaly pairing" url="Visaly set-up page in Chrome">
      <div className="relative rounded-xl bg-white p-4 pb-24 ring-1 ring-[#e8eaed]">
        <p className="font-semibold text-[#202124]">Step 2 — Allow Visaly on employer sites</p>
        <p className="mt-1 text-sm text-[#5f6368]">Forms fill as they open. You can turn this off any time.</p>
        <div className="mt-3">
          <Highlight><span className="rounded-full bg-[#1a73e8] px-4 py-2 text-sm font-medium text-white">
            Allow Visaly on employer sites</span></Highlight>
        </div>
        <div aria-hidden="true" className="absolute bottom-3 right-3 w-56 rounded-xl bg-white p-3 shadow-lg ring-1 ring-[#dadce0]">
          <p className="text-xs text-[#3c4043]">“Visaly form filler” wants to read and change data on employer sites.</p>
          <p className="mt-2 text-right text-sm">
            <span className="mr-2 text-[#1a73e8]">Cancel</span>
            <span className="font-medium text-[#1a73e8]">Allow</span></p>
        </div>
      </div>
    </WindowFrame>
  );
}

function DonePicture() {
  const reduce = useReducedMotion();
  return (
    <WindowFrame title="Extensions">
      <div className="flex items-center gap-3 rounded-xl bg-white p-4 ring-1 ring-[#e8eaed]">
        <motion.span initial={reduce ? false : { scale: 0.6, opacity: 0 }}
          animate={{ scale: 1, opacity: 1 }}
          transition={{ type: "spring", stiffness: 160, damping: 14 }}
          className="flex size-12 items-center justify-center rounded-full bg-emerald-500 text-white">
          <Check className="size-6" /></motion.span>
        <span>
          <span className="block font-semibold text-[#202124]">Visaly form filler</span>
          <span className="block text-xs text-[#5f6368]">On · paired · allowed on employer sites</span>
        </span>
        <span className="ml-auto"><Toggle on /></span>
      </div>
    </WindowFrame>
  );
}
