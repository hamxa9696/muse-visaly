import { useEffect, useState } from "react";
import { KeyRound, PenLine, RefreshCw, ShieldCheck, Shapes } from "lucide-react";
import { api, useApi } from "../api";
import { LoadError, PageHeader, Spinner, useToast } from "../components/ui";
import ActionButton from "../components/ActionButton";
import ExtensionInstall from "../components/ExtensionInstall";
import WriterPicker from "../components/WriterPicker";

type Settings = {
  submission: { mode?: string; consented_at?: string };
  discovery: { remote_only?: boolean; roles_only?: boolean; allow_unspecified?: boolean };
  sources: { id: string; label: string; key: boolean; ready: boolean }[];
  writer: "codex" | "claude" | "local";
  writers: { codex: boolean; claude: boolean };
  places?: string[];
  countries?: string[];
  country_choices?: { code: string; name: string }[];
  system?: "mac" | "windows" | "other";
  key_commands?: { app_id: string | null; app_key: string | null };
};


function Places({ saved, onSaved }: { saved: string[]; onSaved: () => void }) {
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState(saved.join(", "));
  useEffect(() => { setText(saved.join(", ")); }, [saved.join(", ")]); // eslint-disable-line
  const changed = text.split(",").map((s) => s.trim()).filter(Boolean).join(", ") !== saved.join(", ");
  return (
    <div className="mt-3 rounded-xl bg-white/50 px-4 py-3 ring-1 ring-inset ring-black/[.05]">
      <label htmlFor="places" className="block text-sm font-medium">Preferred places</label>
      <span className="block text-xs text-muted">Cities or a region, separated by commas (for example Scotland, Dublin). Visaly looks for job boards of the sponsors there first; jobs elsewhere still come in.</span>
      <div className="mt-2 flex gap-2">
        <input id="places" autoComplete="off" className="input min-w-0 flex-1" value={text} disabled={busy}
          onChange={(e) => setText(e.target.value)} placeholder="Scotland"
          onKeyDown={(e) => { if (e.key === "Enter" && changed && !busy) e.currentTarget.nextElementSibling?.dispatchEvent(new MouseEvent("click", { bubbles: true })); }} />
        <ActionButton className="btn btn-primary min-h-10" disabled={!changed}
          title={!changed ? "Nothing changed yet." : undefined}
          pendingLabel="Saving…" successLabel="Saved" resetKey={text}
          onStateChange={(state) => setBusy(state === "pending")}
          action={async () => {
            await api("/settings/places", { places: text.split(",") }); onSaved();
          }}>Save</ActionButton>
      </div>
    </div>
  );
}

function Countries({ saved, choices, onSaved }: { saved: string[]; choices: { code: string; name: string }[]; onSaved: () => void }) {
  const [busy, setBusy] = useState(false);
  const [picked, setPicked] = useState(saved);
  useEffect(() => { setPicked(saved); }, [saved.join()]); // eslint-disable-line
  const changed = picked.join() !== saved.join();
  const toggle = (code: string) => setPicked((now) => (now.includes(code) ? now.filter((c) => c !== code) : [...now, code]));
  return (
    <div className="mt-3 rounded-xl bg-white/50 px-4 py-3 ring-1 ring-inset ring-black/[.05]">
      <span className="block text-sm font-medium">Countries to work in</span>
      <span className="block text-xs text-muted">Visaly searches these, looks up their visa sponsors' job boards and shows them in this order (the order you pick them in).</span>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {choices.map((c) => {
          const on = picked.includes(c.code);
          return (
            <button key={c.code} type="button" aria-pressed={on} disabled={busy} onClick={() => toggle(c.code)}
              className={`min-h-9 rounded-full px-3 py-1 text-xs ring-1 ring-inset ${on ? "bg-teal-700 text-white ring-teal-700" : "bg-white text-ink ring-line hover:bg-black/[.03]"}`}>
              {on && <span className="mr-1 tabular-nums">{picked.indexOf(c.code) + 1}</span>}{c.name}
            </button>
          );
        })}
      </div>
      <div className="mt-2 flex justify-end">
        {picked.length === 0 && <span className="mr-3 self-center text-xs text-muted">Pick at least one country.</span>}
        <ActionButton className="btn btn-primary min-h-10" disabled={!changed || picked.length === 0}
          title={picked.length === 0 ? "Pick at least one country." : !changed ? "Nothing changed yet." : undefined}
          pendingLabel="Saving…" successLabel="Saved" resetKey={picked.join()}
          onStateChange={(state) => setBusy(state === "pending")}
          action={async () => {
            await api("/settings/countries", { countries: picked }); onSaved();
          }}>Save countries</ActionButton>
      </div>
    </div>
  );
}

