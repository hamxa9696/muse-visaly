import { Check, Copy, Download, RefreshCw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, useApi, type Task } from "../api";
import ActionButton from "./ActionButton";
import { LoadError, Spinner, useToast } from "./ui";

type Cli = { found: boolean; signed_in: boolean | null; bundled: boolean; where: string | null; sign_in_command?: string };
type Local = { state: "ready" | "can_install" | "needs_model" | "needs_app"; engine: "mlx" | "ollama"; download?: string };
type View = { writers: { codex: Cli; claude: Cli; local: Local }; chosen: string | null; system: "mac" | "windows" | "other" };
type Id = "codex" | "claude" | "local";

const NAMES: Record<Id, { label: string; hint: string }> = {
  codex: { label: "Codex", hint: "Uses your ChatGPT plan" },
  claude: { label: "Claude", hint: "Uses your Claude plan" },
  local: { label: "On this computer", hint: "Free backup, slower and plainer writing" },
};

function Line({ text }: { text: string }) {
  const toast = useToast();
  const [done, setDone] = useState(false);
  return (
    <span className="mt-1 flex items-center gap-2">
      <code tabIndex={0} className="min-w-0 flex-1 select-all overflow-x-auto whitespace-nowrap rounded-lg bg-white px-2 py-1.5 text-[12.5px] ring-1 ring-inset ring-line">{text}</code>
      <ActionButton className="btn btn-ghost min-h-10 px-2" aria-label={`Copy: ${text}`}
        pendingLabel={<Copy className="size-4" aria-hidden />}
        successLabel={<Check className="size-4 text-emerald-600" aria-hidden />}
        showError={false}
        onStateChange={(state) => setDone(state === "success")}
        onError={() => toast("Copy did not work. Select the line and copy it yourself.", "error")}
        action={async () => { await navigator.clipboard.writeText(text); }}>
        <Copy className="size-4" aria-hidden /></ActionButton>
      <span role="status" className="sr-only">{done ? "Copied" : ""}</span>
    </span>
  );
}

