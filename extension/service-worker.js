// Visaly extension service worker (Bits 29-30). A relay and injector only:
// it talks to Visaly on this computer (127.0.0.1, paired port + token) and
// puts the bundled fill.js/agent.js into a tab the candidate invoked it on,
// or into employer pages whose site access the candidate granted. It never
// presses Submit, loads no remote code, and relays only allowlisted filler
// paths, so it cannot be used as a general bridge to Visaly's API.
//
// Robustness (Bit 30): pairing and onboarding history live in storage.local
// (they survive service-worker restarts, browser restarts and extension
// updates); claims and the duplicate-injection guard live in
// storage.session. Injection retries are bounded with backoff and failures
// are said plainly. A local-only, capped error log (no answers, no
// addresses with codes, nothing sent anywhere) records state changes so
// the popup/options can tell the truth. Employer-site access is an
// optional grant Chrome requires the candidate to give — this worker can
// detect granted/partial/revoked, never grant it silently.
importScripts("core.js");
const core = globalThis.VisalyExtCore;
const BUILD = "bit84-1";
const ALLOWED = /^[/](pending|panel|done|hello|sent|typed|seen|trace|survival)([/?]|$)/;
const ALLOWED_APP = /^[/](pending|session|answer|guide|choose|operate|operated|open|decline)[/]APP-[0-9a-f]{6,40}([/?]|$)/;

// Chrome API promises are not a liveness guarantee: a waking worker, a
// busy profile or a wedged permission service can leave one pending.
// Every read that feeds a user-visible check therefore races a 3s bound
// and falls back truthfully instead of stranding "Checking…".
const storageGet = (area, keys) => core.bounded(
  () => chrome.storage[area].get(keys).catch(() => ({})),
  core.CHECK_TIMEOUT_MS, {});
const storageSet = (area, patch) => core.bounded(
  async () => {
    try { await chrome.storage[area].set(patch); return true; }
    catch (error) { return false; }
  }, core.CHECK_TIMEOUT_MS, false);
const containsPermission = (want) => new Promise((resolve) => {
  let done = false;
  const finish = (value) => {
    if (done) return;
    done = true;
    clearTimeout(timer);
    resolve(value);
  };
  const timer = setTimeout(() => finish(null), core.CHECK_TIMEOUT_MS);
  try {
    // Callback form (lastError) and promise form are both honoured:
    // whichever answers first wins; neither answering is "unknown".
    const maybePromise = chrome.permissions.contains(want, (granted) =>
      finish(chrome.runtime.lastError ? null : Boolean(granted)));
    if (maybePromise && typeof maybePromise.then === "function") {
      maybePromise.then((granted) => finish(Boolean(granted)),
                        () => finish(null));
    }
  } catch (error) { finish(null); }
});

const pairing = async () => {
  const kept = await storageGet("local", ["port", "token"]);
  const port = Number(kept.port || 8765);
  return {port: Number.isInteger(port) && port >= 1024 && port <= 65535 ? port : 8765,
          token: String(kept.token || "")};
};

// --- local-only error log: capped, fixed fields, never leaves this computer
let logChain = Promise.resolve();
const note = (kind, detail) => {
  logChain = logChain.then(async () => {
    const kept = (await storageGet("local", "errorLog")).errorLog;
    await storageSet("local",
      {errorLog: core.capLog(kept, core.logEntry(kind, detail))});
  }).catch(() => {});
  return logChain;
};

// --- server reachability: truthful state + bounded reconnect after restart
let lastServer = null;      // "ok" | "down" | "wrong-code" | "unpaired"
let reconnects = 0;
let reconnectTimer = null;
const scheduleReconnect = () => {
  if (reconnectTimer) return;
  // setTimeout dies with the worker; that is fine — the next popup open,
  // tab load, browser start or extension update re-checks at once, and the
  // agent in the page retries on its own bounded backoff (Bit 22). No
  // alarms permission is taken just to poll a local app.
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    reconnects += 1;
    hello();
  }, core.reconnectDelay(reconnects));
};
const sawServer = (state) => {
  if (state !== lastServer) {
    if (lastServer !== null || state !== "ok") {
      note("server-" + state, state === "ok"
        ? "Visaly on this computer is answering again."
        : "Visaly on this computer: " + state + ".");
    }
    lastServer = state;
  }
  if (state === "ok") {
    reconnects = 0;
    if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
  } else if (state === "down") {
    scheduleReconnect();
  }
};