type Structure = {
  sharing: boolean; entries: number; question_kinds: number; kit_drivers: number;
  host_traits: number; imported: number; quarantined: number;
  hosts: { host: string; entries: number }[]; lines: string[];
};

function StructureLearning() {
  const { data, error, loading, reload } = useApi<Structure>("/settings/structure");
  const toast = useToast();
  const [preview, setPreview] = useState<string[] | null>(null);
  const [busy, setBusy] = useState("");
  const run = async (name: string, fn: () => Promise<void>) => {
    if (busy) return;
    setBusy(name);
    try { await fn(); }
    catch (e) { toast((e as Error).message, "error"); reload(); }
    finally { setBusy(""); }
  };
  if (!data) return (
    <section className="card mb-4 p-5">
      <h2 className="mb-1 flex items-center gap-2 font-semibold"><Shapes className="size-4 text-teal" aria-hidden />What Visaly has learned about forms</h2>
      {loading
        ? <p className="flex items-center gap-2 text-sm text-muted" role="status"><Spinner className="size-4" label="Loading form lessons" />Loading…</p>
        : <p className="text-sm text-rose-700" role="alert">Visaly could not load this: {error}{" "}
            <button type="button" className="font-semibold underline" onClick={reload}>Try again</button></p>}
    </section>);
  async function toggle(on: boolean) {
    await run("sharing", async () => {
      await api("/settings/structure/sharing", { on }); setPreview(null); reload();
      toast(on ? "Sharing is on: you export or import pack files yourself" : "Sharing is off");
    });
  }
  async function exportPack() {
    await run("export", async () => {
    const pack = await api("/settings/structure/export", {});
    const blob = new Blob([JSON.stringify(pack, null, 1)], { type: "application/json" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = "visaly-structure-pack.json";
    link.click();
    URL.revokeObjectURL(link.href);
    toast("Structure pack saved as a file");
    });
  }
  async function importPack(file: File) {
    try {
      const pack = JSON.parse(await file.text());
      const done = await api<{ imported: number; merged: number; rejected: number }>(
        "/settings/structure/import", { pack });
      reload();
      toast(`Pack taken in: ${done.imported} new, ${done.merged} merged, ${done.rejected} refused`);
    } catch (error) {
      toast(error instanceof Error ? error.message : "That file is not a structure pack", "error");
    }
  }
  return (
    <section className="card mb-4 p-5">
      <h2 className="mb-1 flex items-center gap-2 font-semibold"><Shapes className="size-4 text-teal" />What Visaly has learned about forms</h2>
      {data.lines.map((line) => <p key={line} className="text-sm text-muted">{line}</p>)}
      <label className="mt-4 flex cursor-pointer items-start justify-between gap-4 rounded-xl bg-white/50 px-4 py-3 ring-1 ring-inset ring-black/[.05]">
        <span>
          <span className="block text-sm font-medium">Share form structure (optional)</span>
          <span className="block text-xs text-muted">Off unless you turn it on. Sharing is a file you save and send yourself, or a file you choose to take in: Visaly uploads nothing, and a pack holds only form structure — question wordings as hashes, control shapes, site habits — never your answers or details.</span>
        </span>
        <input type="checkbox" className="mt-1 size-4 accent-teal-600" checked={data.sharing}
          disabled={!!busy} onChange={(e) => toggle(e.target.checked)} />
      </label>
      {data.sharing && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <ActionButton className="btn min-h-10" disabled={!!busy}
            pendingLabel="Loading…" successLabel="Preview export"
            showError={false}
            onStateChange={(state) => setBusy(state === "pending" ? "preview" : "")}
            onError={(e) => { toast(e.userMessage, "error"); reload(); }}
            action={async () => {
              const seen = await api<{ lines: string[] }>("/settings/structure/export-preview");
              setPreview(seen.lines);
            }}>Preview export</ActionButton>
          <button type="button" className="btn btn-primary min-h-10" disabled={!!busy} onClick={exportPack}>{busy === "export" ? "Saving…" : "Export pack file"}</button>
          <label className={`btn min-h-10 ${busy ? "cursor-not-allowed opacity-60" : "cursor-pointer"}`}>
            Import pack file
            <input type="file" accept="application/json,.json" className="hidden" disabled={!!busy}
              onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ""; if (file) importPack(file); }} />
          </label>
        </div>
      )}
      {preview && preview.map((line) => <p key={line} className="mt-2 text-xs text-muted">{line}</p>)}
      {data.hosts.length > 0 && (
        <ul className="mt-3 divide-y divide-line">
          {data.hosts.map((site) => (
            <li key={site.host} className="flex items-center justify-between py-2 text-sm">
              <span>{site.host} · {site.entries} {site.entries === 1 ? "lesson" : "lessons"}</span>
              <ActionButton className="btn min-h-10" disabled={!!busy}
                pendingLabel="Forgetting…" successLabel="Forget this site"
                showError={false}
                onStateChange={(state) => setBusy(state === "pending" ? `forget-${site.host}` : "")}
                onError={(e) => { toast(e.userMessage, "error"); reload(); }}
                action={async () => {
                  await api("/settings/structure/forget", { host: site.host }); reload();
                  toast(`Forgot what Visaly learned on ${site.host}`);
                }}>Forget this site</ActionButton>
            </li>
          ))}
        </ul>
      )}
      {data.entries > 0 && (
        <ActionButton className="btn mt-3 min-h-10" disabled={!!busy}
          pendingLabel="Forgetting…" successLabel="Forget everything learned"
          confirm="Forget everything Visaly learned about forms?"
          showError={false}
          onStateChange={(state) => setBusy(state === "pending" ? "forget-all" : "")}
          onError={(e) => { toast(e.userMessage, "error"); reload(); }}
          action={async () => {
            await api("/settings/structure/forget", { all: true }); setPreview(null); reload();
            toast("Forgot all learned form structure");
          }}>Forget everything learned</ActionButton>
      )}
    </section>
  );
}

