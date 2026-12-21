import { Check, Chrome, Copy, FolderOpen, Puzzle } from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import { useEffect, useState, type ReactNode } from "react";
import { api, plainError, useApi } from "../api";
import ActionButton from "./ActionButton";
import { Spinner, useToast } from "./ui";

type Profile = { directory: string; name: string };
type Status = {
  installed: boolean; installed_in_chosen: boolean; profiles: string[];
  chrome_profiles: Profile[]; chosen_profile: Profile | null;
  needs_profile_choice: boolean; developer_mode: boolean | null;
  paired: boolean; paired_ever?: boolean; paired_fresh?: boolean;
  paired_at?: string | null; paired_build?: string | null;
  permission_state: string | null;
  system: "mac" | "windows" | "other"; store_url: string | null;
  staged_folder: string; chrome_found: boolean; honest_limit: string;
  folder_ready?: boolean; folder_name?: string; folder_where?: string;
  launch_count?: number; diagnostics?: string;
  expected_build?: string; seen_build?: string | null;
  server_build?: string | null;
  build_mismatch?: boolean; repair_needed?: boolean;
  staged_builds?: { where: string; exists: boolean;
    build: string; current: boolean }[];
  guide: { current: string | null; complete: boolean;
    steps: { key: string; state: string }[] };
  pairing?: { port: number; code: string } | null;
  installed_disabled?: boolean;
  readiness?: { state: string; ready: boolean; forward: boolean;
    warning: boolean; next_action: string };
};
type Placed = { mode: "store" | "unpacked" | "choose-profile";
  opened: boolean; already_open?: boolean; steps?: string[];
  staged_folder?: string; path_copied?: boolean; honest_limit?: string;
  folder_ready?: boolean; folder_name?: string; folder_where?: string;
  error?: unknown; expected_build?: string;
  chosen_profile?: Profile | null; chrome_profiles?: Profile[];
  pairing?: { port: number; code: string } };

const PICTURES = [
  ["extensions", "Both buttons"],
  ["folder-ready", "Your folder"],
  ["route", "Find the page"],
  ["developer", "Developer mode"],
  ["load", "Load unpacked"],
  ["folder", "Pick the folder"],
  ["pair", "Paste the code"],
  ["allow", "Allow"],
] as const;
type PictureKey = typeof PICTURES[number][0];

/** ONE guide screen. Short lines, one action list with live proof,
 * and still pictures the person switches between by clicking tabs.
 * Pictures NEVER swap by themselves — no timers, no rotation — so
 * nothing disappears while they are reading. The only movement is a
 * gentle pulsing ring on the exact control in the chosen picture.
 *
 * Chrome opens ONLY from the explicit "Open Manage extensions in my
 * Chrome" button, once per click, in the chosen profile. Preparing,
 * polling, proof and re-entering never open or close Chrome. Every
 * browser launch Visaly makes anywhere is recorded with time, caller
 * and arguments for the help-report button. */