// Bit 80: the server can move to a spare number (stale process held
// 8765, single-server cleanup adopted another). Everyday calls used
// only the saved number, so a moved server looked dead until the
// person re-paired. On a down call, rescan every number once
// (identity first, code only to Visaly), save the proven number and
// retry. Throttled so a truly closed app is not scanned in a loop.
let lastRediscover = 0;
const rediscoverPort = async (token, exceptPort) => {
  const now = Date.now();
  if (now - lastRediscover < 30000) return null;
  lastRediscover = now;
  const ports = core.pairingPorts(exceptPort)
    .filter((port) => port !== exceptPort);
  const probed = await Promise.all(ports.map((port) => probe(port)));
  for (let i = 0; i < ports.length; i++) {
    if (probed[i].kind !== "visaly" && probed[i].kind !== "stale-app") {
      continue;
    }
    try {
      const reply = await timedFetch(
        "http://127.0.0.1:" + ports[i] + "/api/filler/hello" +
          "?home=extension&build=" + BUILD,
        {method: "POST",
         headers: {"X-Visaly": token, "Content-Type": "application/json"},
         body: JSON.stringify({})}, 4000);
      if (reply.status === 200) {
        await storageSet("local", {port: ports[i]});
        note("server-moved", "Visaly moved to number " + ports[i] +
             "; the new number is saved.");
        return ports[i];
      }
    } catch (error) { /* keep scanning */ }
  }
  return null;
};
const callOn = async (port, token, path, body, timeoutMs) => {
  const mark = path + (path.includes("?") ? "&" : "?") + "home=extension&build=" + BUILD;
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), timeoutMs || 8000);
  try {
    const reply = await fetch("http://127.0.0.1:" + port + "/api/filler" + mark, {
      method: body === undefined ? "GET" : "POST",
      headers: Object.assign({"X-Visaly": token},
        body === undefined ? {} : {"Content-Type": "application/json"}),
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: stop.signal,
    });
    return {status: reply.status, json: await reply.json().catch(() => null)};
  } catch (error) {
    return null;  // down on this number; caller decides rescan/report
  } finally { clearTimeout(timer); }
};
const call = async (path, body, timeoutMs) => {
  if (!ALLOWED.test(path || "") && !ALLOWED_APP.test(path || "")) return null;
  const {port, token} = await pairing();
  if (!token) { sawServer("unpaired"); return null; }
  let reply = await callOn(port, token, path, body, timeoutMs);
  if (!reply) {
    const moved = await rediscoverPort(token, port);
    if (moved) reply = await callOn(moved, token, path, body, timeoutMs);
  }
  if (!reply) {
    sawServer("down");  // Visaly not running / restarting: reconnect is scheduled
    return null;
  }
  sawServer(reply.status === 200 ? "ok"
    : reply.status === 401 || reply.status === 403 || reply.status === 404 ? "wrong-code" : "down");
  return reply;
};
const hello = async (timeoutMs) => {
  const {port, token} = await pairing();
  // Permission state rides along as setup proof (state only, no pages or
  // answers), so Visaly's first screen can say Done/Needs you truthfully.
  const permission = token ? await permissionNow().catch(() => null) : null;
  const reply = token ? await call("/hello", {permission}, timeoutMs) : null;
  const server = core.serverState(
    {paired: Boolean(token), status: reply ? reply.status : null});
  return {paired: Boolean(token), port: port,
          reachable: server.state === "ok", server: server.state,
          serverLabel: server.label, serverNext: server.next,
          serverTone: server.tone, build: BUILD};
};

