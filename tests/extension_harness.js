// Bit 30 test harness: runs extension/core.js and extension/service-worker.js
// in Node with a mocked chrome.* and fetch, so permission states, worker
// restart/reconnect, injection retry/duplicate guard, server down/up and
// token rotation are exercised without a browser. The real-Chromium load
// is covered separately in test_extension.py (render gate).
// Usage: node tests/extension_harness.js extension/  -> JSON verdicts.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const EXT = process.argv[2];
const coreSrc = fs.readFileSync(path.join(EXT, "core.js"), "utf8");
const workerSrc = fs.readFileSync(path.join(EXT, "service-worker.js"), "utf8");
const results = {};
const check = (name, cond, extra) => {
  results[name] = cond ? "pass" : "FAIL " + JSON.stringify(extra || "");
};
const flush = async () => { for (let i = 0; i < 120; i++) await new Promise(setImmediate); };

function makeWorld(shared) {
  // shared: {local:{}, session:{}} survives a simulated worker restart.
  const world = {
    shared, listeners: {}, fetchCalls: [], executeCalls: [],
    fetchBehaviour: () => ({status: 200, json: async () => ({})}),
    executeBehaviour: () => Promise.resolve([{}]),
    permissions: {https: false, tabs: false},
    tabsList: [], openedOptions: 0, timers: [],
  };
  const area = (store) => ({
    get: async (keys) => {
      const out = {};
      for (const k of [].concat(keys)) if (k in store) out[k] = store[k];
      return out;
    },
    set: async (patch) => { Object.assign(store, patch); },
  });
  const on = (name) => ({addListener: (fn) => { world.listeners[name] = fn; }});
  world.chrome = {
    runtime: {id: "ext-id", onMessage: on("message"),
              onInstalled: on("installed"), onStartup: on("startup"),
              openOptionsPage: async () => { world.openedOptions += 1; }},
    storage: {local: area(shared.local), session: area(shared.session),
              onChanged: on("storageChanged")},
    permissions: {
      contains: async (want) => want.origins
        ? world.permissions.https : world.permissions.tabs,
      onAdded: on("permAdded"), onRemoved: on("permRemoved"),
    },
    tabs: {onUpdated: on("tabUpdated"), onCreated: on("tabCreated"),
           onRemoved: on("tabRemoved"),
           query: async () => world.tabsList},
    scripting: {executeScript: (spec) => {
      world.executeCalls.push(spec);
      return world.executeBehaviour(spec);
    }},
    sidePanel: {open: async () => {}},
  };
  world.fetch = async (url, opts) => {
    world.fetchCalls.push({url, headers: (opts && opts.headers) || {},
                           method: (opts && opts.method) || "GET",
                           body: opts && opts.body});
    const reply = world.fetchBehaviour(url, opts);
    if (reply instanceof Error) throw reply;
    if (!reply.text) {
      reply.text = async () =>
        "<!DOCTYPE html><html><head><title>Visaly</title></head></html>";
    }
    return reply;
  };
  world.setTimeout = (fn, ms) => {
    const timer = {fn, ms, cleared: false};
    world.timers.push(timer);
    return timer;
  };
  world.clearTimeout = (timer) => { if (timer) timer.cleared = true; };
  world.fireTimers = async (maxMs) => {
    for (const timer of world.timers.splice(0)) {
      if (!timer.cleared && timer.ms <= maxMs) { timer.fn(); await flush(); }
      else if (!timer.cleared) world.timers.push(timer);
    }
    await flush();
  };
  world.load = () => {
    const sandbox = {chrome: world.chrome, fetch: world.fetch,
                     setTimeout: world.setTimeout,
                     clearTimeout: world.clearTimeout,
                     AbortController, URL, console};
    sandbox.globalThis = sandbox;
    sandbox.importScripts = (name) => {
      if (name !== "core.js") throw new Error("remote import: " + name);
      vm.runInContext(coreSrc, context);
    };
    const context = vm.createContext(sandbox);
    vm.runInContext(workerSrc, context);
    world.core = sandbox.VisalyExtCore;
    return world;
  };
  world.messageAsync = (message, sender) => new Promise((resolve) => {
    world.listeners.message(message, sender || {id: "ext-id"},
      (reply) => resolve({reply}));
  });
  world.message = async (message, sender) => {
    let reply = "__none__";
    const keep = world.listeners.message(
      message, sender || {id: "ext-id"}, (r) => { reply = r; });
    await flush();
    return {reply, keep};
  };
  return world;
}