/** What a writer still needs, as numbered steps the candidate can copy one by one. */
function Guide({ id, cli, system }: { id: "codex" | "claude"; cli: Cli; system: View["system"] }) {
  const win = system === "windows";
  const mac = system === "mac";
  const shell = win ? "PowerShell (Start menu, type PowerShell)"
    : mac ? "Terminal (Applications, Utilities)" : "your terminal app";
  if (cli.found && cli.signed_in !== true) return (
    <ol className="list-decimal space-y-2 pl-5">
      <li>Open {shell}.</li>
      {id === "claude"
        ? <li>Run Claude and sign in with your Claude account: type <code>/login</code> when it opens, then close it.<Line text={cli.sign_in_command || "claude"} /></li>
        : <li>Sign in with your ChatGPT account (a browser page opens):<Line text={cli.sign_in_command || "codex login"} /></li>}
      <li>Come back here and press Look again.</li>
    </ol>
  );
  return (
    <ol className="list-decimal space-y-2 pl-5">
      <li>Open {shell}.</li>
      {id === "claude" ? (<>
        <li>Install Claude Code (the official installer from claude.ai, one line):<Line text={win ? "irm https://claude.ai/install.ps1 | iex" : "curl -fsSL https://claude.ai/install.sh | bash"} /></li>
        <li>Close {win ? "PowerShell" : "Terminal"}, open it again, run Claude and type <code>/login</code> to sign in:<Line text="claude" /></li>
      </>) : (<>
        {win
          ? <li>Install Node.js, which Codex needs (skip if you have it):<Line text="winget install -e --id OpenJS.NodeJS.LTS" /></li>
          : mac
          ? <li>If you use the ChatGPT app for Mac, Codex comes with it: just press Look again. Otherwise install it with Homebrew:<Line text="brew install codex" /></li>
          : <li>Install Node.js 18 or newer with your system's package manager, which Codex needs. Then install Codex:<Line text="npm install -g @openai/codex" /></li>}
        {win && <li>Close PowerShell, open it again and install Codex:<Line text="npm install -g @openai/codex" /></li>}
        <li>Sign in with your ChatGPT account (a browser page opens):<Line text="codex login" /></li>
      </>)}
      <li>Come back here and press Look again.</li>
    </ol>
  );
}

/** Pick who writes: Codex or Claude on the candidate's own plan, or the free local backup.
 *  Shows what each still needs and checks again after an install or sign-in. */
export default function WriterPicker({ onPicked }: { onPicked?: () => void }) {
  const toast = useToast();
  const { data, error, reload, loading } = useApi<View>("/writers");
  const [busy, setBusy] = useState("");
  const [watching, setWatching] = useState(true);
  const { data: tasks } = useApi<Task[]>("/tasks", watching ? 4000 : 0);
  const job = tasks?.find((t) => t.kind === "local_setup");
  const settingUp = job?.status === "queued" || job?.status === "running";
  const was = useRef(false);
  useEffect(() => { if (was.current && !settingUp) reload(); was.current = settingUp; }, [settingUp]); // eslint-disable-line
  // Nothing setting up and the task list has answered: stop polling.
  useEffect(() => { if (tasks && !settingUp) setWatching(false); }, [tasks, settingUp]);
  const [open, setOpen] = useState<Id | null>(null);
  if (!data) return error
    ? <LoadError title="Visaly could not check your writing helpers" error={error} onRetry={reload} />
    : <p className="flex items-center gap-2 text-sm text-muted" role="status"><Spinner label="Checking writing helpers" />Checking who can write for you…</p>;
  const w = data.writers;
  // signed_in null means "could not tell" — never Ready.
  const ready = (id: Id) => id === "local" ? w.local.state === "ready" : w[id].found && w[id].signed_in === true;
  const state = (id: Id) => id === "local"
    ? (settingUp ? "Setting up…" : w.local.state === "ready" ? "Ready" : "Needs a one-time set-up")
    : !w[id].found ? "Not installed"
    : w[id].signed_in === false ? "Sign in needed"
    : w[id].signed_in === null ? "Sign-in not checked yet" : "Ready";
  const pick = async (id: Id) => {
    if (busy) return;
    if (!ready(id)) { setOpen(id); return; }
    setBusy(id);
    try { await api("/settings/writer", { writer: id }); reload(); onPicked?.(); }
    catch (e) { toast((e as Error).message, "error"); }
    finally { setBusy(""); }
  };
  const setUp = async () => {
    if (busy || settingUp) return;
    setBusy("setup");
    try { await api("/writers/local/setup", {}); setWatching(true); toast("Setting up the writer on this computer: a 2-3 GB download, once"); }
    catch (e) { toast((e as Error).message, "error"); }
    finally { setBusy(""); }
  };
  const shown = open ?? (["codex", "claude"] as Id[]).find((id) => !ready(id) && !ready(id === "codex" ? "claude" : "codex")) ?? null;

  return (
    <div>
      {error && <p className="mb-3 rounded-xl bg-amber-50 px-3 py-2 text-sm text-amber-900" role="alert">Visaly could not check again just now, so this may be out of date. <button type="button" className="font-semibold underline" onClick={reload}>Look again</button></p>}
      <div role="radiogroup" aria-label="Who writes for you" className="grid gap-2 sm:grid-cols-3"
        onKeyDown={(e) => {
          if (!["ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp", "Home", "End"].includes(e.key)) return;
          const radios = [...e.currentTarget.querySelectorAll<HTMLButtonElement>('[role="radio"]')];
          const at = radios.indexOf(document.activeElement as HTMLButtonElement);
          if (at < 0) return;
          e.preventDefault();
          const next = e.key === "Home" ? 0 : e.key === "End" ? radios.length - 1
            : (at + (e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : -1) + radios.length) % radios.length;
          radios[next].focus();
        }}>
        {(["codex", "claude", "local"] as Id[]).map((id, i) => {
          const on = data.chosen === id; const ok = ready(id);
          return (
            <button key={id} type="button" role="radio" aria-checked={on}
              tabIndex={on || (!data.chosen && i === 0) ? 0 : -1}
              aria-describedby={!ok ? `writer-${id}-why` : undefined}
              disabled={!!busy} onClick={() => pick(id)}
              className={`rounded-xl p-3.5 text-left ring-1 ring-inset transition ${on ? "bg-teal-50 ring-2 ring-teal-600" : "bg-white ring-line hover:ring-teal-400"}`}>
              <div className="flex items-center gap-1.5 font-medium">{on && <Check className="size-4 text-teal-700" />}{NAMES[id].label}</div>
              <div className="text-xs text-muted">{NAMES[id].hint}</div>
              <div id={`writer-${id}-why`} className={`chip mt-2 ${ok ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-800"}`}>
                {busy === id ? "Saving…" : on && !ok ? `Chosen, but ${state(id).toLowerCase()}` : state(id)}</div>
            </button>);
        })}
      </div>
      {shown && shown !== "local" && (
        <div className="mt-3 rounded-xl bg-canvas p-4 text-sm ring-1 ring-inset ring-line">
          <p className="mb-2 font-medium">{NAMES[shown].label}: {state(shown) === "Not installed" ? "install it in a few minutes" : "sign in once, then Look again"}</p>
          <Guide id={shown} cli={w[shown]} system={data.system} />
        </div>
      )}
      {shown === "local" && w.local.state !== "ready" && (
        <div className="mt-3 rounded-xl bg-canvas p-4 text-sm ring-1 ring-inset ring-line">
          <p className="font-medium">The writer on this computer</p>
          <p className="mt-1 text-muted">A small free model (Qwen) that runs on your computer, used when Codex and Claude are not available. It needs about 3 GB of space and writes plainer letters.</p>
          {w.local.state === "needs_app" ? (
            <ol className="mt-2 list-decimal space-y-2 pl-5">
              <li>Download and install Ollama, the free app that runs the model: <a className="font-medium text-teal-700 underline" href={w.local.download} target="_blank" rel="noreferrer">ollama.com/download</a>. Open it once.</li>
              <li>Come back and press <b>Set up</b>: Visaly downloads the model.</li>
            </ol>) : null}
          <button type="button" className="btn btn-primary mt-3 min-h-10" disabled={settingUp || !!busy || w.local.state === "needs_app"}
            title={w.local.state === "needs_app" ? "Install Ollama first, then come back." : undefined} onClick={setUp}>
            {settingUp ? <><Spinner className="size-4 text-white" />{job?.progress || "Setting up…"}</> : <><Download className="size-4" />Set up</>}</button>
          {job?.status === "failed" && !settingUp && <p className="mt-2 text-xs text-rose-700">{job.error}</p>}
        </div>
      )}
      <button type="button" className="btn btn-ghost mt-3 min-h-10" disabled={loading || !!busy} onClick={reload}>
        <RefreshCw className={`size-4 ${loading ? "animate-spin motion-reduce:animate-none" : ""}`} aria-hidden />
        {loading ? "Looking…" : "Look again"}</button>
    </div>
  );
}