// --- pairing: check first, save only on proof. The old flow saved whatever
// was pasted, then reported a tiny generic failure — a wrong code silently
// replaced a working one. Now: clean the code, probe each candidate number
// (the one on the page, then 8765, then 8766) by reading its front page
// WITHOUT the code, and only send the code to a service that shows itself
// to be Visaly. Storage is written only after Visaly accepts the code
// (200), so a failed check never overwrites a good pairing. The code is
// never logged; the log gets the outcome and the number only.
const timedFetch = async (url, options, ms) => {
  // The bound covers the BODY, not just the headers: a server that
  // answers at once then stalls its body used to hang pairing for
  // ever, because the timer was cleared when fetch() resolved.
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), ms);
  try {
    const reply = await fetch(url, Object.assign({}, options, {signal: stop.signal}));
    const text = await reply.text();
    let json = null;
    try { json = JSON.parse(text); } catch (error) { json = null; }
    if (!json || (typeof json === "object" && !Object.keys(json).length)) {
      // A body already read as text cannot be re-read as JSON in a
      // real browser (this then fails harmlessly); where the reply
      // object still offers it, honour it.
      try {
        const offered = await reply.json();
        if (offered && typeof offered === "object") json = offered;
      } catch (error) { /* text above is the body */ }
    }
    return {status: reply.status, text: async () => text,
            json: async () => json};
  } finally { clearTimeout(timer); }
};
const probe = async (port) => {
  // Identity first (Bit 48): a current Visaly names itself, its pairing
  // protocol and the extension build it expects — all before the code is
  // sent. An older Visaly has no identity answer, so fall back to its
  // front page title and report it as stale, not as a stranger.
  try {
    const reply = await timedFetch(
      "http://127.0.0.1:" + port + "/api/filler/identity",
      {method: "GET"}, 2500);
    const json = await reply.json().catch(() => null);
    if (reply.status === 200 && core.isVisalyIdentity(json)) {
      return {kind: "visaly", identity: json, status: 200};
    }
    if (reply.status === 404 || reply.status === 403) {
      const page = await timedFetch("http://127.0.0.1:" + port + "/",
                                     {method: "GET"}, 2500);
      const text = await page.text().catch(() => "");
      return core.isVisalyPage(text)
        ? {kind: "stale-app", identity: null, status: reply.status}
        : {kind: "other", identity: null, status: reply.status};
    }
    return {kind: "other", identity: null, status: reply.status};
  } catch (error) {
    return {kind: "down", identity: null, status: null};
  }
};
const pair = async (message) => {
  const saved = await pairing();
  const entered = Number(message && message.port);
  const enteredValid = Number.isInteger(entered) &&
    entered >= 1024 && entered <= 65535;
  let code = core.cleanCode(message && message.code);
  if (!code && saved.token) code = saved.token;  // empty box: re-check saved
  const finish = (state, extra) => {
    const result = Object.assign(
      core.pairingResult(state, Object.assign(
        {keptSaved: Boolean(saved.token) && state !== "saved" &&
                    state !== "saved-unverified"}, extra)),
      extra || {});
    // Every failure carries a safe diagnostic (stage/status/number/builds,
    // never the code) the person can send to support.
    if (!result.ok && state !== "checking") {
      result.diagnostic = core.diagnostic(
        result.stage || state,
        {status: result.status, port: result.port, build: BUILD,
         appBuild: result.appBuild});
    }
    note("pairing-" + result.state,
         result.title + (result.port ? " Number " + result.port + "." : "") +
         (result.diagnostic ? " " + result.diagnostic : ""));
    return result;
  };
  if (!code) return finish("no-code", {port: enteredValid ? entered : saved.port,
                                       stage: "code"});
  if (message && message.port !== undefined && message.port !== null &&
      message.port !== "" && !enteredValid) {
    return finish("bad-port", {port: saved.port, stage: "port"});
  }
  const permission = await permissionNow().catch(() => null);
  let sawOther = null;   // {port, status} of the foreign answer
  let sawWrongCode = false;
  let sawStaleApp = null;  // {port, status, appBuild}
  let failure = null;  // {state, status, port, appBuild, stage}
  // Bit 80: probe every number at once. Sequential probing took up
  // to 30s when a firewall dropped (not refused) each number.
  const ports = core.pairingPorts(enteredValid ? entered : saved.port);
  const probed = await Promise.all(ports.map((port) => probe(port)));
  for (let i = 0; i < ports.length; i++) {
    const port = ports[i];
    const found = probed[i];
    if (found.kind === "down") continue;
    if (found.kind === "other") {  // never send code
      if (!sawOther) sawOther = {port: port, status: found.status};
      continue;
    }
    // Bit 52 — the hello is authoritative, the identity probe is not.
    // Live failure: a complete fresh install still answered identity
    // 404 (an older Visaly process, an older installed package, or a
    // second copy held the number) and pairing refused before ever
    // asking the one question that matters: does Visaly accept this
    // code? A service that has shown itself to be Visaly (identity
    // answer OR its own front page) always gets the hello. Build
    // mismatch older/newer is a warning on success, never a block:
    // the pairing protocol is backward compatible, and only a wrong
    // code, a foreign service, or no answer may fail pairing.
    let warning = "";
    let appBuild = "";
    if (found.kind === "stale-app") {
      if (!sawStaleApp) sawStaleApp = {port: port, status: found.status, appBuild: ""};
      warning = "Note: the Visaly app answering is an older copy " +
        "(it has no build identity). Pairing still works; update " +
        "and reopen Visaly when you can so both sides match.";
    }
    const identity = found.identity;
    if (identity && identity.extension_build) {
      appBuild = identity.extension_build;
      if (identity.extension_build !== BUILD) {
        const older = core.olderSide(identity.extension_build, BUILD);
        warning = older === "app"
          ? "Note: the Visaly app (" + appBuild + ") is older than " +
            "Visaly in Chrome (" + BUILD + "). Pairing still works; " +
            "update and reopen Visaly when you can."
          : "Note: Visaly in Chrome (" + BUILD + ") is older than " +
            "the Visaly app (" + appBuild + "). Pairing still " +
            "works; reload the extension folder when you can.";
        if (!sawStaleApp && older === "app") {
          sawStaleApp = {port: port, status: 200, appBuild: appBuild};
        }
      }
    }
    if (identity && identity.pairing_ready === false) {
      // Token store unreadable: hello would refuse like a wrong code
      // and mislead. Keep this one as a named server error, but still
      // scan other numbers — another copy may be healthy.
      failure = {state: "server-error", status: 503, port: port,
                 stage: "hello", appBuild: appBuild};
      continue;
    }
    // Hello, with one retry: a busy/starting Visaly (the live failure
    // behind Bit 48) gets a second, longer chance before any red banner.
    let status = null;
    let timedOut = false;
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        const reply = await timedFetch(
          "http://127.0.0.1:" + port + "/api/filler/hello" +
            "?home=extension&build=" + BUILD,
          {method: "POST",
           headers: {"X-Visaly": code, "Content-Type": "application/json"},
           body: JSON.stringify({permission})},
          8000);
        status = reply.status;
        await reply.text().catch(() => "");
        timedOut = false;
      } catch (error) {
        status = null;
        timedOut = true;  // Visaly's identity answered, then it stalled
      }
      if (status === 200 || status === 401 || status === 403 ||
          status === 404) break;
      if (attempt === 0) {
        await new Promise((resolve) => setTimeout(resolve, 800));
      }
    }
    if (status === 200) {
      // Proof first, save second — then verify the saved pairing end to
      // end with a hello that carries the permission state, so the app's
      // setup screen sees the same proof the candidate just saw. If only
      // that confirmation stalls, the code IS saved: say so truthfully
      // instead of the old generic error claiming nothing was saved.
      const stored = await storageSet("local", {port: port, token: code});
      const readBack = stored ? await pairing() : null;
      if (!stored || !readBack || readBack.port !== port ||
          readBack.token !== code) {
        // Storage refused or timed out: the code was accepted but
        // NOT saved, so saying "saved" would strand the next start.
        return finish("error", {port: port, stage: "storage",
          title: "Your code was accepted, but Chrome would not save it.",
          detail: "Visaly checked your code and it worked, but " +
            "saving it in Chrome failed, so nothing new was saved." +
            (saved.token
              ? " Your older saved code is still saved — nothing was changed."
              : ""),
          next: "Click “Check and save code” once more. If it " +
            "keeps failing, close Chrome completely, open it again, " +
            "and retry."});
      }
      sawServer("ok");
      const verified = await hello(core.CHECK_TIMEOUT_MS);
      if (!verified.reachable) {
        return finish("saved-unverified", {port: port, stage: "verify",
          warning: warning, appBuild: appBuild,
          moved: port !== entered,
          allowDone: Boolean(permission && permission.state === "granted")});
      }
      return finish("saved", {port: port, warning: warning,
        appBuild: appBuild, moved: port !== entered,
        allowDone: Boolean(permission && permission.state === "granted")});
    }
    // Visaly itself refused: 401/403, or 404 "Unknown." Either way it is
    // the code, not the app being down — but keep trying other numbers
    // in case a second copy of Visaly there holds this code.
    if (status === 401 || status === 403 || status === 404) {
      sawWrongCode = true;
    } else if (timedOut) {
      failure = {state: "timeout", status: null, port: port,
                 stage: "hello", appBuild: appBuild};
    } else {
      failure = {state: "server-error", status: status, port: port,
                 stage: "hello", appBuild: appBuild};
    }
  }
  const fallbackPort = enteredValid ? entered : saved.port;
  if (sawWrongCode) {
    sawServer("wrong-code");
    return finish("wrong-code", {port: fallbackPort, stage: "hello",
                                 status: 404});
  }
  if (failure) return finish(failure.state, failure);
  if (sawStaleApp) {
    return finish("stale-app", {port: sawStaleApp.port, stage: "probe",
                                status: sawStaleApp.status,
                                appBuild: sawStaleApp.appBuild});
  }
  if (sawOther) return finish("not-visaly",
                              {port: sawOther.port, stage: "probe",
                               status: sawOther.status});
  sawServer(saved.token ? "down" : "unpaired");
  return finish("not-found", {port: fallbackPort, stage: "probe"});
};

