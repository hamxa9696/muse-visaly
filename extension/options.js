// Options / first-run onboarding (Bit 30). Pairing, the recommended
// employer-site grant (Chrome requires the candidate to grant it — this
// page can only ask), partial/declined/revoked states said plainly, and
// the local-only log. State wording comes from core.js so popup, options
// and the service worker never disagree.
const $ = (id) => document.getElementById(id);
const ask = (message) => new Promise((resolve) => {
  chrome.runtime.sendMessage(message, (reply) =>
    resolve(chrome.runtime.lastError ? null : reply));
});
const showPermission = (permission) => {
  if (!permission) return;
  $("perm-state").textContent = permission.label + " — " + permission.detail;
  $("grant-recommended").disabled = permission.state === "granted";
  $("grant-all").disabled = permission.https;
  $("grant-tabs").disabled = permission.tabs;
};
const refresh = async () => {
  const status = await ask({op: "status"});
  if (!status) {
    $("server-state").textContent =
      "The extension's background worker did not answer. Reload the " +
      "extension at chrome://extensions, then reopen this page.";
    return;
  }
  showPermission(status.permission);
  $("server-state").textContent = status.serverLabel +
    (status.paired ? " (port " + status.port + ")" : "");
  if (status.lastInjectFailure) {
    $("server-state").textContent += " Last page problem: " +
      status.lastInjectFailure.plain;
  }
};
(async () => {
  const kept = await chrome.storage.local.get(["port", "token"]);
  if (kept.port) $("port").value = kept.port;
  if (kept.token) $("token").placeholder = "Paired — paste a new code to re-pair / rotate";
  await refresh();
})();
$("save").addEventListener("click", async () => {
  const port = Number($("port").value);
  const token = $("token").value.trim();
  if (!Number.isInteger(port) || port < 1024 || port > 65535) {
    $("result").textContent = "Port must be a whole number from 1024 to 65535.";
    return;
  }
  const kept = await chrome.storage.local.get(["token"]);
  await chrome.storage.local.set({port: port, token: token || kept.token || ""});
  $("token").value = "";
  await refresh();
  const status = await ask({op: "status"});
  $("result").textContent = status ? status.serverLabel
    : "Saved, but the background worker did not answer. Reload the extension.";
});
const request = async (want, grantedWords, declinedWords) => {
  // chrome.permissions.request must come from this click; Chrome shows its
  // own confirmation. Visaly cannot grant this silently and does not try.
  const granted = await chrome.permissions.request(want).catch(() => false);
  await ask({op: "permission-asked", declined: !granted});
  $("grant-result").textContent = granted ? grantedWords : declinedWords;
  await refresh();
};
$("grant-recommended").addEventListener("click", () => request(
  {origins: ["https://*/*"], permissions: ["tabs"]},
  "Granted. Employer forms now fill as they load in this browser, " +
  "including forms already open. Revoke any time in Chrome's extension settings.",
  "Not granted. “Fill this tab” still works, one click at a time. " +
  "You can grant access here whenever you like."));
$("grant-all").addEventListener("click", () => request(
  {origins: ["https://*/*"]},
  "Site access granted. Employer forms now fill as they load in this browser.",
  "Not granted. “Fill this tab” still works, one click at a time."));
$("grant-tabs").addEventListener("click", () => request(
  {permissions: ["tabs"]},
  "The panel can now see which tab holds which form. Employer-site " +
  "access is still off, so filling is “Fill this tab” per form — " +
  "granting employer sites too is recommended.",
  "Not granted. The panel still works for the tab in front."));
$("decline").addEventListener("click", async () => {
  await ask({op: "permission-asked", declined: true});
  $("grant-result").textContent =
    "Understood. Visaly fills only the tab you click “Fill this tab” " +
    "on. Grant employer-site access here any time (recommended) so " +
    "forms fill as they load.";
  await refresh();
});
$("show-log").addEventListener("click", async () => {
  const reply = await ask({op: "error-log"});
  const entries = (reply && reply.entries) || [];
  $("log").hidden = false;
  $("log").textContent = entries.length
    ? entries.map((e) => new Date(e.at).toLocaleString() + "  " +
        e.kind + "  " + e.detail).join("\n")
    : "Nothing logged yet.";
});
// Granted/revoked in Chrome's own settings while this page is open:
// reflect it at once instead of showing a stale state.
chrome.permissions.onAdded.addListener(refresh);
chrome.permissions.onRemoved.addListener(refresh);

document.getElementById("copy-help")?.addEventListener("click", async () => {
  const words = "Set up the Visaly Chrome extension for me. Read AGENTS.md and docs/SETUP-FOR-AGENTS.md in the Visaly project and follow them. Pair the extension with Visaly on this computer yourself, open my own Chrome profile (never a test browser or Chrome's profile picker), and show me each click only I can make — Developer mode, Load unpacked, choose the folder, Allow — one at a time in plain words, with where it is on screen. Never ask me for a password, code or technical detail.";
  const out = document.getElementById("copy-result");
  try { await navigator.clipboard.writeText(words); out.textContent = "Copied — paste it to Claude Code or Codex."; }
  catch { out.textContent = words; }
});