(async () => {
  // --- core state machine: every permission state ---
  const bare = makeWorld({local: {}, session: {}}).load();
  const core = bare.core;
  const state = (input) => core.permissionState(input).state;
  check("perm_not_asked", state({}) === "not-asked");
  check("perm_granted", state({https: true, tabs: true}) === "granted");
  check("perm_partial_https", state({https: true}) === "partial-https" &&
        core.permissionState({https: true}).canAutoFill === true);
  check("perm_partial_tabs", state({tabs: true}) === "partial-tabs" &&
        core.permissionState({tabs: true}).canAutoFill === false);
  check("perm_declined", state({asked: true, declined: true}) === "declined");
  check("perm_revoked", state({asked: true, everGranted: true}) === "revoked");
  check("perm_simple_wording",
        /allow is not on yet/i.test(core.permissionState({}).label) &&
        /then click allow/i.test(core.permissionState({}).detail));
  // --- Allow-step UX per state + transitions (Bit 35 dead-end fix) ---
  const ux = (input, opts) =>
    core.permissionUx(core.permissionState(input),
                      opts || {paired: true, reachable: true});
  let u = ux({});
  check("ux_not_asked", u.state === "not-asked" && u.showChoices &&
        u.showDecline && u.choices.recommended.enabled &&
        u.choices.decline.enabled && !u.continue.show &&
        /continue appears/i.test(u.continue.why), u);
  u = ux({asked: true, declined: true});  // not-asked -> declined
  check("ux_declined_fallback_continue", u.state === "declined" &&
        !u.showDecline && !u.choices.decline.enabled &&
        /already chose/i.test(u.choices.decline.why) &&
        u.choices.recommended.enabled && u.continue.show &&
        u.continue.enabled && /fill this tab/i.test(u.detail), u);
  u = ux({https: true, tabs: true});  // declined -> granted
  check("ux_granted_continue_no_dead_end", u.state === "granted" &&
        !u.showChoices && !u.showDecline && u.autoAdvance &&
        u.continue.show && u.continue.enabled &&
        u.continue.action === "summary" &&
        Object.values(u.choices).every((c) => !c.enabled && c.why) &&
        /nothing left to allow/i.test(u.detail), u);
  u = ux({https: true, tabs: true}, {paired: false, reachable: false});
  check("ux_granted_unpaired_continue_to_code",
        u.continue.action === "code" &&
        /code step/i.test(u.continue.label), u);
  u = ux({https: true});  // partial: only tab names remain
  check("ux_partial_https", u.state === "partial-https" &&
        u.choices.tabs.enabled && !u.choices.all.enabled &&
        /already allowed/i.test(u.choices.all.why) &&
        !u.choices.recommended.enabled && !u.showDecline &&
        u.continue.enabled && u.autoAdvance, u);
  u = ux({tabs: true});  // partial: only employer sites remain
  check("ux_partial_tabs", u.state === "partial-tabs" &&
        u.choices.recommended.enabled && u.choices.all.enabled &&
        !u.choices.tabs.enabled &&
        /already allowed/i.test(u.choices.tabs.why) &&
        u.showDecline && /fill this tab/i.test(u.continue.label), u);
  u = ux({asked: true, everGranted: true});  // granted -> revoked mid-flow
  check("ux_revoked_reenables", u.state === "revoked" && u.showChoices &&
        u.showDecline && u.choices.recommended.enabled &&
        u.choices.all.enabled && u.choices.tabs.enabled &&
        u.choices.decline.enabled && u.continue.enabled &&
        /turned off/i.test(u.title), u);
  u = ux({https: true, tabs: true, asked: true, everGranted: true});
  check("ux_revoked_then_regranted", u.state === "granted" &&
        !u.showChoices && u.continue.enabled, u);
  u = ux({unknown: true, checkFailed: true});
  check("ux_unknown_check_timeout_usable", u.state === "unknown" &&
        u.showChoices && u.showDecline &&
        u.choices.recommended.enabled && u.choices.all.enabled &&
        u.choices.tabs.enabled && u.choices.decline.enabled &&
        u.continue.show && u.continue.enabled &&
        /could not check/i.test(u.title) &&
        /check allow again/i.test(u.next) &&
        core.checkDiagnostic("permission", {build: "bit67-1"}) ===
          "VIS-CHECK-PERMISSION-TIMEOUT-Ebit67-1", u);
  check("ux_every_disabled_says_why",
        [{}, {asked: true, declined: true}, {https: true, tabs: true},
         {https: true}, {tabs: true}, {asked: true, everGranted: true}]
          .every((input) => {
            const x = ux(input);
            return Object.values(x.choices)
              .every((c) => c.enabled || c.why.length > 0) &&
              x.title && x.next && x.summary.title;
          }));
  check("server_states",
        core.serverState({paired: false}).state === "unpaired" &&
        core.serverState({paired: true, status: 200}).state === "ok" &&
        core.serverState({paired: true, status: 401}).state === "wrong-code" &&
        core.serverState({paired: true, status: null}).state === "down");
  check("clean_code",
        core.cleanCode("  'abc def'\n“ghi\tjkl” `mno` ") === "abcdefghijklmno" &&
        core.cleanCode(null) === "" && core.cleanCode("a_b-C9") === "a_b-C9");
  check("pairing_ports",
        core.pairingPorts(9000).join() ===
          "9000,8765,8766,8767,8768,8769,8770,8771,8772,8773,8774,8775,8776" &&
        core.pairingPorts(8770)[0] === 8770 &&
        core.pairingPorts("junk").length === 12);
  check("visaly_page_marker",
        core.isVisalyPage("<title>Visaly</title>") &&
        !core.isVisalyPage("<title>Some other app</title>") &&
        !core.isVisalyPage("Visaly was here"));
  check("pairing_result_words",
        /checking/i.test(core.pairingResult("checking").title) &&
        /code saved/i.test(core.pairingResult("saved").title) &&
        /allow visaly on employer sites/i.test(core.pairingResult("saved").next) &&
        /did not work/i.test(core.pairingResult("wrong-code").title) &&
        /not answering/i.test(core.pairingResult("not-found").title) &&
        /not visaly/i.test(core.pairingResult("not-visaly").title) &&
        /no code/i.test(core.pairingResult("no-code").title) &&
        core.pairingResult("saved").tone === "success" &&
        core.pairingResult("wrong-code", {keptSaved: true})
          .detail.includes("still saved"));
  check("retry_bounded", core.retryDelay(0) === 400 &&
        core.retryDelay(2) === 3000 && core.retryDelay(3) === null);
  check("reconnect_capped", core.reconnectDelay(99) === 60000);
  check("inject_classify",
        core.classifyInjectError("Cannot access a chrome:// URL").kind === "restricted" &&
        core.classifyInjectError("Missing host permission for the tab").kind === "no-access" &&
        core.classifyInjectError("No frame with id 0").retryable === true &&
        core.classifyInjectError("Refused to execute: Content Security Policy").kind === "csp");
  const entry = core.logEntry("inject-csp",
    "blocked at https://jobs.example.com/apply?token=sekrit&x=1 token=sekrit APP-abc123");
  check("log_redacted", !entry.detail.includes("sekrit") &&
        !entry.detail.includes("?") && !entry.detail.includes("APP-abc123"),
        entry);
  let log = [];
  for (let i = 0; i < 250; i++) log = core.capLog(log, core.logEntry("n", "d" + i, i));
  check("log_capped", log.length === core.LOG_CAP && log[0].detail === "d150");
  check("duplicate_guard",
        core.isDuplicate({tabId: 1, url: "https://a/", at: 1000}, 1, "https://a/", 2000, false) &&
        !core.isDuplicate({tabId: 1, url: "https://a/", at: 1000}, 1, "https://a/", 2000, true) &&
        !core.isDuplicate({tabId: 1, url: "https://a/", at: 1000}, 1, "https://b/", 2000, false));

  // --- first install opens onboarding; status truthful while unpaired ---
  const shared = {local: {}, session: {}};
  let world = makeWorld(shared).load();
  world.listeners.installed({reason: "install"});
  await flush();
  check("install_opens_onboarding", world.openedOptions === 1);
  let status = (await world.message({op: "status"})).reply;
  check("status_unpaired_not_asked", status.server === "unpaired" &&
        status.permission.state === "not-asked" && status.build === "bit67-1",
        status);

  // --- declined, then granted (partial -> full), open tabs injected ---
  await world.message({op: "permission-asked", declined: true});
  status = (await world.message({op: "status"})).reply;
  check("status_declined", status.permission.state === "declined", status.permission);
  shared.local.port = 8765; shared.local.token = "code-one";
  world.permissions.https = true;
  world.tabsList = [
    {id: 11, windowId: 1, status: "complete", url: "https://jobs.example.com/a"},
    {id: 22, windowId: 2, status: "complete", url: "https://jobs.example.com/b"},
    {id: 33, windowId: 2, status: "loading", url: "https://jobs.example.com/c"},
  ];
  await world.listeners.permAdded({origins: ["https://*/*"], permissions: []});
  await flush();
  check("grant_injects_open_tabs_all_windows",
        world.executeCalls.map((c) => c.target.tabId).sort().join() === "11,22",
        world.executeCalls);
  status = (await world.message({op: "status"})).reply;
  check("status_partial_https_ok", status.permission.state === "partial-https" &&
        status.server === "ok" && status.reachable === true, status);
  world.permissions.tabs = true;
  await world.listeners.permAdded({origins: [], permissions: ["tabs"]});
  status = (await world.message({op: "status"})).reply;
  check("status_granted", status.permission.state === "granted", status.permission);

  // --- duplicate injection guard + explicit wake ---
  const before = world.executeCalls.length;
  world.listeners.tabUpdated(11, {status: "complete"}, {url: "https://jobs.example.com/a"});
  await flush();
  check("duplicate_injection_skipped", world.executeCalls.length === before);
  const explicit = await world.message(
    {op: "fill-tab", tabId: 11, url: "https://jobs.example.com/a"});
  check("explicit_fill_wakes", explicit.reply.ok === true &&
        world.executeCalls.length === before + 1, explicit.reply);

  // --- injection retry bounded, then plain failure ---
  let tries = 0;
  world.executeBehaviour = () => (++tries < 3
    ? Promise.reject(new Error("No frame with id 0")) : Promise.resolve([{}]));
  const retried = world.messageAsync(
    {op: "fill-tab", tabId: 44, url: "https://jobs.example.com/d"});
  await flush(); await world.fireTimers(400); await world.fireTimers(1200);
  check("inject_retry_then_ok", (await retried).reply.ok === true && tries === 3,
        {tries});
  world.executeBehaviour = () =>
    Promise.reject(new Error("Refused to execute: Content Security Policy"));
  const csp = await world.message(
    {op: "fill-tab", tabId: 55, url: "https://jobs.example.com/e"});
  check("inject_csp_plain_no_retry", csp.reply.ok === false &&
        csp.reply.kind === "csp" && /this page stopped visaly/i.test(csp.reply.plain),
        csp.reply);
  status = (await world.message({op: "status"})).reply;
  check("inject_failure_in_status", status.lastInjectFailure &&
        status.lastInjectFailure.kind === "csp", status.lastInjectFailure);

  // --- server down -> truthful status + reconnect; wrong code distinct ---
  world.fetchBehaviour = () => new Error("connection refused");
  status = (await world.message({op: "status"})).reply;
  check("status_server_down", status.server === "down" &&
        status.reachable === false, status);
  check("reconnect_scheduled", world.timers.some((t) => t.ms === 5000 && !t.cleared),
        world.timers.map((t) => t.ms));
  world.fetchBehaviour = () => ({status: 200, json: async () => ({})});
  await world.fireTimers(5000);
  status = (await world.message({op: "status"})).reply;
  check("server_back_up", status.server === "ok", status);
  world.fetchBehaviour = () => ({status: 401, json: async () => ({})});
  status = (await world.message({op: "status"})).reply;
  check("status_wrong_code", status.server === "wrong-code" &&
        /copy the code in the visaly app/i.test(status.serverLabel), status);

  // --- token rotation: storage change re-tests with the new code, unlogged ---
  world.fetchBehaviour = () => ({status: 200, json: async () => ({})});
  shared.local.token = "code-two-rotated";
  world.fetchCalls.length = 0;
  world.listeners.storageChanged({token: {newValue: "code-two-rotated"}}, "local");
  await flush();
  check("rotation_repair_hello", world.fetchCalls.length >= 1 &&
        world.fetchCalls[0].headers["X-Visaly"] === "code-two-rotated",
        world.fetchCalls);
  const logReply = (await world.message({op: "error-log"})).reply;
  const logText = JSON.stringify(logReply.entries);
  check("log_local_no_codes", logReply.entries.length > 0 &&
        !logText.includes("code-one") && !logText.includes("code-two-rotated") &&
        logReply.entries.length <= 100, logReply.entries.length);

  // --- revoked: state + log; fill-tab fallback still offered by status ---
  world.permissions.https = false; world.permissions.tabs = false;
  await world.listeners.permRemoved({origins: ["https://*/*"], permissions: ["tabs"]});
  await flush();
  status = (await world.message({op: "status"})).reply;
  check("status_revoked", status.permission.state === "revoked" &&
        /Fill this tab/.test(status.permission.detail), status.permission);

  // --- worker restart: pairing + history persist, claims persist ---
  await world.message({op: "claim", app: "APP-abc123"}, {id: "ext-id", tab: {id: 11}});
  const restarted = makeWorld(shared).load();
  restarted.permissions.https = true; restarted.permissions.tabs = true;
  restarted.tabsList = [
    {id: 11, windowId: 1, status: "complete", url: "https://jobs.example.com/a"}];
  // session duplicate guard survived too: same tab+address moments later
  restarted.listeners.startup();
  await flush();
  check("restart_resumes_pairing", restarted.fetchCalls.length >= 1 &&
        restarted.fetchCalls[0].headers["X-Visaly"] === "code-two-rotated",
        restarted.fetchCalls);
  status = (await restarted.message({op: "status"})).reply;
  check("restart_status_granted_ok", status.server === "ok" &&
        status.permission.state === "granted", status);
  const claim = (await restarted.message({op: "claim"},
    {id: "ext-id", tab: {id: 11}})).reply;
  check("restart_claim_persists", claim.app === "APP-abc123", claim);

  // --- extension update: no onboarding reopen, open granted forms resume ---
  const updated = makeWorld(shared).load();
  updated.permissions.https = true;
  updated.tabsList = [
    {id: 99, windowId: 3, status: "complete", url: "https://jobs.example.com/z"}];
  updated.listeners.installed({reason: "update"});
  await flush();
  check("update_resumes_without_onboarding", updated.openedOptions === 0 &&
        updated.executeCalls.some((c) => c.target.tabId === 99),
        updated.executeCalls);

  // --- relay allowlist still refuses non-filler paths / foreign senders ---
  const foreign = await updated.message({op: "status"}, {id: "other-ext"});
  const escape = await updated.message({op: "call", path: "/../settings/x"});
  check("relay_guards", foreign.keep === false && escape.reply === null,
        {foreign, escape});

  // --- pairing (Bit 35): probe without the code, save only on proof ---
  const pairWorld = (local, behaviour) => {
    const w = makeWorld({local: local || {}, session: {}}).load();
    w.fetchBehaviour = behaviour;
    return w;
  };
  const identity = (build) => ({app: "Visaly", pairing_protocol: 2,
    extension_build: build || "bit67-1", pairing_ready: true});
  const visalyAt = (ports, goodCode) => (url, opts) => {
    const port = Number(url.match(/127\.0\.0\.1:(\d+)/)[1]);
    if (!ports.includes(port)) return new Error("connection refused");
    if (url.endsWith("/api/filler/identity")) {
      return {status: 200, json: async () => identity(),
              text: async () => JSON.stringify(identity())};
    }
    if (url.endsWith("/")) {
      return {status: 200, json: async () => ({}),
              text: async () => "<title>Visaly</title>"};
    }
    const ok = opts.headers["X-Visaly"] === goodCode;
    return {status: ok ? 200 : 404, json: async () => ({}),
            text: async () => ok ? '{"ok":true}' : "Unknown."};
  };

  // wrong number on the page: falls through to 8766, saves code AND number,
  // the probe carries no code, and the pasted quotes/spaces are cleaned
  let pw = pairWorld({port: 9999, token: "old-good-code"},
                     visalyAt([8766], "fresh-code-123"));
  let paired = (await pw.message(
    {op: "pair", code: " 'fresh-code- 123'\n", port: 9999})).reply;
  check("pair_finds_visaly_on_other_port", paired.ok === true &&
        paired.state === "saved" && paired.port === 8766 &&
        pw.shared.local.port === 8766 &&
        pw.shared.local.token === "fresh-code-123", paired);
  check("pair_probe_sends_no_code",
        pw.fetchCalls.filter((c) => c.url.endsWith("/api/filler/identity"))
          .every((c) => !("X-Visaly" in c.headers)) &&
        pw.fetchCalls.some((c) => c.url.includes("/api/filler/hello") &&
          c.headers["X-Visaly"] === "fresh-code-123" &&
          JSON.parse(c.body).permission.state === "not-asked"),
        pw.fetchCalls);
  check("pair_success_next_is_allow",
        /allow visaly on employer sites/i.test(paired.next), paired);

  // wrong code: Visaly found but refuses (404 "Unknown." today, 401 in
  // other builds) — the good saved code is NOT overwritten
  pw = pairWorld({port: 8765, token: "old-good-code"},
                 visalyAt([8765], "the-real-code"));
  paired = (await pw.message(
    {op: "pair", code: "wrong-code", port: 8765})).reply;
  check("pair_wrong_code_keeps_saved", paired.ok === false &&
        paired.state === "wrong-code" &&
        pw.shared.local.token === "old-good-code" &&
        pw.shared.local.port === 8765 &&
        /still saved/i.test(paired.detail), paired);
  pw.fetchBehaviour = (url, opts) => url.endsWith("/api/filler/identity")
    ? {status: 200, json: async () => identity(),
       text: async () => JSON.stringify(identity())}
    : {status: 401, text: async () => "no"};
  paired = (await pw.message(
    {op: "pair", code: "wrong-code", port: 8765})).reply;
  check("pair_401_is_wrong_code", paired.state === "wrong-code" &&
        pw.shared.local.token === "old-good-code", paired);

  // nothing answering anywhere: down / wrong number, nothing saved
  pw = pairWorld({}, () => new Error("connection refused"));
  paired = (await pw.message(
    {op: "pair", code: "some-code", port: 8765})).reply;
  check("pair_not_found", paired.state === "not-found" &&
        !pw.shared.local.token &&
        pw.fetchCalls.every((c) => c.url.endsWith("/api/filler/identity")),
        paired);

  // something else answers: the code is never sent to it
  pw = pairWorld({}, (url) => url.endsWith("/api/filler/identity")
    ? {status: 404, json: async () => ({}), text: async () => "no"}
    : {status: 200, text: async () => "<title>Router admin</title>"});
  paired = (await pw.message(
    {op: "pair", code: "secret-code-xyz", port: 8765})).reply;
  check("pair_not_visaly_never_sends_code", paired.state === "not-visaly" &&
        pw.fetchCalls.every((c) => !JSON.stringify(c).includes("secret-code-xyz")),
        paired);

  // no code and nothing saved: said plainly, no network at all
  pw = pairWorld({}, visalyAt([8765], "x"));
  paired = (await pw.message({op: "pair", code: "  ", port: 8765})).reply;
  check("pair_no_code", paired.state === "no-code" &&
        pw.fetchCalls.length === 0 && !pw.shared.local.token, paired);

  // empty box with a saved code re-checks the saved code (and fixes a
  // stale saved number when Visaly has moved to 8766)
  pw = pairWorld({port: 8765, token: "saved-code"},
                 visalyAt([8766], "saved-code"));
  paired = (await pw.message({op: "pair", code: "", port: 8765})).reply;
  check("pair_empty_rechecks_saved", paired.ok === true &&
        paired.port === 8766 && pw.shared.local.port === 8766 &&
        pw.shared.local.token === "saved-code", paired);

  // --- Bit 48: handshake, taxonomy, diagnostic ---
  // Bit 52: build mismatch is a warning, hello is authoritative.
  // Newer app + hello accepts -> saved with reload warning.
  pw = pairWorld({port: 8765, token: "old-good-code"}, (url, opts) => {
    if (!url.includes(":8765/")) return new Error("connection refused");
    if (url.endsWith("/api/filler/identity")) {
      return {status: 200, json: async () => identity("bit99-1"),
              text: async () => "{}"};
    }
    const ok = opts.headers["X-Visaly"] === "secret-code-xyz";
    return {status: ok ? 200 : 404, json: async () => ({ok: true}),
            text: async () => "{}"};
  });
  paired = (await pw.message(
    {op: "pair", code: "secret-code-xyz", port: 8765})).reply;
  check("pair_newer_app_saved_with_warning", paired.ok === true &&
        paired.state === "saved" && paired.appBuild === "bit99-1" &&
        /older than the visaly app/i.test(paired.warning) &&
        /pairing still works/i.test(paired.detail) &&
        pw.shared.local.token === "secret-code-xyz" &&
        !paired.diagnostic, paired);

  // THE live failure: identity 404 (old app) + Visaly front page +
  // hello accepts -> saved with warning, never stale-app refusal.
  pw = pairWorld({}, (url, opts) => {
    if (!url.includes(":8765/")) return new Error("connection refused");
    if (url.endsWith("/api/filler/identity")) {
      return {status: 404, json: async () => ({}), text: async () => "no"};
    }
    if (url.endsWith("/")) {
      return {status: 200, text: async () => "<title>Visaly</title>"};
    }
    const ok = opts.headers["X-Visaly"] === "secret-code-xyz";
    return {status: ok ? 200 : 404, json: async () => ({ok: true}),
            text: async () => "{}"};
  });
  paired = (await pw.message(
    {op: "pair", code: "secret-code-xyz", port: 8765})).reply;
  check("pair_identity_404_hello_200_saved", paired.ok === true &&
        paired.state === "saved" && paired.port === 8765 &&
        /older copy/i.test(paired.warning) &&
        pw.shared.local.token === "secret-code-xyz" &&
        pw.fetchCalls.filter((c) => !c.url.includes("/api/filler/hello"))
          .every((c) => !("X-Visaly" in c.headers)), paired);

  // identity 404 + wrong code -> wrong-code (not stale), saved kept
  pw = pairWorld({port: 8765, token: "old-good-code"}, (url, opts) => {
    if (!url.includes(":8765/")) return new Error("connection refused");
    if (url.endsWith("/api/filler/identity")) {
      return {status: 404, json: async () => ({}), text: async () => "no"};
    }
    if (url.endsWith("/")) {
      return {status: 200, text: async () => "<title>Visaly</title>"};
    }
    return {status: 404, json: async () => ({}), text: async () => "Unknown."};
  });
  paired = (await pw.message(
    {op: "pair", code: "wrong-code-xyz", port: 8765})).reply;
  check("pair_identity_404_wrong_code", paired.state === "wrong-code" &&
        pw.shared.local.token === "old-good-code" &&
        paired.diagnostic === "VIS-PAIR-HELLO-404-P8765-Ebit67-1-A-",
        paired);

  // Older app build + hello accepts -> saved with update warning.
  pw = pairWorld({}, (url, opts) => {
    if (!url.includes(":8765/")) return new Error("connection refused");
    if (url.endsWith("/api/filler/identity")) {
      return {status: 200, json: async () => identity("bit48-1"),
              text: async () => "{}"};
    }
    const ok = opts.headers["X-Visaly"] === "secret-code-xyz";
    return {status: ok ? 200 : 404, json: async () => ({ok: true}),
            text: async () => "{}"};
  });
  paired = (await pw.message(
    {op: "pair", code: "secret-code-xyz", port: 8765})).reply;
  check("pair_older_app_saved_with_warning", paired.ok === true &&
        paired.state === "saved" && paired.appBuild === "bit48-1" &&
        /visaly app \(bit48-1\) is older/i.test(paired.warning),
        paired);

  // Foreign on 8765 (hello trap), Visaly on spare 8770: code only
  // ever sent to 8770, saved number updated.
  const visaly8770 = visalyAt([8770], "secret-code-xyz");
  pw = pairWorld({}, (url, opts) => {
    if (url.includes(":8765/")) {
      if (url.endsWith("/api/filler/identity")) {
        return {status: 404, json: async () => ({}), text: async () => "no"};
      }
      if (url.endsWith("/")) {
        return {status: 200, text: async () => "<title>Router admin</title>"};
      }
      return {status: 200, json: async () => ({ok: true}),
              text: async () => "{}"};  // trap: must never be hit
    }
    return visaly8770(url, opts);
  });
  paired = (await pw.message(
    {op: "pair", code: "secret-code-xyz", port: 8765})).reply;
  check("pair_foreign_skipped_spare_port_discovered",
        paired.ok === true && paired.state === "saved" &&
        paired.port === 8770 && pw.shared.local.port === 8770 &&
        pw.fetchCalls.filter((c) => c.url.includes(":8765/"))
          .every((c) => !("X-Visaly" in c.headers) &&
                 !JSON.stringify(c).includes("secret-code-xyz")) &&
        pw.fetchCalls.filter((c) => c.url.includes("/api/filler/hello"))
          .every((c) => c.url.includes(":8770/")), paired);

  check("pair_not_found_wording",
        /not answering/i.test(core.pairingResult("not-found").title) &&
        /visaly\.app in applications/i.test(
          core.pairingResult("not-found").next) &&
        core.olderSide("bit48-1", "bit67-1") === "app" &&
        core.olderSide("bit99-1", "bit67-1") === "extension");

  // server error: identity ok, hello 500 twice (one retry), taxonomy +
  // status + diagnostic, saved code untouched
  let helloHits = 0;
  pw = pairWorld({port: 8765, token: "old-good-code"}, (url) => {
    if (!url.includes(":8765/")) return new Error("connection refused");
    if (url.endsWith("/api/filler/identity")) {
      return {status: 200, json: async () => identity(),
              text: async () => "{}"};
    }
    helloHits += 1;
    return {status: 500, text: async () => "boom"};
  });
  let pending = pw.messageAsync({op: "pair", code: "fresh-code", port: 8765});
  await flush(); await pw.fireTimers(1000);  // the one retry's pause
  paired = (await pending).reply;
  check("pair_server_error_taxonomy", paired.state === "server-error" &&
        paired.status === 500 && helloHits === 2 &&
        pw.shared.local.token === "old-good-code" &&
        paired.diagnostic === "VIS-PAIR-HELLO-500-P8765-Ebit67-1-Abit67-1" &&
        !paired.diagnostic.includes("fresh-code"), paired);

  // timeout: identity ok, hello never answers (fetch rejects), retried
  helloHits = 0;
  pw = pairWorld({}, (url) => {
    if (!url.includes(":8765/")) return new Error("connection refused");
    if (url.endsWith("/api/filler/identity")) {
      return {status: 200, json: async () => identity(),
              text: async () => "{}"};
    }
    helloHits += 1;
    return new Error("aborted");
  });
  pending = pw.messageAsync({op: "pair", code: "fresh-code", port: 8765});
  await flush(); await pw.fireTimers(1000);
  paired = (await pending).reply;
  check("pair_timeout_taxonomy", paired.state === "timeout" &&
        helloHits === 2 && /too long/i.test(paired.title), paired);

  // saved-unverified: hello 200 saves, confirmation hello then fails —
  // truthful success, not the old generic error
  let hellos = 0;
  pw = pairWorld({}, (url, opts) => {
    if (url.endsWith("/api/filler/identity")) {
      return {status: 200, json: async () => identity(),
              text: async () => "{}"};
    }
    hellos += 1;
    return hellos === 1
      ? {status: 200, text: async () => '{"ok":true}'}
      : new Error("aborted");
  });
  paired = (await pw.message(
    {op: "pair", code: "fresh-code", port: 8765})).reply;
  check("pair_saved_unverified_truthful", paired.ok === true &&
        paired.state === "saved-unverified" &&
        pw.shared.local.token === "fresh-code", paired);

  // the pairing log records outcomes, never the code
  const pairLog = (await pw.message({op: "error-log"})).reply;
  check("pair_log_has_no_code",
        !JSON.stringify(pairLog.entries).includes("fresh-code") &&
        pairLog.entries.some((e) => e.kind === "pairing-saved-unverified"),
        pairLog.entries);

  // --- Bit 49: hanging Chrome APIs cannot strand Checking ---
  // Reproduces the live screenshot: permissions.contains never answers.
  let hang = makeWorld({local: {port: 8765, token: "code"}, session: {}}).load();
  hang.chrome.permissions.contains = () => new Promise(() => {});
  let hangPending = hang.messageAsync({op: "status"});
  await flush(); await hang.fireTimers(3000); await flush();
  status = (await hangPending).reply;
  check("status_permission_hang_times_out_unknown",
        status.permission.state === "unknown" &&
        status.permission.diagnostic ===
          "VIS-CHECK-PERMISSION-TIMEOUT-Ebit67-1" &&
        hang.core.permissionUx(status.permission,
          {paired: true, reachable: true}).continue.enabled,
        status.permission);

  // Storage never answers either: pairing/permission fall back, status replies.
  hang = makeWorld({local: {}, session: {}}).load();
  hang.chrome.storage.local.get = () => new Promise(() => {});
  hang.chrome.storage.session.get = () => new Promise(() => {});
  hangPending = hang.messageAsync({op: "status"});
  await flush(); await hang.fireTimers(3000); await flush();
  status = (await hangPending).reply;
  check("status_storage_hang_still_replies", Boolean(status) &&
        status.permission.state === "not-asked", status);

  // Callback-only contains (no promise returned) is honoured.
  hang = makeWorld({local: {port: 8765, token: "code"}, session: {}}).load();
  hang.chrome.permissions.contains = (want, callback) => {
    callback(true);
    return undefined;
  };
  status = (await hang.message({op: "status"})).reply;
  check("status_callback_only_permissions_granted",
        status.permission.state === "granted", status.permission);


  // --- Round-2 slice B ---
  // Pairing accepted but storage refuses: never reported saved.
  pw = pairWorld({port: 8765, token: "old-good-code"},
                 visalyAt([8765], "fresh-code"));
  const realSet = pw.chrome.storage.local.set;
  pw.chrome.storage.local.set = async (patch) => {
    if (patch.token) throw new Error("storage refused");
    return realSet(patch);
  };
  paired = (await pw.message(
    {op: "pair", code: "fresh-code", port: 8765})).reply;
  check("pair_storage_failure_not_saved", paired.ok === false &&
        paired.state === "error" && paired.stage === "storage" &&
        pw.shared.local.token === "old-good-code", paired);

  // Concurrent tab claims: neither is lost.
  let claimWorld = makeWorld(
    {local: {port: 8765, token: "code"}, session: {}}).load();
  const slowGet = claimWorld.chrome.storage.session.get;
  claimWorld.chrome.storage.session.get = async (keys) => {
    await new Promise((resolve) => setImmediate(resolve));
    return slowGet(keys);
  };
  const claimA = claimWorld.messageAsync(
    {op: "claim", app: "APP-aaaaaa"}, {id: "ext-id", tab: {id: 1}});
  const claimB = claimWorld.messageAsync(
    {op: "claim", app: "APP-bbbbbb"}, {id: "ext-id", tab: {id: 2}});
  await flush();
  check("concurrent_tab_claims_kept",
        claimWorld.shared.session.claims[1] === "APP-aaaaaa" &&
        claimWorld.shared.session.claims[2] === "APP-bbbbbb",
        claimWorld.shared.session.claims);
  await Promise.all([claimA, claimB]);

  // Stalled response body: the pairing bound covers the body.
  pw = pairWorld({}, (url, opts) => {
    if (!url.includes(":8765/")) return new Error("connection refused");
    return {status: 200,
            text: () => new Promise((_resolve, reject) => {
              opts.signal.addEventListener("abort",
                () => reject(new Error("aborted")));
            }),
            json: async () => ({})};
  });
  pending = pw.messageAsync({op: "pair", code: "fresh-code", port: 8765});
  await flush(); await pw.fireTimers(2500); await flush();
  paired = (await pending).reply;
  check("pair_stalled_body_times_out", paired.state === "not-found", paired);

  // Permission revocation says hello at once (setup proof refreshes).
  let revokeWorld = makeWorld(
    {local: {port: 8765, token: "code", permAsked: true,
             permEverGranted: true}, session: {}}).load();
  revokeWorld.permissions = {https: false, tabs: false};
  revokeWorld.fetchCalls.length = 0;
  await revokeWorld.listeners.permRemoved(
    {origins: [revokeWorld.core.HTTPS], permissions: []});
  await flush();
  check("permission_revoked_hello",
        revokeWorld.fetchCalls.some((c) =>
          c.url.includes("/api/filler/hello") &&
          JSON.parse(c.body).permission.state === "revoked"),
        revokeWorld.fetchCalls);

  // --- round-2 slice C: form-safety invariants in agent.js / fill.js ---
  const agentSrc = fs.readFileSync(path.join(EXT, "agent.js"), "utf8");
  const fillSrc = fs.readFileSync(path.join(EXT, "fill.js"), "utf8");
  check("c1_public_suffix_site",
        agentSrc.includes("github.io") && agentSrc.includes("co.uk") &&
        agentSrc.includes("SUFFIXES"));
  check("c1_no_fragment_job_id",
        agentSrc.includes("location.pathname + location.search") &&
        !agentSrc.includes("location.href.indexOf(id)"));
  check("c1_no_single_later_claim", !agentSrc.includes("here.length === 1"));
  check("c1_claim_url_sent", agentSrc.includes("'?url='"));
  check("c1_no_followed_bypass",
        fillSrc.includes("allowed_hosts") && fillSrc.includes("ATS_HOST"));
  check("c2_isolated_left_registry",
        agentSrc.includes("__visalyLeftInfo") &&
        !agentSrc.includes("querySelectorAll('[data-visaly-left]')") &&
        fillSrc.includes("registerLeft"));
  check("c2_trusted_only", agentSrc.includes("event.isTrusted"));
  check("c3_declaration_tick_refused",
        fillSrc.includes("kind === 'declaration'") &&
        fillSrc.includes("visalyTicked"));
  check("c4_opener_final_page",
        fillSrc.includes("finalPage") && fillSrc.includes("pressedLabels"));
  check("c5_cookie_strong_banner",
        fillSrc.includes("strongBanner") && fillSrc.includes("BANNER_VETO"));
  check("c6_never_touch_variants",
        fillSrc.includes("passphrase") && fillSrc.includes("mot de passe") &&
        fillSrc.includes("recovery code"));
  check("c7_recipe_press_never",
        fillSrc.includes("next|review|continue") &&
        fillSrc.includes("OP_PRESS_NEVER"));
  check("c9_trace_no_answer_values",
        !fillSrc.includes("String(reply.answers[l])"));
  check("c14_told_after_200",
        agentSrc.includes("reply.status === 200") &&
        agentSrc.includes("toldLabels"));
  check("c15_agent_perf",
        agentSrc.includes("visibilityState === 'hidden'") &&
        agentSrc.includes("noteSoon") && agentSrc.includes("60000"));

  console.log(JSON.stringify(results, null, 1));
  if (Object.values(results).some((v) => v !== "pass")) process.exit(1);
})().catch((error) => { console.error(error); process.exit(2); });