// --- employer-site permission: detect granted / partial / revoked / declined
const permissionNow = async () => {
  const [https, tabs, kept] = await Promise.all([
    containsPermission({origins: [core.HTTPS]}),
    containsPermission({permissions: ["tabs"]}),
    storageGet("local", ["permAsked", "permDeclined", "permEverGranted"]),
  ]);
  const unknown = https === null || tabs === null;
  const permission = core.permissionState({
    https: Boolean(https), tabs: Boolean(tabs), unknown,
    checkFailed: unknown, asked: kept.permAsked,
    declined: kept.permDeclined, everGranted: kept.permEverGranted});
  if (unknown) {
    permission.diagnostic = core.checkDiagnostic("permission",
                                                 {build: BUILD});
    note("permission-check-timeout", permission.diagnostic);
  }
  return permission;
};
const rememberPermission = async (patch) => {
  await storageSet("local", patch);
};
chrome.permissions.onAdded.addListener(async (added) => {
  const origins = (added && added.origins) || [];
  const perms = (added && added.permissions) || [];
  if (origins.includes(core.HTTPS) || perms.includes("tabs")) {
    await rememberPermission({permAsked: true, permDeclined: false,
                              permEverGranted: true});
    note("permission-granted",
         origins.includes(core.HTTPS) ? "Employer-site access granted."
                                      : "Tab-title access granted.");
  }
  if (origins.includes(core.HTTPS)) injectOpenTabs();  // forms already open fill now
  hello();  // setup proof must learn of the grant at once, even if
            // the options page is already closed (Bit 56 stuck guide)
});
chrome.permissions.onRemoved.addListener(async (removed) => {
  const origins = (removed && removed.origins) || [];
  const perms = (removed && removed.permissions) || [];
  if (origins.includes(core.HTTPS) || perms.includes("tabs")) {
    note("permission-revoked",
         origins.includes(core.HTTPS)
           ? "Employer-site access revoked; “Fill this tab” still works."
           : "Tab-title access revoked.");
    hello();  // setup proof must learn of the revocation at once,
              // not keep showing the last granted hello as Done
  }
});

