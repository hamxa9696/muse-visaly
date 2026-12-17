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
const flush = async () => { for (let i = 0; i < 30; i++) await new Promise(setImmediate); };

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
    world.fetchCalls.push({url, headers: (opts && opts.headers) || {}});
    const reply = world.fetchBehaviour(url, opts);
    if (reply instanceof Error) throw reply;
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
  check("server_states",
        core.serverState({paired: false}).state === "unpaired" &&
        core.serverState({paired: true, status: 200}).state === "ok" &&
        core.serverState({paired: true, status: 401}).state === "wrong-code" &&
        core.serverState({paired: true, status: null}).state === "down");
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
        status.permission.state === "not-asked" && status.build === "bit35-1",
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
        /copy the code on the visaly screen/i.test(status.serverLabel), status);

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

  console.log(JSON.stringify(results, null, 1));
  if (Object.values(results).some((v) => v !== "pass")) process.exit(1);
})().catch((error) => { console.error(error); process.exit(2); });