export default function ExtensionInstall({ onChange, onContinue, embedded = false }:
  { onChange?: () => void; onContinue?: () => void; embedded?: boolean } = {}) {
  const [finished, setFinished] = useState(false);
  const { data, error, loading, reload } = useApi<Status>(
    "/setup/extension", finished ? 0 : 3000);  // done: stop polling
  const toast = useToast();
  const [busy, setBusy] = useState("");
  const [helpText, setHelpText] = useState<string | null>(null);
  const [placed, setPlaced] = useState<Placed | null>(null);
  const [loadConfirmed, setLoadConfirmed] = useState(false);
  const [picture, setPicture] = useState<PictureKey | null>(null);
  const [codeCopied, setCodeCopied] = useState(false);
  const [prepareError, setPrepareError] = useState<string | null>(null);
  const [repairSteps, setRepairSteps] = useState<string[] | null>(null);
  const [openError, setOpenError] = useState<string | null>(null);
  const [showGuide, setShowGuide] = useState(false);

  const store = Boolean(data?.store_url);
  const installedAny = Boolean(data?.installed);
  // Installed in another profile is not installed for this person.
  const installed = data?.chosen_profile
    ? Boolean(data.installed_in_chosen) : installedAny;
  const wrongProfile = Boolean(data?.chosen_profile && installedAny && !installed);
  const paired = Boolean(data?.paired_fresh ?? data?.paired);
  const pairedEver = Boolean(data?.paired_ever ?? data?.paired);
  const perm = data?.permission_state;
  const granted = perm === "granted";
  const permDecided = ["granted", "partial-https", "partial-tabs",
    "declined", "revoked"].includes(perm ?? "");
  const developerOn = data?.developer_mode === true || installed;
  const folderReady = Boolean(data?.folder_ready) || installed;
  // ONE readiness definition from the backend (Bit 56): a stale
  // folder copy or build mismatch warns, it never traps the person
  // on this page with no Continue.
  const allDone = data?.readiness ? data.readiness.ready
    : installed && paired && permDecided;
  const forward = data?.readiness ? data.readiness.forward : installed;
  useEffect(() => { if (allDone && !showGuide) setFinished(true); },
    [allDone, showGuide]);
  useEffect(() => { if (allDone) onChange?.(); }, [allDone]);

  // Default picture chosen ONCE when data first arrives. After that,
  // only the person's own tab clicks change it — proof arriving while
  // they read must never swap the picture under them.
  useEffect(() => {
    if (!data || picture !== null) return;
    setPicture(store ? "route" : "extensions");
  }, [data, picture, store, folderReady, developerOn, installed, paired]);

  const pairingCode = (data?.pairing ?? placed?.pairing)?.code?.trim() ?? "";
  const copyCode = async () => {
    const code = pairingCode;
    if (!code) {
      toast("No code to copy yet. Click “Show my code” first.", "error");
      return;
    }
    try {
      await navigator.clipboard.writeText(code);
      // Prove the clipboard holds the code (length only in words,
      // never the code in a log). Read-back can be refused by the
      // browser; then say so plainly and select the code instead
      // of claiming a success we cannot prove.
      let readBack: string | null = null;
      try { readBack = await navigator.clipboard.readText(); }
      catch { readBack = null; }
      if (readBack !== null && readBack.trim() !== code) {
        setCodeCopied(false);
        toast("Copy did not stick — the clipboard holds something else. Select the code above and copy it yourself.", "error");
        return;
      }
      if (readBack === null) {
        setCodeCopied(false);
        toast("Visaly could not prove the copy. The code is shown above — select it, copy it, then paste it in the extension.", "error");
        return;
      }
      setCodeCopied(true);
      toast("Code copied and checked. Paste it in the extension page in Chrome.", "ok");
    } catch {
      setCodeCopied(false);
      toast("Copy did not work. Select the code above and copy it yourself.", "error");
    }
  };
  const codeBox = pairingCode ? (
    <span className="block">
      <span className="mb-1 block text-sm font-semibold">
        Your code — from the Visaly app</span>
      <span className="flex flex-wrap items-center gap-3">
        <code data-pairing-code className="select-all rounded-lg bg-teal-50 px-3 py-2 font-mono text-base font-bold tracking-wide ring-2 ring-teal-500">
          {pairingCode}</code>
        <button className="btn btn-ghost h-10 px-4 text-sm" onClick={copyCode}>
          <Copy className="size-4" />{codeCopied ? "Copied — copy again" : "Copy the code"}</button>
      </span>
      <span className="mt-1 block text-sm text-muted">
        If the extension box is empty, paste this code there and
        click “Check and save code” — even if this step says Done.</span>
    </span>) : (
    <button className="btn btn-ghost h-10 px-4 text-sm" disabled={!!busy}
      onClick={() => prepare({})}>Show my code</button>);

  const shell = embedded ? "" : "card mb-4 p-5";
  if (!data) return (
    <section aria-label="Add Visaly to Chrome" className={shell}>
      {!embedded && <h2 className="text-xl font-bold">Add Visaly to Chrome</h2>}
      <p className="mt-2 flex items-center gap-2 text-sm" role="status">
        {loading ? <><Spinner className="size-5" />Visaly is checking Chrome…</>
          : <>Visaly could not check Chrome just now.</>}
      </p>
      {!loading && <button className="btn btn-solid mt-4 h-10 px-4 text-sm"
        onClick={() => reload()}>Check again</button>}
    </section>
  );

  if (allDone && !showGuide) return (
    <section aria-label="Add Visaly to Chrome" className={shell}>
      <h2 className="flex items-center gap-2 text-lg font-bold">
        <Check className="size-5 text-emerald-600" aria-hidden />Done</h2>
      <p className="mt-2 text-sm">✓ Done. Visaly is in your Chrome
        {data.chosen_profile ? ` (“${data.chosen_profile.name}”)` : ""}
        {" "}{granted || perm === "partial-https"
          ? "and can work on employer sites (secure sites)."
          : "and you chose “Fill this tab” instead of Allow. That works, one form at a time."}</p>
      {perm === "partial-https" && <p className="mt-1 text-sm text-muted">Tab names are off, which is fine.</p>}
      {data.server_build && (
        <p className="mt-1 text-sm text-muted" role="status">
          ✓ Visaly app build {data.server_build} is answering
          on this computer.</p>)}
      <div className="mt-4">{codeBox}</div>
      <div className="mt-4 flex flex-wrap gap-2">
        {onContinue && (
          <button className="btn btn-solid h-10 px-4 text-sm"
            onClick={onContinue}>
            Add your CV and documents →</button>)}
        <button className="btn btn-ghost h-10 px-4 text-sm" disabled={loading}
          onClick={() => { setFinished(false); reload(); }}>
          {loading ? "Checking…" : "Check again"}</button>
        <ActionButton className="btn btn-ghost h-10 px-4 text-sm"
          pendingLabel="Opening Chrome…"
          showError={false}
          onError={(e) => toast(e.userMessage, "error")}
          action={async () => {
            const result = await api<{ opened: boolean; already_open?: boolean; error?: unknown }>(
              "/setup/extension/open", { explicit_open: true });
            onChange?.(); await reload();
            if (!result.opened && !result.already_open) {
              throw new Error(plainError(
                result.error, "Chrome did not open. Try again."));
            }
            toast("Chrome is open. Do the next step.");
          }}>
          <Chrome className="size-5" />Open Manage extensions in my Chrome</ActionButton>
        {data.chrome_profiles.length > 1 && (
          <button className="btn btn-ghost h-10 px-4 text-sm"
            onClick={() => { setFinished(false); setShowGuide(true); }}>
            Change Chrome profile</button>)}
      </div>
      {data.repair_needed && (
        <p role="status" className="mt-3 rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-900 ring-1 ring-inset ring-amber-200">
          One older Visaly-extension folder copy is still on this
          computer. Visaly works; repair it when you can from
          “Change Chrome profile” below. It does not block you.</p>)}
      {openError && <p role="alert" className="mt-3 rounded-xl bg-rose-50 px-4 py-3 text-sm text-rose-800 ring-1 ring-inset ring-rose-200">{openError}</p>}
    </section>
  );

  if (!data.chrome_found && !installed) return (
    <section aria-label="Add Visaly to Chrome" className={shell}>
      <h2 className="text-lg font-bold">Install Google Chrome first</h2>
      <p className="mt-2 text-sm">Chrome is not on this computer yet. Visaly's extension lives in Chrome, so this step needs it.</p>
      <ol className="mt-3 list-decimal space-y-1 pl-5 text-sm">
        <li>Download Chrome from <a className="font-semibold text-teal-800 underline" href="https://www.google.com/chrome/" target="_blank" rel="noreferrer">google.com/chrome</a>.</li>
        <li>Install it and open it once.</li>
        <li>Come back here and check again.</li>
      </ol>
      {error && <p className="mt-3 text-sm text-rose-700" role="alert">Visaly could not check just now: {error}</p>}
      <button className="btn btn-solid mt-4 h-10 px-4 text-sm" disabled={loading}
        onClick={() => reload()}>{loading ? "Checking…" : "I installed Chrome — check again"}</button>
    </section>
  );

  // Prepare only: make the folder, remember the profile and code.
  // This never opens Chrome.
  const prepare = async (body: Record<string, unknown>) => {
    if (busy) return;
    setBusy("working");
    try {
      const result = await api<Placed>("/setup/extension/place", body);
      setPlaced(result);
      onChange?.(); await reload();
    } catch (e) {
      toast((e as Error).message, "error");
      // The profile choice may have saved before staging failed:
      // reload so the picker shows the truth, not a dead click.
      onChange?.(); await reload();
    }
    finally { setBusy(""); }
  };

  // The ONE explicit button that opens Chrome, once per click.
  const openChrome = async () => {
    if (busy === "opening") return;
    setBusy("opening"); setOpenError(null);
    try {
      const result = await api<{ opened: boolean; already_open?: boolean; error?: unknown }>(
        "/setup/extension/open", { explicit_open: true });
      if (!result.opened && !result.already_open) {
        setOpenError(plainError(result.error, "Chrome did not open. Try again."));
      }
      toast(result.opened || result.already_open
        ? "Chrome is open. Do the next step."
        : plainError(result.error, "Chrome did not open. Try again."),
        result.opened || result.already_open ? "ok" : "error");
      onChange?.(); await reload();
    } catch (e) {
      setOpenError((e as Error).message);
      toast((e as Error).message, "error");
      onChange?.(); await reload();
    }
    finally { setBusy(""); }
  };

  const copyExtensionsAddress = async () => {
    try {
      await navigator.clipboard.writeText("chrome://extensions");
      toast("Copied. Paste it in Chrome's address bar, then press Enter.", "ok");
    } catch {
      toast("Copy did not work. Type chrome://extensions in Chrome's address bar.", "error");
    }
  };

  const copyForPaste = async () => {
    if (busy) return;
    setBusy("copy-path");
    try {
      const result = await api<{ copied: boolean; staged_folder: string }>(
        "/setup/extension/copy-path", {});
      let copied = result.copied;
      if (!copied && navigator.clipboard) {
        try { await navigator.clipboard.writeText(result.staged_folder); copied = true; }
        catch { copied = false; }
      }
      toast(copied
        ? (data.system === "mac"
          ? "Copied. Now press Cmd+V in the window."
          : "Copied. Now press Ctrl+V in the bottom box.")
        : `Copy did not work. Pick the folder named Visaly-extension in Downloads yourself.`,
        copied ? "ok" : "error");
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setBusy(""); }
  };

  // Step 1: make the folder on this computer, visibly. No download,
  // no upload, Chrome never opens.
  const prepareFolder = async () => {
    if (busy) return;
    setBusy("working"); setPrepareError(null);
    try {
      const result = await api<Placed>("/setup/extension/prepare-folder", {});
      if (result.folder_ready) {
        setPlaced((old) => ({ ...(old ?? { mode: "unpacked", opened: false }),
          ...result }));
        toast("✓ Your folder is ready.", "ok");
      } else {
        setPrepareError(plainError(result.error,
          "Visaly could not make the folder. Try again."));
      }
      onChange?.(); await reload();
    } catch (e) {
        setPrepareError("Visaly could not make the folder. Try again, "
        + "or copy the help report.");
      toast((e as Error).message, "error");
    } finally { setBusy(""); }
  };

  // Only his click opens a file window, folder selected, so he can
  // see Visaly-extension exists before Chrome asks for it.
  const showFolder = async () => {
    if (busy) return;
    setBusy("show-folder");
    try {
      const result = await api<{ opened: boolean; error?: unknown }>(
        "/setup/extension/show-folder", { explicit_show: true });
      toast(result.opened
        ? "Look — Visaly-extension is highlighted."
        : plainError(result.error, "The folder window did not open."),
        result.opened ? "ok" : "error");
      await reload();
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setBusy(""); }
  };

  // One-click repair: restage EVERY Visaly-extension folder, open
  // Manage extensions, show the exact remove + Load unpacked clicks.
  const repair = async () => {
    if (busy) return;
    setBusy("working");
    try {
      const result = await api<Placed>("/setup/extension/repair",
        { explicit_repair: true });
      setPlaced(result);
      setRepairSteps(result.steps ?? null);
      toast(result.opened
        ? "Chrome is open. Do the repair clicks below."
        : plainError(result.error, "Do the repair clicks below."),
        result.opened || result.already_open ? "ok" : "error");
      onChange?.(); await reload();
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setBusy(""); }
  };

  const copyHelpReport = async () => {
    const text = data.diagnostics ?? "No help report yet.";
    try {
      await navigator.clipboard.writeText(text);
      setHelpText(null);
      toast("Copied. Send it to the person helping you.", "ok");
    } catch {
      setHelpText(text);
      toast("Copy did not work. The help report is shown below — select it and copy it yourself.", "error");
    }
  };

  const mac = data.system === "mac";
  const selectLabel = mac ? "Select" : "Select Folder";
  const profileName = data.chosen_profile?.name;

  type Row = { key: string; title: string; line: string; lines?: string[];
    help?: string;
    state: "done" | "next" | "todo"; action?: ReactNode };
  const rows: Row[] = [];
  const push = (row: Omit<Row, "state"> & { done: boolean }) => {
    const state = row.done ? "done"
      : rows.every((r) => r.state === "done") ? "next" : "todo";
    rows.push({ ...row, state });
  };

  if (!store) {
    push({ key: "prepare", title: "Click “Get the folder ready”",
      line: folderReady
        ? "✓ Your folder is ready."
        : "Visaly makes a folder in your Downloads. It is named Visaly-extension.",
      done: folderReady,
      action: (
        <span className="flex flex-wrap items-center gap-2">
          <button className={folderReady ? "btn btn-ghost h-10 px-4 text-sm"
              : "btn btn-solid h-10 px-4 text-sm"}
            disabled={!!busy} onClick={prepareFolder}>
            {busy ? <Spinner className="size-5" />
              : <FolderOpen className="size-5" />}
            {folderReady ? "Make the folder again" : "Get the folder ready"}</button>
          {folderReady && (
            <button className="btn btn-ghost h-10 px-4 text-sm"
              onClick={showFolder}>
              <FolderOpen className="size-4" />
              Show me the folder</button>)}
          {prepareError && (
            <span role="alert" className="flex flex-wrap items-center gap-2 text-sm font-semibold text-red-700">
              {prepareError}
              <button className="btn btn-ghost h-10 px-3 text-sm"
                onClick={copyHelpReport}>
                <Copy className="size-4" />Copy help report</button>
            </span>)}
        </span>) });
  }

  // The profile choice is always visible, never a one-time question
  // that vanishes: several profiles = pick (and change) here; one
  // profile = proof of which one opens; none seen = plain words and
  // a check-again, never a silent refusal to open Chrome.
  if (data.chrome_profiles.length > 1) {
    push({ key: "profile", title: "Pick your Chrome profile",
      line: data.chosen_profile
        ? `✓ You picked “${data.chosen_profile.name}”. Visaly opens that profile. Pick another below to change it.`
        : "Which profile do you use for job sites? Pick it — Visaly opens that one.",
      done: Boolean(data.chosen_profile),
      action: (
        <span className="mt-2 grid gap-2 sm:grid-cols-2">
          {data.chrome_profiles.map((p) => {
            const picked = data.chosen_profile?.directory === p.directory;
            return (
            <button key={p.directory} type="button" disabled={!!busy}
              aria-pressed={picked}
              onClick={() => prepare({ profile_directory: p.directory })}
              className={`flex min-h-16 items-center gap-3 rounded-2xl bg-white p-3 text-left ring-1 transition hover:ring-teal-400 focus-visible:ring-2 focus-visible:ring-teal-500 ${picked ? "ring-2 ring-teal-600" : "ring-line"}`}>
              <span aria-hidden="true" className="flex size-8 shrink-0 items-center justify-center rounded-full bg-teal-700 text-sm font-bold text-white">
                {p.name.trim().charAt(0).toUpperCase() || "?"}</span>
              <span className="min-w-0">
                <span className="block truncate text-sm font-semibold">{p.name}</span>
                <span className="block text-sm text-muted">{p.directory}</span>
                {picked && <span className="block text-sm font-medium text-teal-800">✓ Picked — this one opens</span>}
              </span>
            </button>); })}
        </span>) });
  } else if (data.chrome_profiles.length === 1) {
    push({ key: "profile", title: "Your Chrome profile",
      line: `✓ Visaly found one Chrome profile: “${data.chrome_profiles[0].name}”. That is the one that opens.`,
      done: true });
  } else if (data.chrome_found) {
    push({ key: "profile", title: "Pick your Chrome profile",
      line: "Visaly cannot see your Chrome profiles yet, so it will not guess and open the wrong one. Open Chrome yourself once, then check again — your profiles will be listed here to pick from.",
      done: false,
      action: (
        <button className="btn btn-ghost h-10 px-4 text-sm" disabled={loading}
          onClick={() => reload()}>
          {loading ? "Checking…" : "I opened Chrome — check again"}</button>) });
  }

  push({ key: "open",
    title: store ? "Click “Open Visaly in the Chrome Web Store”"
      : "Open Manage extensions",
    line: data.installed_disabled
      ? "Visaly is in Chrome but turned OFF there. Open Manage extensions and turn Visaly ON."
      : installed ? `✓ Chrome proof: Visaly is in ${profileName ? `your “${profileName}” profile` : "Chrome"}.`
      : wrongProfile ? `Visaly is in a different Chrome profile, not “${profileName}”. Open this profile and add it here.`
      : developerOn ? "✓ Chrome proof: Developer mode is on in this profile."
      : profileName ? `Your “${profileName}” profile opens.`
      : "Chrome opens.",
    help: store ? undefined
      : "Or in Chrome: three-dot ⋮ menu (top right) → Extensions → Manage extensions. Or type chrome://extensions in the address bar.",
    done: developerOn || installed,
    action: (
      <span className="flex flex-wrap gap-2">
        <button className="btn btn-solid h-10 px-4 text-sm" disabled={!!busy}
          onClick={openChrome}>
          {busy ? <Spinner className="size-4" /> : <Chrome className="size-4" />}
          {store ? "Open Visaly in the Chrome Web Store"
            : "Open Manage extensions in my Chrome"}</button>
        {!store && (
          <button className="btn btn-ghost h-10 px-4 text-sm"
            onClick={copyExtensionsAddress}>
            <Copy className="size-4" />Copy chrome://extensions</button>)}
      </span>) });

  if (store) {
    push({ key: "add", title: "Click “Add to Chrome”",
      line: installed ? "✓ Done. Visaly is in Chrome."
        : wrongProfile ? "Visaly is in a different profile. Add it in this profile too."
        : "Then click “Add extension”.", done: installed });
  } else {
    push({ key: "developer", title: "Turn ON “Developer mode”",
      line: developerOn ? "✓ Done. Developer mode is ON."
        : "Top right corner. It only reveals the next button — you are not becoming a developer.",
      done: developerOn });
    push({ key: "load", title: "Click “Load unpacked”",
      line: installed ? "✓ Done. Visaly is in Chrome."
        : loadConfirmed ? "You said a window opened. Visaly ticks this when Chrome adds the folder."
        : "Top left. A window opens. The button appears once Developer mode is on.",
      done: installed,
      action: !installed && !loadConfirmed ? (
        <button className="btn btn-ghost h-10 px-4 text-sm"
          onClick={() => { setLoadConfirmed(true); }}>
          A folder window opened</button>) : undefined });
    push({ key: "folder", title: "Click Downloads on the left. Pick Visaly-extension",
      line: installed ? "✓ Done. Chrome added Visaly."
        : wrongProfile ? `Visaly is in a different profile. Pick Visaly-extension here too, then click “${selectLabel}”.`
        : `Pick the folder named Visaly-extension. Click “${selectLabel}” one time.`,
      help: installed ? undefined : mac
        ? "Can't see it? Press Cmd+Shift+G, then Cmd+V, then Return."
        : "Can't see it? Press Ctrl+V in the bottom box, then Enter.",
      done: installed,
      action: installed ? undefined : (
        <button className="btn btn-ghost h-10 px-4 text-sm" onClick={copyForPaste}>
          <Copy className="size-4" />Copy for {mac ? "Cmd+V" : "Ctrl+V"}</button>) });
  }

  push({ key: "pair",
    title: "Copy the code from the Visaly app. Paste it in the extension.",
    line: paired ? "✓ Done. Your code worked. The code stays below in case the extension box is empty."
      : pairedEver ? "Your code worked before, but that proof is old — the extension may have been reinstalled with an empty box. Paste the code below again."
      : "Your code is below. Paste it in the extension page, then click “Check and save code”.",
    lines: paired ? undefined : [
      ...(pairedEver ? ["Your code worked before, but that proof is old — the extension may have been reinstalled with an empty box. Paste the code below again."] : []),
      "The Visaly app shows you a code here on this screen.",
      "The code is in the box below.",
      "Click “Copy the code”.",
      "Go to the extension page. Chrome opened it for you.",
      "Paste the code in the box there. Click “Check and save code”.",
      "Then pin Visaly: puzzle-piece icon (top right of Chrome) → pin."],
    done: paired,
    action: codeBox });

  push({ key: "allow", title: "Click “Allow Visaly on employer sites”",
    line: granted ? "✓ Done. Visaly can work on employer sites (secure sites)."
      : perm === "partial-https" ? "✓ Done. Visaly can work on secure employer sites. Tab names are off, which is fine."
      : permDecided ? "✓ Done. You chose “Fill this tab” instead of Allow. That works, one form at a time."
      : "Then click Allow. So Visaly can fill forms in your Chrome. You always press Submit yourself. Or choose “Fill this tab” in the extension — that is a valid choice too.",
    done: permDecided,
    action: permDecided ? undefined : (
      <button className="btn btn-solid h-10 px-4 text-sm"
        disabled={busy === "opening"} onClick={openChrome}>
        {busy === "opening" ? <Spinner className="size-5" />
          : <Chrome className="size-5" />}
        Open Chrome to Allow</button>) });

  push({ key: "waiting", title: "Visaly ticks this itself",
    line: installed && paired && permDecided
      ? "✓ Done. Chrome answered — Visaly is in your Chrome."
      : "Waiting… Visaly is watching Chrome and will tick this row the moment the extension answers. No need to come back and confirm.",
    done: installed && paired && permDecided });

  const shown = picture ?? "extensions";
  const preRows = rows.filter((r) => r.key === "prepare" || r.key === "profile");
  const stepRows = rows.filter((r) => r.key !== "prepare" && r.key !== "profile");

  const renderRow = (row: Row, number: number | null) => (
    <li key={row.key} data-row={row.key} data-state={row.state}
      className={`flex items-start gap-3 py-3 ${row.state === "todo" ? "opacity-70" : ""}`}>
      <span aria-hidden="true"
        className={`mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full text-[13px] font-bold ${row.state === "done"
          ? "bg-emerald-700 text-white"
          : row.state === "next" ? "bg-teal-700 text-white"
          : "bg-canvas text-muted ring-1 ring-line"}`}>
        {row.state === "done" ? <Check className="size-4" />
          : row.key === "waiting" ? <Spinner className="size-4" />
          : number ?? <span className="size-1.5 rounded-full bg-current" />}</span>
      <div className="min-w-0 flex-1">
        <p className="text-[15px] font-semibold leading-snug">{row.title}</p>
        {row.lines
          ? row.lines.map((line) => (
              <p key={line} className="mt-0.5 text-sm leading-relaxed text-ink/80">{line}</p>))
          : <p className="mt-0.5 text-sm leading-relaxed text-ink/80">{row.line}</p>}
        {row.help && <p className="mt-0.5 text-sm leading-relaxed text-muted">{row.help}</p>}
        {row.action && (row.state === "todo"
          && !["profile", "open", "pair", "allow"].includes(row.key)
          ? <fieldset disabled className="mt-2">
              <legend className="mb-2 text-xs font-medium text-muted">Do the step above first — this opens after it.</legend>
              {row.action}
            </fieldset>
          : <div className="mt-2">{row.action}</div>)}
      </div>
    </li>);

  return (
    <section aria-label="Add Visaly to Chrome" className={shell}
      data-guide="one-screen">
      {!embedded && (
        <h2 className="flex items-center gap-2 text-xl font-bold">
          <Puzzle className="size-5 text-teal" />Add Visaly to Chrome</h2>)}
      <p className="text-sm text-muted">
        About 1 minute. Do these in order — Visaly ticks each one itself.</p>
      <div className="mt-2 flex flex-wrap gap-2">
        <button className="btn btn-ghost h-10 px-4 text-sm"
          disabled={busy === "opening"} onClick={openChrome}>
          {busy === "opening" ? <Spinner className="size-4" />
            : <Chrome className="size-4" />}Open Chrome</button>
        {forward && onContinue && (
          <button className="btn btn-solid h-10 px-4 text-sm"
            onClick={onContinue}>
            Add your CV and documents →</button>)}
        {allDone && showGuide && (
          <button className="btn btn-ghost h-10 px-4 text-sm"
            onClick={() => setShowGuide(false)}>
            Back to Done</button>)}
      </div>
      {forward && !allDone && (
        <p className="mt-2 text-sm text-muted" role="status">
          Visaly is in Chrome. Add your CV and documents next, and
          finish the ticked steps above any time — nothing here
          can trap you on this page.</p>)}
      {data.server_build && (
        <p className="mt-1 text-xs text-muted" role="status">
          ✓ Visaly app build {data.server_build} is answering
          on this computer. The extension must match it.</p>)}

      {error && (
        <p role="alert" className="mt-3 rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-900 ring-1 ring-inset ring-amber-200">
          Visaly could not check Chrome just now, so the ticks below may be out of date.{" "}
          <button type="button" className="font-semibold underline" onClick={() => reload()}>Check again</button>
        </p>)}
      {(data.repair_needed || repairSteps) && (
        <div role="status" className="mt-3 rounded-xl bg-amber-50 p-4 ring-1 ring-amber-300">
          <p className="text-sm font-semibold">
            {data.build_mismatch && data.seen_build
              ? "Chrome is running an old copy of Visaly."
              : "The Visaly-extension folder copy is old."}</p>
          <p className="mt-1 text-sm">
            That is why buttons can do nothing or stay on “Checking…”.
            This app expects build {data.expected_build ?? "the new one"}
            {data.seen_build ? `; Chrome last answered as ${data.seen_build}` : ""}.
            Repair fixes every Visaly-extension folder on this computer,
            then opens Chrome for the clicks only you can make.</p>
          <button className="btn btn-solid mt-3 h-10 px-4 text-sm"
            disabled={!!busy} onClick={repair}>
            {busy ? <Spinner className="size-4" /> : <Puzzle className="size-4" />}
            Repair Visaly in Chrome</button>
          {repairSteps && (
            <ol className="mt-3 list-decimal space-y-1 pl-5 text-sm">
              {repairSteps.map((step) => <li key={step}>{step}</li>)}
            </ol>)}
          <p className="mt-2 text-xs text-muted">
            Fixed when the extension page top says
            “Build {data.expected_build ?? ""} · buttons ready ✓”.</p>
        </div>)}

      {openError && (
        <p role="alert" className="mt-3 rounded-xl bg-rose-50 px-4 py-3 text-sm text-rose-800 ring-1 ring-inset ring-rose-200">
          {openError}</p>)}

      {preRows.length > 0 && (
        <ol className="mt-2 divide-y divide-line border-b border-line">
          {preRows.map((row) => renderRow(row, null))}
        </ol>)}

      <div className="mt-2 grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
        <ol className="divide-y divide-line">
          {stepRows.map((row, i) => renderRow(row, i + 1))}
        </ol>

        <div className="lg:sticky lg:top-4">
          <p className="text-xs font-bold uppercase tracking-wide text-teal-800">
            Picture — match this to your Chrome</p>
          <figure data-picture={shown}
            aria-label="Picture showing where to click in Chrome"
            className="mt-2 overflow-hidden rounded-xl ring-1 ring-line">
            <figcaption className="bg-teal-700 px-3 py-2 text-[13px] font-bold text-white">
              {({ extensions: "PICTURE — Developer mode top right (step 2), Load unpacked top left (step 3)",
                  "folder-ready": "PICTURE — this folder is in your Downloads",
                  route: store ? "PICTURE — Add to Chrome in the Chrome Web Store" : "PICTURE — find Manage extensions in Chrome",
                  developer: "PICTURE — turn Developer mode ON, top right",
                  load: "PICTURE — click Load unpacked, top left",
                  folder: `PICTURE — pick Visaly-extension, then click ${selectLabel}`,
                  pair: "PICTURE — code in the Visaly app → box in the extension page → Check and save code",
                  allow: "PICTURE — Allow Visaly on employer sites",
                } as Record<string, string>)[shown]}</figcaption>
            <div aria-hidden="true" className="pointer-events-none select-none">
              {shown === "extensions" && <ChromeExtensionsPicture />}
              {shown === "folder-ready" && <FolderReadyPicture mac={mac} />}
              {shown === "route" && <RoutePicture />}
              {shown === "developer" && <ChromePicture highlight="developer" />}
              {shown === "load" && <ChromePicture highlight="load" />}
              {shown === "folder" && <SelectPicture mac={mac} />}
              {shown === "pair" && <PairPicture />}
              {shown === "allow" && <AllowPopupPicture />}
            </div>
          </figure>
          <p className="mt-2 text-[13px] leading-relaxed text-muted">
            The rings show the exact buttons. The picture never changes by itself.
            Click a name below to see another.</p>
          <div className="mt-2 flex flex-wrap gap-1.5" role="group"
            aria-label="Pictures — click to see each one">
            {PICTURES.filter(([key]) => !store
              || ["route", "pair", "allow"].includes(key)).map(([key, label]) => (
              <button key={key} type="button" aria-pressed={shown === key}
                onClick={() => setPicture(key)}
                className={`min-h-9 rounded-full px-3 text-[13px] font-semibold ring-1 transition ${shown === key
                  ? "bg-teal-700 text-white ring-teal-600"
                  : "bg-white text-ink ring-line hover:ring-teal-400"}`}>
                {label}</button>))}
          </div>
        </div>
      </div>

      {helpText && (
        <label className="mt-4 block text-sm font-semibold">Help report — select and copy it
          <textarea readOnly value={helpText} rows={8}
            className="mt-2 w-full rounded-xl bg-white p-3 text-sm ring-1 ring-line"
            onFocus={(e) => e.currentTarget.select()} />
        </label>)}
      <details className="mt-4 rounded-xl bg-canvas p-4">
        <summary className="cursor-pointer text-sm font-semibold">
          {store ? "“Add to Chrome” did nothing?" : "“Load unpacked” did nothing?"}</summary>
        {store ? (
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
          <li>Are you in the Chrome profile you picked?</li>
          <li>Did Chrome ask “Add extension”? Click <strong>Add extension</strong>.</li>
          <li>If Chrome asks you to sign in: close that window. Do not sign in. Come back here.</li>
        </ul>) : (
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
          <li>Are you on <strong>Manage extensions</strong>?
            The page title says “Extensions”.</li>
          <li>Is <strong>Developer mode ON</strong>?
            Top right. The switch is blue.</li>
          <li>Did a window open <strong>behind Chrome</strong>?
            Look at the bottom of your screen.</li>
          <li>Click <strong>Load unpacked</strong> in Chrome, top left.
            The picture cannot be clicked.</li>
          <li>If Chrome asks you to sign in:
            close that window. Do not sign in. Come back here.</li>
        </ul>)}
        <div className="mt-3 flex flex-wrap gap-2">
          <button className="btn btn-ghost h-10 px-4 text-sm" disabled={!!busy}
            onClick={openChrome}>
            <Chrome className="size-4" />{store ? "Open Visaly in the Chrome Web Store" : "Open Manage extensions in my Chrome"}</button>
          <button className="btn btn-ghost h-10 px-4 text-sm"
            onClick={copyHelpReport}>
            <Copy className="size-4" />Copy help report</button>
          <button className="btn btn-ghost h-10 px-4 text-sm"
            onClick={() => { reload(); onChange?.(); }}>Check again</button>
        </div>
        <p className="mt-2 text-xs text-muted">
          The help report says every time Visaly opened Chrome.
          No emails. No passwords.</p>
      </details>

      <details className="mt-2 text-sm">
        <summary className="cursor-pointer font-semibold text-teal-800 underline">
          Why do I click these?</summary>
        <p className="mt-2 max-w-xl leading-relaxed">
          Chrome makes you click these yourself. No program can add
          itself to Chrome.{store
            ? " You add Visaly from the Chrome Web Store in your own profile."
            : " Developer mode is only a switch. You are not becoming a developer. Visaly made the Visaly-extension folder in your Downloads. You pick that folder, and Chrome adds Visaly."}
          {" "}Allow lets Visaly fill forms for you on secure employer
          sites. You can turn Allow off any time, or use “Fill this
          tab” instead. You always press Submit yourself.</p>
      </details>
    </section>
  );
}

/** Pulsing ring + cursor on the exact control. Reduced motion: still. */
function Highlight({ children, className = "" }: {
  children: ReactNode; className?: string;
}) {
  const reduce = useReducedMotion();
  return (
    <span className={`relative inline-flex ${className}`}>
      <motion.span aria-hidden="true"
        className="pointer-events-none absolute -inset-1.5 rounded-xl ring-[3px] ring-teal-500"
        animate={reduce ? undefined : { scale: [1, 1.06, 1], opacity: [1, 0.6, 1] }}
        transition={{ duration: 1.6, repeat: Infinity, ease: "easeInOut" }} />
      {children}
      <motion.span aria-hidden="true"
        className="pointer-events-none absolute -bottom-4 -right-3 text-teal-700"
        animate={reduce ? undefined : { x: [5, 0, 5], y: [5, 0, 5] }}
        transition={{ duration: 1.6, repeat: Infinity, ease: "easeInOut" }}>
        <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor">
          <path d="M5 3l14 7-6.5 1.5L9 18z" /></svg>
      </motion.span>
    </span>
  );
}

function WindowFrame({ title, url = "chrome://extensions", children }: {
  title: string; url?: string; children: ReactNode;
}) {
  return (
    <div className="bg-white">
      <div className="flex items-center gap-2 bg-[#dee1e6] px-3 py-2">
        <span className="flex gap-1.5">
          <i className="size-2.5 rounded-full bg-[#f28b82]" />
          <i className="size-2.5 rounded-full bg-[#fdd663]" />
          <i className="size-2.5 rounded-full bg-[#81c995]" /></span>
        <span className="rounded-t-lg bg-white px-3 py-1 text-sm text-[#3c4043]">{title}</span>
      </div>
      <div className="flex items-center gap-2 border-b border-[#e8eaed] px-3 py-2">
        <span className="text-[#5f6368]">← → ⟳</span>
        <span className="flex-1 truncate rounded-full bg-[#f1f3f4] px-3 py-1.5 text-sm text-[#3c4043]">
          {url}</span>
        <span className="flex size-7 items-center justify-center rounded-full bg-teal-600 text-[10px] font-bold text-white">You</span>
      </div>
      <div className="bg-[#f8f9fa] p-4 sm:p-5">{children}</div>
    </div>
  );
}

function Toggle({ on }: { on: boolean }) {
  return (
    <span className={`relative inline-flex h-6 w-11 items-center rounded-full ${on ? "bg-[#1a73e8]" : "bg-[#bdc1c6]"}`}>
      <span className={`absolute size-5 rounded-full bg-white shadow ${on ? "left-[22px]" : "left-0.5"}`} />
    </span>
  );
}

/** Step 1 proof: the folder Visaly made on this computer. Still. */
function FolderReadyPicture({ mac }: { mac: boolean }) {
  return (
    <div className="bg-white">
      <div className="flex items-center gap-2 bg-[#dee1e6] px-4 py-2.5 text-base text-[#3c4043]">
        <FolderOpen className="size-5" />
        {mac ? "Finder" : "File Explorer"}
      </div>
      <div className="bg-[#f8f9fa] p-4 sm:p-5">
        <div className="rounded-xl bg-white p-3 ring-1 ring-[#e8eaed]">
          <p className="px-3 py-2 text-base text-[#80868b]">Downloads</p>
          <Highlight className="w-full">
            <span className="flex w-full items-center gap-2 rounded-lg bg-[#e8f0fe] px-3 py-3 text-base font-semibold text-[#202124]">
              <FolderOpen className="size-6 text-[#1a73e8]" />
              Visaly-extension
              <span className="ml-auto text-sm font-normal text-[#5f6368]">
                in your Downloads</span>
            </span>
          </Highlight>
          <p className="px-3 py-2 text-base text-[#80868b]">Documents</p>
        </div>
        <p className="mt-3 text-base text-[#3c4043]">
          Visaly made this folder in your Downloads.</p>
      </div>
    </div>
  );
}

/** The route there: ⋮ menu → Extensions → Manage extensions. Still. */
function RoutePicture() {
  return (
    <WindowFrame title="Any page in Chrome" url="chrome://extensions">
      <div className="relative min-h-64 rounded-xl bg-white p-4 ring-1 ring-[#e8eaed]">
        <p className="max-w-56 text-base text-[#3c4043]">
          Top right corner of Chrome:</p>
        <div className="absolute right-3 top-3 flex items-center gap-2">
          <span className="flex size-8 items-center justify-center rounded-full bg-teal-600 text-[10px] font-bold text-white">You</span>
          <Highlight><span className="flex size-9 items-center justify-center rounded-full text-xl text-[#3c4043] ring-1 ring-[#dadce0]">⋮</span></Highlight>
        </div>
        <div className="absolute right-3 top-16 w-64 rounded-xl bg-white p-2 shadow-lg ring-1 ring-[#dadce0]">
          <p className="px-2 py-1.5 text-base text-[#80868b]">New tab</p>
          <p className="px-2 py-1.5 text-base text-[#80868b]">History</p>
          <span className="block rounded-lg bg-[#e8f0fe] px-2 py-1.5 text-base font-medium text-[#202124]">
            Extensions&nbsp;&nbsp;›</span>
          <div className="ml-4 mt-1 rounded-lg bg-[#f8f9fa] p-1 ring-1 ring-[#e8eaed]">
            <Highlight className="w-full">
              <span className="block w-full rounded-md bg-white px-2 py-1.5 text-base font-semibold text-[#1a73e8]">
                Manage extensions</span>
            </Highlight>
          </div>
          <p className="px-2 py-1.5 text-base text-[#80868b]">Settings</p>
        </div>
      </div>
    </WindowFrame>
  );
}

/** Manage extensions page with BOTH controls ringed and labelled by
 * step (Bit 69): Developer mode top right is step 2, Load unpacked
 * top left is step 3. One still picture — it never swaps by itself. */
function ChromeExtensionsPicture() {
  return (
    <WindowFrame title="Extensions">
      <div className="flex items-center justify-between gap-3">
        <span className="text-lg text-[#202124]">Extensions</span>
        <span className="flex items-center gap-2 text-sm text-[#3c4043]">
          Developer mode
          <Highlight><Toggle on /></Highlight>
        </span>
      </div>
      <p className="mt-1 text-right text-[11px] font-bold uppercase tracking-wide text-teal-800">
        Step 2 · top right</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Highlight><span className="rounded-full bg-white px-3.5 py-1.5 text-sm text-[#1a73e8] ring-1 ring-[#dadce0]">Load unpacked</span></Highlight>
        <span className="rounded-full bg-white px-3.5 py-1.5 text-sm text-[#1a73e8] opacity-55 ring-1 ring-[#dadce0]">Pack extension</span>
        <span className="rounded-full bg-white px-3.5 py-1.5 text-sm text-[#1a73e8] opacity-55 ring-1 ring-[#dadce0]">Update</span>
      </div>
      <p className="mt-1.5 text-[11px] font-bold uppercase tracking-wide text-teal-800">
        Step 3 · top left</p>
      <div className="mt-4 rounded-xl bg-white p-3.5 ring-1 ring-[#e8eaed]">
        <p className="text-sm font-medium text-[#202124]">Visaly form filler</p>
        <p className="mt-0.5 text-[13px] text-[#5f6368]">
          Appears here after step 4 · Details · Remove</p>
      </div>
    </WindowFrame>
  );
}

/** Manage extensions page, one control highlighted. */
function ChromePicture({ highlight }: {
  highlight: "developer" | "developer-on" | "load";
}) {
  const devOn = highlight !== "developer";
  return (
    <WindowFrame title="Extensions">
      <div className="flex items-center justify-between gap-3">
        <span className="text-xl text-[#202124]">Extensions</span>
        <span className="flex items-center gap-2 text-base text-[#3c4043]">
          Developer mode
          {highlight === "load"
            ? <Toggle on />
            : <Highlight><Toggle on={devOn} /></Highlight>}
        </span>
      </div>
      {devOn && (
        <div className="mt-4 flex flex-wrap gap-2">
          {highlight === "load"
            ? <Highlight><span className="rounded-full bg-white px-4 py-2 text-base text-[#1a73e8] ring-1 ring-[#dadce0]">Load unpacked</span></Highlight>
            : <span className="rounded-full bg-white px-4 py-2 text-base text-[#1a73e8] ring-1 ring-[#dadce0]">Load unpacked</span>}
          <span className="rounded-full bg-white px-4 py-2 text-base text-[#1a73e8] ring-1 ring-[#dadce0]">Pack extension</span>
          <span className="rounded-full bg-white px-4 py-2 text-base text-[#1a73e8] ring-1 ring-[#dadce0]">Update</span>
        </div>)}
      <div className="mt-5 grid gap-2 sm:grid-cols-2">
        <div className="rounded-xl bg-white p-4 ring-1 ring-[#e8eaed]">
          <p className="text-base font-medium text-[#202124]">Your extensions live here</p>
          <p className="mt-1 text-sm text-[#5f6368]">Visaly will appear here.</p>
        </div>
        <div className="rounded-xl bg-white p-4 ring-1 ring-[#e8eaed]">
          <p className="text-base font-medium text-[#202124]">Another extension</p>
          <p className="mt-1 text-sm text-[#5f6368]">Details · Remove</p>
        </div>
      </div>
    </WindowFrame>
  );
}

function FolderChrome({ mac, children }: { mac: boolean; children: ReactNode }) {
  return (
    <div className="bg-white">
      <div className="flex items-center gap-2 bg-[#dee1e6] px-4 py-2.5 text-base text-[#3c4043]">
        <FolderOpen className="size-5" />
        {mac ? "Pick the folder" : "Select Folder"}
      </div>
      <div className="bg-[#f8f9fa] p-4 sm:p-5">{children}</div>
    </div>
  );
}

function SelectPicture({ mac }: { mac: boolean }) {
  const label = mac ? "Select" : "Select Folder";
  return (
    <FolderChrome mac={mac}>
      <div className="rounded-xl bg-white p-3 ring-1 ring-[#e8eaed]">
        <p className="px-3 py-2 text-base font-semibold text-[#1a73e8]">Downloads</p>
        <span className="flex items-center gap-2 rounded-lg bg-[#e8f0fe] px-3 py-3 text-base font-semibold text-[#202124]">
          <FolderOpen className="size-6 text-[#1a73e8]" />
          Visaly-extension
          <span className="ml-auto text-sm font-normal text-[#5f6368]">picked</span>
        </span>
      </div>
      <p className="mt-5 text-right text-base">
        <span className="mr-2 rounded-md px-3 py-1.5 ring-1 ring-[#dadce0]">Cancel</span>
        <Highlight><span className="rounded-md bg-[#1a73e8] px-4 py-2 font-medium text-white">{label}</span></Highlight>
      </p>
    </FolderChrome>
  );
}

function PairPicture() {
  return (
    <div className="bg-[#f8f9fa] p-4 sm:p-5">
      <div className="grid items-stretch gap-3 sm:grid-cols-[1fr_auto_1fr]">
        <div className="rounded-xl bg-white p-4 ring-1 ring-[#e8eaed]">
          <p className="text-base font-bold text-[#202124]">Visaly app</p>
          <p className="mt-1 text-sm text-[#5f6368]">
            The Visaly app shows you a code here on this screen.
            The code is in the box below.</p>
          <span className="mb-1 mt-3 block text-sm font-semibold text-[#202124]">
            Your code — from the Visaly app</span>
          <p className="rounded-lg bg-teal-50 px-3 py-3 text-center text-lg font-bold tracking-wide text-[#202124] ring-2 ring-teal-500">
            ••••-••••</p>
          <p className="mt-3">
            <Highlight><span className="rounded-full bg-white px-4 py-2 text-base font-medium text-[#1a73e8] ring-1 ring-[#dadce0]">
              Copy the code</span></Highlight></p>
        </div>
        <div aria-hidden="true"
          className="flex items-center justify-center text-3xl font-bold text-teal-700">
          →</div>
        <div className="rounded-xl bg-white p-4 ring-1 ring-[#e8eaed]">
          <p className="text-base font-bold text-[#202124]">Extension page in Chrome</p>
          <p className="mt-1 text-sm text-[#5f6368]">
            Chrome opened this page for you. The box is empty.</p>
          <span className="mb-2 mt-3 block text-sm text-[#5f6368]">
            Paste the code from the Visaly app here</span>
          <Highlight className="w-full">
            <span className="block w-full rounded-lg bg-[#f1f3f4] px-3 py-3 text-base text-[#80868b]">
              Paste the code in the box there</span>
          </Highlight>
          <p className="mt-4">
            <span className="rounded-full bg-[#1a73e8] px-4 py-2.5 text-base font-medium text-white">
              Check and save code</span></p>
        </div>
      </div>
    </div>
  );
}

function AllowPopupPicture() {
  return (
    <WindowFrame title="Visaly" url="Visaly page in Chrome">
      <div className="relative min-h-52 rounded-xl bg-white p-4 ring-1 ring-[#e8eaed]">
        <p className="text-lg font-semibold text-[#202124]">Allow Visaly on employer sites</p>
        <div className="absolute bottom-4 right-4 w-72 rounded-xl bg-white p-4 shadow-lg ring-1 ring-[#dadce0]">
          <p className="text-base text-[#3c4043]">
            “Visaly form filler” wants to work on employer sites.</p>
          <p className="mt-4 text-right text-base">
            <span className="mr-3 text-[#1a73e8]">Cancel</span>
            <Highlight><span className="rounded-md px-2 py-1 font-semibold text-[#1a73e8]">Allow</span></Highlight>
          </p>
        </div>
      </div>
    </WindowFrame>
  );
}