// --- claims: which tab holds which application (session-scoped, all windows)
let claimsChain = Promise.resolve();
const claims = (change) => {
  // Serialised read-modify-write: two tabs claiming at the same
  // moment used to read the same map and the second save lost the
  // first tab's claim.
  const run = claimsChain.then(async () => {
    const kept = (await storageGet("session", "claims")).claims || {};
    if (change) { change(kept); await storageSet("session", {claims: kept}); }
    return kept;
  });
  claimsChain = run.catch(() => {});
  return run;
};

// --- injection: duplicate guard + bounded retry + plain failure
const inFlight = new Map();  // tabId -> promise, this worker's lifetime
let injectChain = Promise.resolve();  // serialises lastInject updates
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const placeOnce = async (tabId, url, explicit) => {
  if (!/^https?:/.test(url || "")) {
    return {ok: false, kind: "restricted",
            plain: "Visaly fills web pages only. Open the employer's " +
                   "form in a tab and click “Fill this tab”."};
  }
  // Guard survives a worker restart: last injection per tab is in session
  // storage, so navigation + SPA events (or a restarted worker) do not
  // inject twice into the same page a moment apart. The agent itself is
  // also idempotent (Bit 22) — this just avoids the churn.
  const kept = (await storageGet("session", "lastInject")).lastInject || {};
  if (core.isDuplicate(kept[tabId], tabId, url, Date.now(), explicit)) {
    return {ok: true, duplicate: true};
  }
  let failure = null;
  for (let attempt = 0; ; attempt += 1) {
    try {
      const injected = await core.bounded(
        () => chrome.scripting.executeScript(
          {target: {tabId}, files: ["fill.js", "agent.js"]}),
        10000, null);
      if (injected === null) {
        throw new Error("No frame with id 0 (injection timed out)");
      }
      // Serialised read-modify-write: tabs injected together (grant,
      // update, startup) must not clobber each other's guard record.
      injectChain = injectChain.then(async () => {
        const fresh = (await storageGet("session", "lastInject"))
          .lastInject || {};
        fresh[tabId] = {tabId, url, at: Date.now()};
        const trimmed = Object.fromEntries(Object.entries(fresh).slice(-50));
        await storageSet("session", {lastInject: trimmed});
      }).catch(() => {});
      await injectChain;
      return {ok: true, attempts: attempt + 1};
    } catch (error) {
      failure = core.classifyInjectError(error && error.message);
      const delay = failure.retryable ? core.retryDelay(attempt) : null;
      if (delay === null) break;
      await sleep(delay);  // tab navigating / frame replaced: bounded retry
    }
  }
  // Never silent: explicit clicks get the plain words back; auto-fill
  // failures land in the local log and the popup status.
  note("inject-" + failure.kind, failure.plain + " Page: " + url);
  await storageSet("session",
    {lastInjectFailure: {kind: failure.kind, plain: failure.plain,
                         at: Date.now()}});
  return {ok: false, kind: failure.kind, plain: failure.plain};
};
const place = (tabId, url, explicit) => {
  if (inFlight.has(tabId) && !explicit) return inFlight.get(tabId);
  const run = placeOnce(tabId, url, explicit)
    .finally(() => { if (inFlight.get(tabId) === run) inFlight.delete(tabId); });
  inFlight.set(tabId, run);
  return run;
};
// After a grant, an update/reload, or browser start: employer forms that
// are already open (any window) get the agent without waiting for a reload.
// Without the grant their addresses are withheld and nothing is injected.
const injectOpenTabs = async () => {
  const perm = await permissionNow();
  if (!perm.canAutoFill) return;
  const tabs = await core.bounded(() => chrome.tabs.query({}).catch(() => []),
    core.CHECK_TIMEOUT_MS, []);
  for (const tab of tabs) {
    if (tab.status === "complete" && /^https:/.test(tab.url || "")) {
      place(tab.id, tab.url, false);
    }
  }
};