type UpdateStatus = {
  mode: "notify" | "auto" | "off"; state: string; available: boolean;
  can_apply: boolean; current_build?: string; remote_build?: string;
  behind?: number; checked_at?: string; applying?: boolean;
  message?: string;
  last_result?: { ok: boolean; message: string; build?: string } | null;
};

function Updates() {
  const { data, error, reload } = useApi<UpdateStatus>("/update", 5000);
  const toast = useToast();
  const [busy, setBusy] = useState("");
  return (
    <section className="card mb-4 p-5">
      <h2 className="mb-1 flex items-center gap-2 font-semibold">
        <RefreshCw className="size-4 text-teal" aria-hidden />Updates
      </h2>
      {!data ? (
        <p className="text-sm text-muted" role="status">
          {error ? `Visaly could not check update status: ${error}` : "Checking update status…"}
        </p>
      ) : (<>
        <p className="text-sm text-muted">
          This Visaly: <strong className="text-ink">{data.current_build || "current build"}</strong>
          {data.remote_build && data.remote_build !== data.current_build
            && <> · Latest: <strong className="text-ink">{data.remote_build}</strong></>}
          {data.checked_at && <> · Checked {new Date(data.checked_at).toLocaleString()}</>}
        </p>
        <p className="mt-1 text-sm" role="status">
          {data.applying
            ? "Updating Visaly… it restarts itself and proves the new build. Your data is backed up first and untouched."
            : data.message || "Visaly checks for updates when it opens."}
        </p>
        {data.last_result && !data.applying && (
          <p className={`mt-1 text-sm ${data.last_result.ok ? "text-emerald-700" : "text-rose-700"}`} role="status">
            {data.last_result.message}
          </p>
        )}
        <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Update mode">
          {([["notify", "Tell me, I click Update"],
             ["auto", "Update automatically on open"],
             ["off", "Never check"]] as const).map(([value, label]) => (
            <ActionButton key={value} aria-pressed={data.mode === value}
              disabled={!!busy || data.applying}
              pendingLabel={label} successLabel={label}
              showError={false}
              onStateChange={(state) => setBusy(state === "pending" ? "mode" : "")}
              onSuccess={reload}
              onError={(e) => { toast(e.userMessage, "error"); reload(); }}
              action={async () => {
                await api("/update/mode", { mode: value });
                toast(value === "auto"
                  ? "Visaly will update itself when it opens"
                  : value === "off" ? "Update checks are off"
                  : "Visaly will tell you when an update is ready");
              }}
              className={`btn min-h-10 ${data.mode === value ? "btn-primary" : ""}`}>
              {label}
            </ActionButton>
          ))}
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          <ActionButton className="btn min-h-10"
            disabled={!!busy || data.applying || data.mode === "off"}
            title={data.mode === "off" ? "Update checks are off." : undefined}
            pendingLabel="Checking…" successLabel="Check for updates now"
            showError={false}
            onStateChange={(state) => setBusy(state === "pending" ? "check" : "")}
            onSuccess={reload}
            onError={(e) => { toast(e.userMessage, "error"); reload(); }}
            action={async () => { await api("/update/check", {}); }}>
            Check for updates now
          </ActionButton>
          {data.can_apply && (
            <ActionButton className="btn btn-primary min-h-10"
              disabled={!!busy || data.applying}
              pendingLabel="Updating…" successLabel="Update now"
              showError={false}
              onStateChange={(state) => setBusy(state === "pending" ? "apply" : "")}
              onSuccess={reload}
              onError={(e) => { toast(e.userMessage, "error"); reload(); }}
              action={async () => {
                const done = await api<{ message: string }>("/update/apply", {});
                toast(done.message);
              }}>
              {data.applying ? "Updating…" : "Update now"}
            </ActionButton>
          )}
        </div>
        <p className="mt-2 text-xs text-faint">
          Updates come only from the Visaly repository, fast-forward only.
          Local changes are never overwritten, your data is backed up first,
          and a failed update is put back exactly as it was. After updating,
          reload the extension in Chrome so its pill shows the new build.
        </p>
      </>)}
    </section>
  );
}

