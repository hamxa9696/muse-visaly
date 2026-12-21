import { useCallback, useEffect, useRef, useState } from "react";
import { parseErrorShape, plainError, VisalyError } from "./errors";

export { plainError } from "./errors";
export type { ErrorShape } from "./errors";

export async function api<T = any>(path: string, body?: unknown): Promise<T> {
  // Bounded end to end: a wedged local server — headers sent but the
  // body stalling included — must become a truthful error with a
  // retry, never an endless "checking" spinner. The timer is cleared
  // only after the body has been read.
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), 15000);
  try {
    const res = await fetch(`/api${path}`, body === undefined
      ? { headers: { "x-visaly-app": "1" }, signal: stop.signal }
      : { method: "POST",
          headers: { "content-type": "application/json", "x-visaly-app": "1" },
          body: JSON.stringify(body), signal: stop.signal });
    let data: any = {};
    try { data = await res.json(); } catch (e) {
      if ((e as Error).name === "AbortError") throw e;
      data = {};  // a body that is not JSON: the status still speaks
    }
    if (!res.ok) {
      // `detail` is usually Visaly's own sentence, but a validation
      // failure sends a list or an object instead: normalize every
      // shape to plain words, never "[object Object]".
      const shape = parseErrorShape(data,
        `Request failed (${res.status}). Try again.`, res.status);
      const err = new VisalyError(shape, res.status);
      (err as any).fromServer = true;  // Visaly's own words, kept as-is
      throw err;
    }
    return data as T;
  } catch (e) {
    if ((e as Error).name === "AbortError") {
      throw new Error("Visaly took too long to answer. Check again.");
    }
    if ((e as any)?.fromServer) throw e;
    throw new Error("Visaly did not answer. Is Visaly open on this computer?");
  } finally { clearTimeout(timer); }
}

/** One request per path at a time, shared by every component polling
 *  it: the desk, the sidebar and the flow card asking for /queue in
 *  the same second is one request, not three. */
const shared = new Map<string, Promise<any>>();
function fetchShared<T>(path: string): Promise<T> {
  let hit = shared.get(path);
  if (!hit) {
    hit = api<T>(path).finally(() => {
      if (shared.get(path) === hit) shared.delete(path);
    });
    shared.set(path, hit);
  }
  return hit;
}

/** Fetch a path, optionally re-fetching every `every` ms. Polls never
 *  overlap (across components either), pause while the tab is hidden,
 *  back off after failures, and a slow older reply never overwrites a
 *  newer one. A failed refresh keeps the last good data (named via
 *  `error`). Changing `path` always fetches the new path, even while
 *  the old one is still in flight. */
export function useApi<T = any>(path: string | null, every = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const live = useRef(true);
  const seq = useRef(0);
  const inFlight = useRef<string | null>(null);
  const queued = useRef(false);
  const failures = useRef(0);
  const load = useCallback(async (): Promise<void> => {
    if (!path) return;
    if (inFlight.current === path) { queued.current = true; return; }
    inFlight.current = path;
    const mine = ++seq.current;
    setLoading(true);
    try {
      const d = await fetchShared<T>(path);
      failures.current = 0;
      if (live.current && mine === seq.current) { setData(d); setError(null); }
    } catch (e) {
      failures.current += 1;
      if (live.current && mine === seq.current) {
        setError(plainError(e, "Visaly did not answer. Is Visaly open on this computer?"));
      }
    } finally {
      if (inFlight.current === path) inFlight.current = null;
      if (live.current && mine === seq.current) setLoading(false);
      // A reload asked for mid-flight (often right after a change was
      // saved) runs once more instead of being dropped.
      if (queued.current && live.current) { queued.current = false; void load(); }
    }
  }, [path]);
  useEffect(() => {
    live.current = true;
    seq.current += 1;
    failures.current = 0;
    setData(null); setError(null); setLoading(Boolean(path));
    if (path) void load();
    return () => { live.current = false; };
  }, [load, path]);
  useEffect(() => {
    if (!path || !every) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    const schedule = () => {
      if (stopped) return;
      // Back off while Visaly is not answering: every, 2x, 4x, 8x,
      // never slower than once a minute.
      const wait = Math.min(every * 2 ** Math.min(failures.current, 3), 60000);
      timer = setTimeout(tick, wait);
    };
    const tick = () => {
      if (stopped) return;
      if (document.hidden) { schedule(); return; }  // pause unseen polls
      void load().then(schedule, schedule);
    };
    const onVisible = () => {
      if (document.hidden || stopped) return;
      if (timer) clearTimeout(timer);
      void load().then(schedule, schedule);
    };
    document.addEventListener("visibilitychange", onVisible);
    schedule();
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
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
