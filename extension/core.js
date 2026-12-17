// Visaly extension shared logic (Bit 30): permission state machine, bounded
// retry timing, plain failure words, and the local-only error log rules.
// Pure functions only — no chrome.* calls — so the service worker, popup and
// options page all read the same truth, and tests can run this file in Node.
// Nothing here sends anything anywhere; the log it shapes stays on this
// computer, capped, with no answers and no addresses carrying codes.
globalThis.VisalyExtCore = (() => {
  const HTTPS = "https://*/*";
  const LOG_CAP = 100;
  const LOG_DETAIL = 160;

  // Employer-site permission state. Chrome requires the candidate to grant
  // optional access themselves — no code can grant it silently — so this
  // machine only ever describes what Chrome reports plus what Visaly
  // remembers being asked/granted before (to tell "never asked" from
  // "declined" from "granted once, since revoked").
  //   https: employer-site host access granted now
  //   tabs:  optional tabs permission granted now
  //   asked / declined / everGranted: remembered onboarding history
  const permissionState = (input) => {
    const https = Boolean(input && input.https);
    const tabs = Boolean(input && input.tabs);
    const asked = Boolean(input && input.asked);
    const declined = Boolean(input && input.declined);
    const everGranted = Boolean(input && input.everGranted);
    let state, label, detail;
    if (https && tabs) {
      state = "granted";
      label = "✓ Done. Visaly can work on employer sites.";
      detail = "Forms fill as they open. Visaly can see tab names, " +
        "so it knows which form is where.";
    } else if (https && !tabs) {
      state = "partial-https";
      label = "Visaly can work on employer sites. Tab names are off.";
      detail = "Forms fill as they open. Click “Allow tab names " +
        "only” if you want Visaly to see tab names too.";
    } else if (!https && tabs) {
      state = "partial-tabs";
      label = "Allow is off. Tab names are on.";
      detail = "Visaly cannot fill a form until you click “Fill " +
        "this tab”. Click “Allow Visaly on employer sites” and " +
        "forms fill as they open.";
    } else if (everGranted) {
      state = "revoked";
      label = "Allow is off.";
      detail = "You turned Allow off. “Fill this tab” still works. " +
        "Or click Allow again and forms fill as they open.";
    } else if (declined || asked) {
      state = "declined";
      label = "Allow is off.";
      detail = "“Fill this tab” still works, one click at a time. " +
        "You can click Allow any time.";
    } else {
      state = "not-asked";
      label = "Allow is not on yet.";
      detail = "Click “Allow Visaly on employer sites”. Then click " +
        "Allow. Forms then fill as they open.";
    }
    return {state, https, tabs, canAutoFill: https, label, detail,
            recommended: !(https && tabs)};
  };

  // Truthful server state for popup/options: never claim "paired" is the
  // same as "answering", and tell a wrong/rotated code apart from the app
  // simply not running.
  const serverState = (input) => {
    const paired = Boolean(input && input.paired);
    const status = input && input.status;
    if (!paired) {
      return {state: "unpaired",
              label: "Your code is not in yet. The code is in the " +
                     "Visaly app, on the ‘Add Visaly to Chrome’ " +
                     "screen. Copy it there. Paste it here."};
    }
    if (status === 200) {
      return {state: "ok",
              label: "✓ Done. Visaly is answering on this computer."};
    }
    if (status === 401 || status === 403) {
      return {state: "wrong-code",
              label: "That code did not work. Copy the code in the " +
                     "Visaly app, on the ‘Add Visaly to Chrome’ " +
                     "screen. Paste it here."};
    }
    return {state: "down",
            label: "Visaly is not answering. Is Visaly open on " +
                   "this computer? Open Visaly, then try again."};
  };

  // Bounded injection retry: a tab mid-navigation or a frame being replaced
  // gets a few spaced tries, then a plain message — never an endless loop.
  const RETRY_DELAYS = [400, 1200, 3000];
  const retryDelay = (attempt) =>
    attempt >= 0 && attempt < RETRY_DELAYS.length ? RETRY_DELAYS[attempt] : null;

  // Reconnect to the local app after it restarts: bounded backoff, capped.
  const RECONNECT_DELAYS = [5000, 15000, 30000, 60000];
  const reconnectDelay = (attempt) =>
    RECONNECT_DELAYS[Math.min(Math.max(attempt, 0), RECONNECT_DELAYS.length - 1)];

  // Plain words for injection failures, and whether retrying can help.
  // A page's own CSP does not block extension isolated-world scripts, but
  // browser-internal pages, the Web Store and some locked-down pages refuse
  // outright; those are said plainly, never silently swallowed.
  const classifyInjectError = (message) => {
    const text = String(message || "");
    if (/chrome:\/\/|chrome-extension:\/\/|extensions gallery|web store|Cannot access contents of url/i.test(text)) {
      return {kind: "restricted", retryable: false,
              plain: "Visaly cannot work on this page. Open the " +
                     "employer's form and try there."};
    }
    if (/missing host permission|not been granted|Cannot access/i.test(text)) {
      return {kind: "no-access", retryable: false,
              plain: "Visaly cannot work on this site yet. Click " +
                     "“Fill this tab”, or click “Allow Visaly on " +
                     "employer sites”."};
    }
    if (/no frame|frame.*(removed|gone)|no tab|tab.*closed|receiving end does not exist/i.test(text)) {
      return {kind: "frame-gone", retryable: true,
              plain: "The page moved while Visaly was starting. If the " +
                     "form is still open, click “Fill this tab” again."};
    }
    if (/content security policy|csp|refused to (load|execute)/i.test(text)) {
      return {kind: "csp", retryable: false,
              plain: "This page stopped Visaly. Fill this form " +
                     "yourself, or open it in Visaly."};
    }
    return {kind: "unknown", retryable: true,
            plain: "Visaly could not start on this page. Open the " +
                   "form again and click “Fill this tab”."};
  };

  // Local-only error log shaping: fixed fields only, addresses reduced to
  // origin+path (query strings can carry codes and are dropped), anything
  // credential-shaped redacted, detail truncated, list capped. Answers are
  // never a field here, so they cannot be logged by accident.
  const redact = (text) => String(text || "")
    .replace(/https?:\/\/[^\s"'<>]+/gi, (url) => {
      try { const u = new URL(url); return u.origin + u.pathname; }
      catch (error) { return "[address removed]"; }
    })
    .replace(/\b(token|password|passwd|code|secret|authorization)\b\s*[:=]\s*\S+/gi,
             "$1=[removed]")
    .replace(/\bAPP-[0-9a-f]{6,40}\b/gi, "APP-[removed]")
    .slice(0, LOG_DETAIL);
  const logEntry = (kind, detail, at) => ({
    at: typeof at === "number" ? at : Date.now(),
    kind: String(kind || "note").replace(/[^a-z0-9-]/gi, "").slice(0, 40) || "note",
    detail: redact(detail),
  });
  const capLog = (entries, entry, cap) => {
    const list = Array.isArray(entries) ? entries.slice() : [];
    list.push(entry);
    return list.slice(-(cap || LOG_CAP));
  };

  // Duplicate-injection guard decision: the same tab+address injected a
  // moment ago (navigation + SPA route events fire together) is one
  // injection, not two. An explicit “Fill this tab” always wakes the agent.
  const isDuplicate = (last, tabId, url, now, explicit) => {
    if (explicit || !last) return false;
    return last.tabId === tabId && last.url === url &&
           now - last.at >= 0 && now - last.at < 3000;
  };

  return {HTTPS, LOG_CAP, permissionState, serverState, retryDelay,
          reconnectDelay, classifyInjectError, logEntry, capLog, isDuplicate};
})();