export default function SettingsPage() {
  const { data, error, reload } = useApi<Settings>("/settings");
  const { data: email, error: emailError, reload: reloadEmail, setData: setEmail } = useApi<{ on: boolean; consent_at?: string }>("/email-auto");
  const toast = useToast();
  const [busy, setBusy] = useState("");
  if (!data) return error
    ? <LoadError title="Visaly could not load Settings" error={error} onRetry={reload} />
    : <div className="grid h-64 place-items-center"><Spinner label="Loading Settings" /></div>;
  async function setDiscovery(key: string, value: boolean) {
    if (busy) return;
    setBusy(key);
    try { await api("/settings/discovery", { [key]: value }); reload(); toast("Saved"); }
    catch (e) { toast((e as Error).message, "error"); reload(); }
    finally { setBusy(""); }
  }
  const d = data.discovery;
  return (
    <div className="max-w-3xl">
      <PageHeader title="Settings" sub="How Visaly searches and applies" />
      {error && <p role="alert" className="mb-4 rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-900 ring-1 ring-inset ring-amber-200">Visaly could not refresh just now, so Settings may be out of date. <button type="button" className="font-semibold underline" onClick={reload}>Try again</button></p>}
      <Updates />
      <ExtensionInstall />
      <section className="card mb-4 p-5">
        <h2 className="mb-1 flex items-center gap-2 font-semibold"><ShieldCheck className="size-4 text-teal" />Applying</h2>
        <p className="text-sm text-muted">
          Mode: <strong className="text-ink">{data.submission.mode === "auto" ? "Automatic: Visaly sends applications that pass every check" : "Review first: you press Submit"}</strong>
          {data.submission.consented_at && <> · consent given {new Date(data.submission.consented_at).toLocaleDateString()}</>}
        </p>
        <label className="mt-4 flex cursor-pointer items-start justify-between gap-4 rounded-xl bg-white/50 px-4 py-3 ring-1 ring-inset ring-black/[.05]">
          <span>
            <span className="block text-sm font-medium">Send email applications automatically</span>
            <span className="block text-xs text-muted">When an employer takes applications by email (most Job Bank jobs), Visaly sends the email from your own mailbox with your CV and cover letter attached (on a Mac through the Mail app; on Windows with the app password you stored on the Replies page). Off: it opens the email for you to send.</span>
          </span>
          <input type="checkbox" className="mt-1 size-5 accent-teal-600" checked={!!email?.on}
            disabled={!!busy || !email}
            onChange={async (e) => {
              if (busy) return;
              setBusy("email-auto");
              try {
                setEmail(await api("/email-auto", { on: e.target.checked }));
                toast(e.target.checked ? "Email applications are sent automatically" : "Email applications open for you to send");
              } catch (err) { toast((err as Error).message, "error"); reloadEmail(); }
              finally { setBusy(""); }
            }} />
        </label>
        {emailError && <p className="mt-2 text-sm text-rose-700" role="alert">Visaly could not check the email setting: {emailError} <button type="button" className="font-semibold underline" onClick={reloadEmail}>Try again</button></p>}
        <p className="mt-2 text-xs text-faint">Changing consent is deliberately not a button: ask the assistant in Claude Code to switch to review mode, so it's always your explicit choice.</p>
      </section>
      <section className="card mb-4 p-5">
        <h2 className="mb-1 flex items-center gap-2 font-semibold"><PenLine className="size-4 text-azure" />Writer</h2>
        <p className="mb-3 text-sm text-muted">Who writes the letter and CV text. Visaly does the research, checks every figure and claim, builds the PDFs and fills the forms.</p>
        <WriterPicker onPicked={reload} />
        <p className="mt-2 text-xs text-faint">If the chosen one hits its plan limit or isn't signed in, Visaly uses the other.</p>
      </section>
      <section className="card mb-4 p-5">
        <h2 className="mb-3 font-semibold">Search preferences</h2>
        <Row label="Only my role families" hint="Business development and project delivery titles" on={d.roles_only !== false} disabled={!!busy} onChange={(v) => setDiscovery("roles_only", v)} />
        <Row label="Remote jobs only" hint="No visa signal is needed in this mode" on={!!d.remote_only} disabled={!!busy} onChange={(v) => setDiscovery("remote_only", v)} />
        <Row label="Include jobs with no visa signal" hint="Ranked last" on={!!d.allow_unspecified} disabled={!!busy} onChange={(v) => setDiscovery("allow_unspecified", v)} />
        <Countries saved={data.countries ?? []} choices={data.country_choices ?? []} onSaved={() => { reload(); toast("Saved: the next search covers these countries"); }} />
        <Places saved={data.places ?? []} onSaved={() => { reload(); toast("Saved: employers there are checked first"); }} />
      </section>
      <StructureLearning />
      <section className="card p-5">
        <h2 className="mb-3 flex items-center gap-2 font-semibold"><KeyRound className="size-4 text-azure" />Job sources</h2>
        <ul className="divide-y divide-line">
          {data.sources.map((s) => (
            <li key={s.id} className="flex items-center justify-between py-2.5 text-sm">
              <span>{s.label}</span>
              <span className={`chip ${s.ready ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-500"}`}>{s.ready ? "Ready" : "Needs key"}</span>
            </li>
          ))}
        </ul>
        {data.system === "windows" ? (
          <p className="mt-3 text-xs leading-relaxed text-faint">Adzuna's API key is free (developer.adzuna.com). Store it yourself in Windows Credential Manager, so Visaly never handles it. Open PowerShell and run each line; when it asks for a password, paste the key:<br />
            <code className="mt-1 block select-all break-all rounded bg-canvas px-1.5 py-0.5 text-[11px] text-ink">{data.key_commands?.app_id}</code>
            <code className="mt-1 block select-all break-all rounded bg-canvas px-1.5 py-0.5 text-[11px] text-ink">{data.key_commands?.app_key}</code></p>
        ) : (
          <p className="mt-3 text-xs leading-relaxed text-faint">Adzuna's API key is free (developer.adzuna.com). Store it yourself in the Keychain, so Visaly never handles it:<br />
            <code className="mt-1 inline-block rounded bg-canvas px-1.5 py-0.5 text-[11px] text-ink">security add-generic-password -s visaly-adzuna -a app_id -w</code> and the same with <code className="rounded bg-canvas px-1 text-[11px] text-ink">-a app_key</code>.</p>
        )}
      </section>
    </div>
  );
}

function Row({ label, hint, on, disabled, onChange }: { label: string; hint: string; on: boolean; disabled?: boolean; onChange: (v: boolean) => void }) {
  return (
    <div className="flex items-center justify-between gap-4 py-2.5">
      <div><div className="text-sm font-medium">{label}</div><div className="text-xs text-muted">{hint}</div></div>
      <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled}
        onClick={() => onChange(!on)}
        className="relative h-11 w-14 shrink-0 rounded-full p-2 transition">
        <span aria-hidden className={`absolute left-2 top-1/2 h-7 w-12 -translate-y-1/2 rounded-full transition ${on ? "brand-gradient" : "bg-slate-300"}`} />
        <span aria-hidden className={`absolute top-1/2 size-6 -translate-y-1/2 rounded-full bg-white shadow transition-all ${on ? "left-[26px]" : "left-[10px]"}`} />
      </button>
    </div>
  );
}
