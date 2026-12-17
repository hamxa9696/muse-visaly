import { Check, Puzzle } from "lucide-react";
import { useState } from "react";
import { api, useApi } from "../api";
import { Spinner, useToast } from "./ui";

type Status = { installed: boolean; profiles: string[]; store_url: string | null;
  staged_folder: string; chrome_found: boolean; honest_limit: string };
type Placed = { mode: "store" | "unpacked"; opened: boolean; steps: string[];
  staged_folder?: string; path_copied?: boolean; honest_limit?: string;
  pairing?: { port: number; code: string } };

/** Portal entry for the Chrome extension. One click here does everything
 * Chrome allows a script to do; the person's own Yes/Allow clicks finish
 * it, because Chrome cannot silently install an unpacked extension. */
export default function ExtensionInstall({ onChange }: { onChange?: () => void } = {}) {
  const { data, error, loading, reload } = useApi<Status>("/setup/extension");
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [placed, setPlaced] = useState<Placed | null>(null);
  const checkAgain = async () => { await reload(); onChange?.(); };
  // Never disappear: a missing card was read as "no extension option".
  if (!data) return (
    <section aria-label="Add Visaly to Chrome" className="card mb-4 p-5">
      <h2 className="flex items-center gap-2 text-lg font-semibold">
        <Puzzle className="size-5 text-teal" />Add Visaly to your Chrome</h2>
      <p className="mt-2 flex items-center gap-2 text-sm text-muted" role="status">
        {loading ? <><Spinner className="size-4" />Visaly is checking Chrome…</>
          : <>Visaly could not check Chrome just now{error ? `: ${error}` : ""}.</>}
      </p>
      {!loading && <button className="btn btn-primary mt-3" onClick={checkAgain}>Check again</button>}
    </section>
  );

  const start = async () => {
    setBusy(true);
    try {
      const result = await api<Placed>("/setup/extension/place", {});
      setPlaced(result); onChange?.();
      toast(result.mode === "store"
        ? "Chrome opened at Visaly's page — click Add to Chrome"
        : "Chrome opened — three clicks and it is in", "ok");
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setBusy(false); }
  };

  return (
    <section aria-label="Add Visaly to Chrome" className="card mb-4 p-5">
      <h2 className="flex items-center gap-2 text-lg font-semibold">
        <Puzzle className="size-5 text-teal" />Add Visaly to your Chrome</h2>
      <p className="mt-1 text-sm text-muted">
        This lets Visaly fill forms in your own Chrome, where you are already
        signed in. Click the button and Visaly does everything it can itself;
        you only click Yes / Allow.
      </p>
      {data.installed ? (
        <p className="mt-3 flex items-center gap-2 rounded-xl bg-emerald-50 p-3 text-sm text-emerald-800">
          <Check className="size-4" />Visaly is in your Chrome
          {data.profiles.length ? ` (${data.profiles.join(", ")})` : ""}.</p>
      ) : (
        <p className="mt-3 rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
          👆 {data.store_url
            ? "Chrome will ask once: “Add to Chrome”, then “Add extension”."
            : "Chrome cannot silently install an unpacked extension, so after " +
              "the button you make three clicks: Developer mode, Load unpacked, " +
              "choose the folder (its path is copied for you). Then Allow."}
        </p>
      )}
      {!data.chrome_found && (
        <p className="mt-2 text-sm text-rose-700">
          Google Chrome was not found on this computer yet. Install Chrome first.</p>)}
      <div className="mt-4 flex flex-wrap gap-2">
        <button className="btn btn-primary" disabled={busy} onClick={start}>
          {busy ? <><Spinner className="size-4" />Getting Chrome ready…</>
            : data.installed ? "Open Chrome set-up again" : "Add Visaly to Chrome"}</button>
        <button className="btn btn-ghost" onClick={checkAgain}>Check again</button>
      </div>
      {placed && (
        <div className="mt-4 rounded-2xl bg-canvas p-4">
          <div aria-hidden="true" className="mb-3 text-center text-base leading-8">
            <div>🧩 Visaly in Chrome</div><div>↓ you click Yes / Allow</div>
            <div>📝 Forms fill as they open</div>
          </div>
          <ol className="list-decimal space-y-1 pl-5 text-sm">
            {placed.steps.map((line, i) => <li key={i}>{line}</li>)}
          </ol>
          {placed.pairing && (
            <p className="mt-3 text-sm">Pairing code for Visaly's set-up page in Chrome:
              {" "}<code className="select-all rounded bg-white px-2 py-0.5 font-semibold">
                {placed.pairing.code}</code>
              <span className="block text-xs text-muted">
                Port {placed.pairing.port}. This code never leaves this computer.</span></p>)}
          {placed.honest_limit && (
            <p className="mt-2 text-xs text-muted">{placed.honest_limit}</p>)}
        </div>
      )}
    </section>
  );
}
