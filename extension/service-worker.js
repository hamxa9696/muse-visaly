// Visaly extension service worker (Bit 29). A relay and injector only:
// it talks to Visaly on this computer (127.0.0.1, paired port + token) and
// puts the bundled fill.js/agent.js into a tab the candidate invoked it on,
// or into employer pages whose site access the candidate granted. It never
// presses Submit, loads no remote code, and relays only allowlisted filler
// paths, so it cannot be used as a general bridge to Visaly's API.
const BUILD = "bit29-1";
const ALLOWED = /^[/](pending|panel|done|hello|sent|typed|seen|trace)([/?]|$)/
const ALLOWED_APP = /^[/](pending|session|answer|guide|choose|operate|operated|open|decline)[/]APP-[0-9a-f]{6,40}([/?]|$)/;

const pairing = async () => {
  const kept = await chrome.storage.local.get(["port", "token"]);
  const port = Number(kept.port || 8765);
  return {port: Number.isInteger(port) && port >= 1024 && port <= 65535 ? port : 8765,
          token: String(kept.token || "")};
};
const call = async (path, body) => {
  if (!ALLOWED.test(path || "") && !ALLOWED_APP.test(path || "")) return null;
  const {port, token} = await pairing();
  if (!token) return null;
  const mark = path + (path.includes("?") ? "&" : "?") + "home=extension&build=" + BUILD;
  try {
    const reply = await fetch("http://127.0.0.1:" + port + "/api/filler" + mark, {
      method: body === undefined ? "GET" : "POST",
      headers: Object.assign({"X-Visaly": token},
        body === undefined ? {} : {"Content-Type": "application/json"}),
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    return {status: reply.status, json: await reply.json().catch(() => null)};
  } catch (error) { return null; }  // Visaly is not running, or not paired
};
const claims = async (change) => {
  const kept = (await chrome.storage.session.get("claims")).claims || {};
  if (change) { change(kept); await chrome.storage.session.set({claims: kept}); }
  return kept;
};
const place = (tabId, url) => {
  if (!/^https?:/.test(url || "")) return Promise.resolve(false);
  return chrome.scripting.executeScript({target: {tabId}, files: ["fill.js", "agent.js"]})
    .then(() => true).catch(() => false);
};
// Auto-fill only where the candidate granted site access: without a grant
// the tab URL is withheld and injection is refused, so nothing happens on
// pages the candidate did not choose. The popup's "Fill this tab" works
// anywhere through activeTab, one explicit click at a time.
chrome.tabs.onUpdated.addListener((tabId, change, tab) => {
  if (change.status === "complete" || change.url) place(tabId, change.url || tab.url);
});
chrome.tabs.onCreated.addListener(async (tab) => {
  const from = tab.openerTabId !== undefined && (await claims())[tab.openerTabId];
  if (from) await claims((kept) => { kept[tab.id] = from; });
});
chrome.tabs.onRemoved.addListener(async (tabId) => {
  if ((await claims())[tabId]) await claims((kept) => { delete kept[tabId]; });
});
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  const fromExtension = sender.id === chrome.runtime.id;
  if (!fromExtension) return false;
  if (message.op === "call") {
    call(message.path, message.body).then(respond);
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
  if (message.op === "status") {  // popup: paired? Visaly answering?
    (async () => {
      const {port, token} = await pairing();
      const reply = token ? await call("/hello", {}) : null;
      respond({paired: Boolean(token), port: port,
               reachable: Boolean(reply && reply.status === 200), build: BUILD});
    })();
    return true;
  }
  if (message.op === "fill-tab" && Number.isInteger(message.tabId)) {
    place(message.tabId, message.url).then((ok) => respond({ok: ok}));
    return true;
  }
  return false;
});
chrome.runtime.onInstalled.addListener(() => { call("/hello", {}); });
chrome.runtime.onStartup.addListener(() => { call("/hello", {}); });
