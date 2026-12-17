import { useCallback, useEffect, useRef, useState } from "react";

export async function api<T = any>(path: string, body?: unknown): Promise<T> {
  // Bounded: a wedged local server must become a truthful error with a
  // retry, never an endless "checking" spinner.
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), 15000);
  let res: Response;
  try {
    res = await fetch(`/api${path}`, body === undefined
      ? { headers: { "x-visaly-app": "1" }, signal: stop.signal }
      : { method: "POST",
          headers: { "content-type": "application/json", "x-visaly-app": "1" },
          body: JSON.stringify(body), signal: stop.signal });
  } catch (e) {
    if ((e as Error).name === "AbortError") {
      throw new Error("Visaly took too long to answer. Check again.");
    }
    throw new Error("Visaly did not answer. Is Visaly open on this computer?");
  } finally { clearTimeout(timer); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
  return data as T;
}

/** Fetch a path, optionally re-fetching every `every` ms. Polls never
 *  overlap, a slow older reply never overwrites a newer one, and a
 *  failed refresh keeps the last good data (named via `error`). */
export function useApi<T = any>(path: string | null, every = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const live = useRef(true);
  const seq = useRef(0);
  const inFlight = useRef(false);
  const load = useCallback(async () => {
    if (!path || inFlight.current) return;
    inFlight.current = true;
    const mine = ++seq.current;
    setLoading(true);
    try {
      const d = await api<T>(path);
      if (live.current && mine === seq.current) { setData(d); setError(null); }
    } catch (e) {
      if (live.current && mine === seq.current) setError((e as Error).message);
    } finally {
      inFlight.current = false;
      if (live.current && mine === seq.current) setLoading(false);
    }
  }, [path]);
  useEffect(() => {
    live.current = true;
    seq.current += 1;
    setData(null); setError(null); setLoading(Boolean(path));
    if (!path) return;
    load();
    const t = every ? setInterval(load, every) : undefined;
    return () => { live.current = false; if (t) clearInterval(t); };
  }, [load, every, path]);
  return { data, error, loading, reload: load, setData };
}

export type Job = {
  id: string; title: string; company: string; location: string; country?: string; remote: boolean;
  tier: number; tier_label: string; sponsorship: string; source: string; board: string;
  family: string | null; first_seen: string; saved: string | null; url: string;
  country_name: string; route_kind: "programme" | "register" | "ad" | "none";
  category: "sales" | "delivery" | "customer_success" | "coordination" | null;
  collar: "white" | "blue" | null;
  posted_at?: string | null; closes_at?: string | null; last_seen?: string | null;
  chance?: number; size?: "small" | "medium" | "large"; restriction?: string | null;
};
export type Task = {
  id: string; kind: string; ref: string | null; status: string; progress: string | null;
  error: string | null; result: any; created_at: string; finished_at: string | null; payload: any;
};

export function ago(iso?: string | null) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (!Number.isFinite(s)) return "";
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}