// Auto-fill only where the candidate granted site access: without a grant
// the tab URL is withheld and injection is refused, so nothing happens on
// pages the candidate did not choose. The popup's "Fill this tab" works
// anywhere through activeTab, one explicit click at a time. SPA route
// changes re-inject (duplicate-guarded) to wake the agent (Bit 22).
chrome.tabs.onUpdated.addListener((tabId, change, tab) => {
  if (change.status === "complete" || change.url) {
    place(tabId, change.url || tab.url, false);
  }
});
chrome.tabs.onCreated.addListener(async (tab) => {
  const from = tab.openerTabId !== undefined && (await claims())[tab.openerTabId];
  if (from) await claims((kept) => { kept[tab.id] = from; });
});
chrome.tabs.onRemoved.addListener(async (tabId) => {
  if ((await claims())[tabId]) await claims((kept) => { delete kept[tabId]; });
  injectChain = injectChain.then(async () => {
    const kept = (await storageGet("session", "lastInject")).lastInject || {};
    if (kept[tabId]) {
      delete kept[tabId];
      await storageSet("session", {lastInject: kept});
    }
  }).catch(() => {});
  await injectChain;
});

// Token rotation / re-pair: pair() writes storage.local only after Visaly
// accepts the code; a changed port or code is re-tested at once so popup
// status is truthful without a restart. The code itself is never logged.
chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && (changes.token || changes.port)) {
    note("pairing-changed", "Pairing port/code changed; re-testing.");
    lastServer = null;
    hello();
  }
});

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  const fromExtension = sender.id === chrome.runtime.id;
  if (!fromExtension) return false;
  if (message.op === "call") {
    call(message.path, message.body).then(respond).catch(() => respond(null));
    return true;
  }
  if (message.op === "pair") {  // options: check the code, save only on 200
    pair(message).then(respond).catch(() =>
      respond(core.pairingResult("error", {})));
    return true;
  }
  if (message.op === "panel" && sender.tab) {
    chrome.sidePanel.open({windowId: sender.tab.windowId})
      .then(() => respond(true)).catch(() => respond(false));
    return true;
  }
  if (message.op === "claim" && sender.tab) {
    const tab = sender.tab.id;
    claims(message.app ? (kept) => { kept[tab] = message.app; } : null)
      .then((kept) => respond({app: kept[tab] || null, tab: tab}));
    return true;
  }
  if (message.op === "status") {  // popup/options: paired? answering? access?
    (async () => {
      const [server, permission, kept] = await Promise.all([
        hello(core.CHECK_TIMEOUT_MS), permissionNow(),
        storageGet("session", "lastInjectFailure"),
      ]);
      respond(Object.assign(server, {permission: permission,
        lastInjectFailure: kept.lastInjectFailure || null}));
    })().catch(() => respond({
      paired: false, port: 8765, reachable: false, server: "down",
      serverLabel: "Visaly in Chrome could not finish its check.",
      serverNext: "Next click: “Check Allow again”, or close and " +
                  "reopen this page.",
      serverTone: "failure", build: BUILD,
      permission: Object.assign(core.permissionState(
        {unknown: true, checkFailed: true}),
        {diagnostic: core.checkDiagnostic("status", {build: BUILD})}),
      lastInjectFailure: null}));
    return true;
  }
  if (message.op === "fill-tab" && Number.isInteger(message.tabId)) {
    place(message.tabId, message.url, true).then(respond).catch(() =>
      respond({ok: false, kind: "unknown", plain:
        "Visaly could not start on this page. Click “Fill this tab” again."}));
    return true;
  }
  if (message.op === "permission-asked") {  // options onboarding bookkeeping
    rememberPermission({permAsked: true,
                        permDeclined: Boolean(message.declined)})
      .then(() => permissionNow()).then(respond)
      .catch(() => respond(core.permissionState(
        {unknown: true, checkFailed: true})));
    return true;
  }
  if (message.op === "error-log") {  // options: show the local log, capped
    storageGet("local", "errorLog")
      .then((kept) => respond({entries: kept.errorLog || []}))
      .catch(() => respond({entries: []}));
    return true;
  }
  return false;
});

// First run opens onboarding (pairing + the recommended employer-site
// grant, which only the candidate can give). An update/reload resumes:
// pairing persists in storage, open granted forms are re-injected, and a
// missing pairing simply shows as "not paired" — re-pair, never guess.
chrome.runtime.onInstalled.addListener((details) => {
  note("installed", "Extension " + details.reason + " (" + BUILD + ").");
  hello();
  if (details.reason === "install") {
    chrome.runtime.openOptionsPage().catch(() => {});
  } else {
    injectOpenTabs();
  }
});
chrome.runtime.onStartup.addListener(() => { hello(); injectOpenTabs(); });
