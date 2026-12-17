import { Check, Chrome, Copy, FolderOpen, Puzzle } from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import { useEffect, useState, type ReactNode } from "react";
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
  folder_ready?: boolean; folder_name?: string; folder_where?: string;
  launch_count?: number; diagnostics?: string;
  guide: { current: string | null; complete: boolean;
    steps: { key: string; state: string }[] };
};
type Placed = { mode: "store" | "unpacked" | "choose-profile";
  opened: boolean; already_open?: boolean; steps?: string[];
  staged_folder?: string; path_copied?: boolean; honest_limit?: string;
  folder_ready?: boolean; folder_name?: string; folder_where?: string;
  error?: string;
  chosen_profile?: Profile | null; chrome_profiles?: Profile[];
  pairing?: { port: number; code: string } };

const PICTURES = [
  ["folder-ready", "Folder ready"],
  ["route", "Route there"],
  ["developer", "Developer mode"],
  ["load", "Load unpacked"],
  ["folder", "Folder window"],
  ["pair", "Pair"],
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
 * and arguments for the diagnostics button. */
export default function ExtensionInstall({ onChange }: { onChange?: () => void } = {}) {
  const { data, error, loading, reload } = useApi<Status>("/setup/extension", 3000);
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [placed, setPlaced] = useState<Placed | null>(null);
  const [loadConfirmed, setLoadConfirmed] = useState(false);
  const [picture, setPicture] = useState<PictureKey | null>(null);
  const [codeCopied, setCodeCopied] = useState(false);
  const [prepareError, setPrepareError] = useState<string | null>(null);

  const store = Boolean(data?.store_url);
  const installed = Boolean(data?.installed);
  const paired = Boolean(data?.paired);
  const granted = data?.permission_state === "granted";
  const developerOn = data?.developer_mode === true || installed;
  const folderReady = Boolean(data?.folder_ready) || installed;

  // Default picture chosen ONCE when data first arrives. After that,
  // only the person's own tab clicks change it — proof arriving while
  // they read must never swap the picture under them.
  useEffect(() => {
    if (!data || picture !== null) return;
    setPicture(store ? "route"
      : !folderReady ? "folder-ready"
      : !developerOn ? "developer"
      : !installed ? "load"
      : !paired ? "pair" : "allow");
  }, [data, picture, store, folderReady, developerOn, installed, paired]);

  if (!data) return (
    <section aria-label="Add Visaly to Chrome" className="card mb-4 p-6">
      <h2 className="text-2xl font-bold">Add Visaly to Chrome</h2>
      <p className="mt-2 flex items-center gap-2 text-lg" role="status">
        {loading ? <><Spinner className="size-5" />Visaly is checking Chrome…</>
          : <>Visaly could not check Chrome just now{error ? `: ${error}` : ""}.</>}
      </p>
      {!loading && <button className="btn btn-primary mt-4 h-12 px-6 text-base"
        onClick={() => reload()}>Check again</button>}
    </section>
  );

  if (installed && paired && granted) return (
    <section aria-label="Add Visaly to Chrome" className="card mb-4 p-6">
      <h2 className="flex items-center gap-2 text-2xl font-bold">
        <Check className="size-6 text-emerald-600" />Done</h2>
      <p className="mt-2 text-lg">Visaly is in your Chrome
        {data.chosen_profile ? ` (“${data.chosen_profile.name}” profile)` : ""},
        paired, and allowed on employer sites.</p>
    </section>
  );

  if (!data.chrome_found && !installed) return (
    <section aria-label="Add Visaly to Chrome" className="card mb-4 p-6">
      <h2 className="text-2xl font-bold">Install Google Chrome first</h2>
      <p className="mt-2 text-lg">Chrome was not found on this computer.</p>
      <button className="btn btn-primary mt-4 h-12 px-6 text-base"
        onClick={() => reload()}>I installed Chrome — check again</button>
    </section>
  );

  // Prepare only: stage, copy path, remember profile, pairing code.
  // This never opens Chrome.
  const prepare = async (body: Record<string, unknown>) => {
    if (busy) return;
    setBusy(true);
    try {
      const result = await api<Placed>("/setup/extension/place", body);
      setPlaced(result);
      onChange?.(); await reload();
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setBusy(false); }
  };

  // The ONE explicit button that opens Chrome, once per click.
  const openChrome = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const result = await api<{ opened: boolean; error?: string }>(
        "/setup/extension/open", { explicit_open: true });
      toast(result.opened
        ? "Chrome is open. Follow the list below."
        : result.error ?? "Chrome did not open",
        result.opened ? "ok" : "error");
      onChange?.(); await reload();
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
      toast("Folder path copied. Paste it in the folder window.", "ok");
    } catch (e) { toast((e as Error).message, "error"); }
  };

  // Step 1: make the folder on this computer, visibly. No download,
  // no upload, Chrome never opens.
  const prepareFolder = async () => {
    if (busy) return;
    setBusy(true); setPrepareError(null);
    try {
      const result = await api<Placed>("/setup/extension/prepare-folder", {});
      if (result.folder_ready) {
        setPlaced((old) => ({ ...(old ?? { mode: "unpacked", opened: false }),
          ...result }));
        toast("Folder ready: Visaly-extension. Path copied.", "ok");
      } else {
        setPrepareError(result.error
          ?? "Visaly could not make the folder. Try again.");
      }
      onChange?.(); await reload();
    } catch (e) {
      setPrepareError("Visaly could not make the folder. Try again, "
        + "or copy diagnostics for help.");
      toast((e as Error).message, "error");
    } finally { setBusy(false); }
  };

  // Only his click opens a file window, folder selected, so he can
  // see Visaly-extension exists before Chrome asks for it.
  const showFolder = async () => {
    try {
      const result = await api<{ opened: boolean; error?: string }>(
        "/setup/extension/show-folder", { explicit_show: true });
      toast(result.opened
        ? "Your file window is open. Visaly-extension is highlighted."
        : result.error ?? "The folder window did not open.",
        result.opened ? "ok" : "error");
      await reload();
    } catch (e) { toast((e as Error).message, "error"); }
  };

  const copyDiagnostics = async () => {
    const text = data.diagnostics ?? "No diagnostics yet.";
    try {
      await navigator.clipboard.writeText(text);
      toast("Copied. Paste it to whoever is helping you.", "ok");
    } catch { toast(text, "ok"); }
  };

  const mac = data.system === "mac";
  const selectLabel = mac ? "Select" : "Select Folder";
  const profileName = data.chosen_profile?.name;

  type Row = { key: string; title: string; line: string;
    state: "done" | "next" | "todo"; action?: ReactNode };
  const rows: Row[] = [];
  const push = (row: Omit<Row, "state"> & { done: boolean }) => {
    const state = row.done ? "done"
      : rows.every((r) => r.state === "done") ? "next" : "todo";
    rows.push({ ...row, state });
  };

  const folderStep = data.needs_profile_choice ? 6 : 5;
  if (!store) {
    push({ key: "prepare", title: "Get the Visaly folder ready",
      line: folderReady
        ? `✓ Folder ready: Visaly-extension — ${data.folder_where ?? "in your home folder"}. Path copied — paste it in step ${folderStep}.`
        : "Visaly makes a folder on your computer. Nothing downloads. Nothing uploads.",
      done: folderReady,
      action: (
        <span className="flex flex-wrap items-center gap-2">
          <button className={folderReady ? "btn btn-ghost h-11 px-5 text-base"
              : "btn btn-primary h-12 px-6 text-base"}
            disabled={busy} onClick={prepareFolder}>
            {busy ? <Spinner className="size-5" />
              : <FolderOpen className="size-5" />}
            {folderReady ? "Prepare again" : "Get the folder ready"}</button>
          {folderReady && (
            <button className="btn btn-ghost h-11 px-5 text-base"
              onClick={showFolder}>
              <FolderOpen className="size-4" />
              Show me the folder — opens {mac ? "Finder" : "File Explorer"}</button>)}
          {prepareError && (
            <span role="alert" className="flex flex-wrap items-center gap-2 text-base font-semibold text-red-700">
              {prepareError}
              <button className="btn btn-ghost h-11 px-4 text-base"
                onClick={copyDiagnostics}>
                <Copy className="size-4" />Copy diagnostics</button>
            </span>)}
        </span>) });
  }

  if (data.needs_profile_choice) {
    push({ key: "profile", title: "Choose your Chrome profile",
      line: "The one you use for job sites. Nothing opens yet.",
      done: false,
      action: (
        <span className="mt-2 grid gap-2 sm:grid-cols-2">
          {data.chrome_profiles.map((p) => (
            <button key={p.directory} type="button" disabled={busy}
              onClick={() => prepare({ profile_directory: p.directory })}
              className="flex min-h-16 items-center gap-3 rounded-2xl bg-white p-3 text-left ring-1 ring-line transition hover:ring-teal-400 focus-visible:ring-2 focus-visible:ring-teal-500">
              <span aria-hidden="true" className="flex size-11 shrink-0 items-center justify-center rounded-full brand-gradient text-lg font-bold text-white">
                {p.name.trim().charAt(0).toUpperCase() || "?"}</span>
              <span className="truncate text-lg font-semibold">{p.name}</span>
            </button>))}
        </span>) });
  }

  push({ key: "open",
    title: store ? "Open Visaly in the Chrome Web Store" : "Open Manage extensions",
    line: profileName
      ? `In your “${profileName}” profile. One click.`
      : "One click. In your own Chrome profile.",
    done: developerOn || installed,
    action: (
      <button className="btn btn-primary h-12 px-6 text-base" disabled={busy}
        onClick={openChrome}>
        {busy ? <Spinner className="size-5" /> : <Chrome className="size-5" />}
        {store ? "Open Visaly in the Chrome Web Store"
          : "Open Manage extensions in my Chrome"}</button>) });

  if (store) {
    push({ key: "add", title: "Click “Add to Chrome”",
      line: "Then “Add extension” when Chrome asks.", done: installed });
  } else {
    push({ key: "developer", title: "Turn ON “Developer mode”",
      line: "Top right corner of Manage extensions.", done: developerOn });
    push({ key: "load", title: "Click “Load unpacked”",
      line: "Top left, in your Chrome window.",
      done: installed || loadConfirmed,
      action: !installed && !loadConfirmed ? (
        <button className="btn btn-ghost h-11 px-5 text-base"
          onClick={() => { setLoadConfirmed(true); }}>
          A folder window opened</button>) : undefined });
    push({ key: "folder", title: "Choose the folder named Visaly-extension",
      line: mac
        ? `Not an upload. Cmd+Shift+G → paste → Return → ${selectLabel} once.`
        : `Not an upload. Paste in the bottom box → ${selectLabel} once.`,
      done: installed,
      action: (
        <button className="btn btn-ghost h-11 px-5 text-base" onClick={copyPath}>
          <Copy className="size-4" />Copy folder path</button>) });
  }

  push({ key: "pair", title: "Paste the pairing code",
    line: "In Chrome’s Visaly set-up page. Then Save.",
    done: paired,
    action: placed?.pairing ? (
      <span className="flex flex-wrap items-center gap-3">
        <code className="select-all rounded-xl bg-canvas px-4 py-2 text-xl font-bold tracking-wide">
          {placed.pairing.code}</code>
        <button className="btn btn-ghost h-11 px-5 text-base"
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(placed.pairing!.code);
              setCodeCopied(true);
              toast("Code copied. Paste it in Chrome.", "ok");
            } catch { toast("Copy did not work. Type the code in Chrome.", "error"); }
          }}>
          <Copy className="size-4" />{codeCopied ? "Copied — copy again" : "Copy the code"}</button>
      </span>) : (
      <button className="btn btn-ghost h-11 px-5 text-base" disabled={busy}
        onClick={() => prepare({})}>Show my pairing code</button>) });

  push({ key: "allow", title: "Allow Visaly on employer sites",
    line: "Click that button in Chrome. Then Allow.",
    done: granted });

  const shown = picture ?? "developer";

  return (
    <section aria-label="Add Visaly to Chrome" className="card mb-4 p-6"
      data-guide="one-screen">
      <h2 className="flex items-center gap-2 text-2xl font-bold">
        <Puzzle className="size-6 text-teal" />Add Visaly to Chrome</h2>
      <p className="mt-1 text-lg">Do these in order. First in Visaly, then Chrome.
        Visaly ticks each one off by itself.</p>

      <ol className="mt-5 space-y-3">
        {rows.map((row, i) => (
          <li key={row.key} data-row={row.key} data-state={row.state}
            className={`rounded-2xl p-4 ring-1 ${row.state === "next"
              ? "bg-teal-50 ring-teal-300"
              : row.state === "done" ? "bg-emerald-50/60 ring-emerald-200"
              : "bg-white opacity-75 ring-line"}`}>
            <div className="flex items-start gap-3">
              <span aria-hidden="true"
                className={`flex size-9 shrink-0 items-center justify-center rounded-full text-base font-bold ${row.state === "done"
                  ? "bg-emerald-500 text-white"
                  : row.state === "next" ? "bg-teal-600 text-white"
                  : "bg-canvas text-muted ring-1 ring-line"}`}>
                {row.state === "done" ? <Check className="size-5" /> : i + 1}</span>
              <div className="min-w-0 flex-1">
                <p className="text-lg font-semibold leading-snug">{row.title}</p>
                <p className="mt-0.5 text-base">{row.line}</p>
                {row.action && <div className="mt-3">{row.action}</div>}
              </div>
              {row.state === "done" && (
                <span className="shrink-0 text-base font-semibold text-emerald-700">Done</span>)}
            </div>
          </li>))}
      </ol>

      <div className="mt-6">
        <div className="flex flex-wrap gap-2" role="group"
          aria-label="Pictures — click to see each one">
          {PICTURES.filter(([key]) => !store
            || ["route", "pair", "allow"].includes(key)).map(([key, label]) => (
            <button key={key} type="button" aria-pressed={shown === key}
              onClick={() => setPicture(key)}
              className={`h-11 rounded-full px-4 text-base font-semibold ring-1 transition ${shown === key
                ? "bg-teal-600 text-white ring-teal-600"
                : "bg-white text-ink ring-line hover:ring-teal-400"}`}>
              {label}</button>))}
        </div>
        <figure data-picture={shown}
          aria-label="Picture showing where to click in Chrome"
          className="mt-3 overflow-hidden rounded-2xl ring-2 ring-teal-600/40">
          <figcaption className="bg-teal-700 px-4 py-2 text-base font-bold text-white">
            {shown === "folder-ready"
              ? "PICTURE — this folder is on your computer"
              : "PICTURE — do this in your Chrome window"}</figcaption>
          <div aria-hidden="true" className="pointer-events-none select-none">
            {shown === "folder-ready" && <FolderReadyPicture mac={mac} />}
            {shown === "route" && <RoutePicture />}
            {shown === "developer" && <ChromePicture highlight="developer" />}
            {shown === "load" && <ChromePicture highlight="load" />}
            {shown === "folder" && <SelectPicture mac={mac} />}
            {shown === "pair" && <PairPicture />}
            {shown === "allow" && <AllowPopupPicture />}
          </div>
        </figure>
        <p className="mt-2 text-base text-muted">
          The picture never changes by itself. Click a name above to see another.</p>
      </div>

      <details className="mt-6 rounded-2xl bg-canvas p-4">
        <summary className="cursor-pointer text-lg font-semibold">
          “Load unpacked” did nothing?</summary>
        <ul className="mt-3 list-disc space-y-1.5 pl-5 text-base">
          <li>Are you on <strong>Manage extensions</strong>?
            The page title says “Extensions”.</li>
          <li>Is <strong>Developer mode ON</strong>?
            The switch is blue, top right.</li>
          <li>Did a folder window open <strong>behind Chrome</strong>?
            Check the {mac ? "Dock" : "taskbar"} at the bottom.</li>
          <li>Click <strong>Load unpacked</strong> in Chrome, top left.
            The picture above cannot be clicked.</li>
          <li>If Chrome asks which profile, or asks you to sign in:
            close that window. Do not sign in. Come back here.</li>
        </ul>
        <div className="mt-4 flex flex-wrap gap-2">
          <button className="btn btn-ghost h-11 px-5 text-base" disabled={busy}
            onClick={openChrome}>
            <Chrome className="size-4" />Open Manage extensions in my Chrome</button>
          <button className="btn btn-ghost h-11 px-5 text-base"
            onClick={copyDiagnostics}>
            <Copy className="size-4" />Copy diagnostics to send for help</button>
          <button className="btn btn-ghost h-11 px-5 text-base"
            onClick={() => { reload(); onChange?.(); }}>Check again</button>
        </div>
        <p className="mt-2 text-sm text-muted">
          Diagnostics list every time Visaly opened a browser, with the
          time and what opened it. No emails, cookies or history.</p>
      </details>

      <details className="mt-3 text-base">
        <summary className="cursor-pointer font-semibold text-teal-800 underline">
          Why these clicks?</summary>
        <p className="mt-2 max-w-xl">
          Chrome does not let any program install an extension silently.
          Developer mode is just a switch Chrome asks for until Visaly is
          in the Chrome Web Store — you are not becoming a developer.
          Step 1 makes the Visaly-extension folder on your own
          computer — nothing downloads and nothing uploads. The folder
          window is not an upload: you choose that one folder,
          called Visaly-extension, and click {selectLabel} once.
          Allow lets Visaly fill forms as they open; you can turn it
          off any time, and you always press Submit yourself.</p>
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

/** Step 1 proof: the folder Visaly made, in the home folder. Still. */
function FolderReadyPicture({ mac }: { mac: boolean }) {
  return (
    <div className="bg-white">
      <div className="flex items-center gap-2 bg-[#dee1e6] px-4 py-2.5 text-base text-[#3c4043]">
        <FolderOpen className="size-5" />
        {mac ? "Finder — your home folder" : "File Explorer — your home folder"}
      </div>
      <div className="bg-[#f8f9fa] p-4 sm:p-5">
        <div className="rounded-xl bg-white p-3 ring-1 ring-[#e8eaed]">
          <p className="px-3 py-2 text-base text-[#80868b]">Documents</p>
          <Highlight className="w-full">
            <span className="flex w-full items-center gap-2 rounded-lg bg-[#e8f0fe] px-3 py-3 text-base font-semibold text-[#202124]">
              <FolderOpen className="size-6 text-[#1a73e8]" />
              Visaly-extension
              <span className="ml-auto text-sm font-normal text-[#5f6368]">
                made by Visaly, on your computer</span>
            </span>
          </Highlight>
          <p className="px-3 py-2 text-base text-[#80868b]">Downloads</p>
        </div>
        <p className="mt-3 text-base text-[#3c4043]">
          Nothing was downloaded. This folder is already on your computer.</p>
      </div>
    </div>
  );
}

/** The route there: ⋮ menu → Extensions → Manage extensions. Still. */
function RoutePicture() {
  return (
    <WindowFrame title="Any Chrome page" url="chrome://extensions">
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
        {mac ? "Select the extension directory" : "Select Folder"}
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
        <span className="flex items-center gap-2 rounded-lg bg-[#e8f0fe] px-3 py-3 text-base font-semibold text-[#202124]">
          <FolderOpen className="size-6 text-[#1a73e8]" />
          Visaly-extension
          <span className="ml-auto text-sm font-normal text-[#5f6368]">highlighted</span>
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
    <WindowFrame title="Visaly pairing" url="Visaly set-up page in Chrome">
      <div className="rounded-xl bg-white p-4 ring-1 ring-[#e8eaed]">
        <p className="text-lg font-semibold text-[#202124]">Pair with Visaly</p>
        <div className="mt-4 flex flex-wrap items-end gap-2">
          <span className="min-w-52 flex-1">
            <span className="block text-sm text-[#5f6368]">Pairing code</span>
            <Highlight className="mt-1 w-full">
              <span className="block w-full rounded-lg bg-[#f1f3f4] px-3 py-3 text-base text-[#80868b]">
                Paste the code here</span>
            </Highlight>
          </span>
          <span className="rounded-full bg-[#1a73e8] px-4 py-2.5 text-base font-medium text-white">
            Save and test</span>
        </div>
      </div>
    </WindowFrame>
  );
}

function AllowPopupPicture() {
  return (
    <WindowFrame title="Visaly pairing" url="Visaly set-up page in Chrome">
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
