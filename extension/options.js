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
      "Visaly in Chrome did not answer. Close this page and open " +
      "it again.";
    return;
  }
  showPermission(status.permission);
  $("server-state").textContent = status.serverLabel;
  if (status.lastInjectFailure) {
    $("server-state").textContent += " Last problem: " +
      status.lastInjectFailure.plain;
  }
};
(async () => {
  const kept = await chrome.storage.local.get(["port", "token"]);
  if (kept.port) $("port").value = kept.port;
  if (kept.token) $("token").placeholder =
    "Your code is saved. Paste a new code only if the Visaly app shows you a new code.";
  await refresh();
})();
$("save").addEventListener("click", async () => {
  const port = Number($("port").value);
  const token = $("token").value.trim();
  if (!Number.isInteger(port) || port < 1024 || port > 65535) {
    $("result").textContent = "That number is wrong. Put it back to 8765.";
    return;
  }
  const kept = await chrome.storage.local.get(["token"]);
  await chrome.storage.local.set({port: port, token: token || kept.token || ""});
  $("token").value = "";
  await refresh();
  const status = await ask({op: "status"});
  $("result").textContent = status ? status.serverLabel
    : "Saved. Close this page and open it again.";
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
  "✓ Done. Visaly can work on employer sites. Forms fill as " +
  "they open. You can turn Allow off any time.",
  "Not done. “Fill this tab” still works. You can click Allow " +
  "here any time."));
$("grant-all").addEventListener("click", () => request(
  {origins: ["https://*/*"]},
  "✓ Done. Visaly can work on employer sites.",
  "Not done. “Fill this tab” still works."));
$("grant-tabs").addEventListener("click", () => request(
  {permissions: ["tabs"]},
  "✓ Done. Visaly can see tab names. Allow is still off, so " +
  "use “Fill this tab” for each form.",
  "Not done. Visaly still works on the tab in front."));
$("decline").addEventListener("click", async () => {
  await ask({op: "permission-asked", declined: true});
  $("grant-result").textContent =
    "OK. Visaly fills only when you click “Fill this tab”. " +
    "You can click Allow here any time.";
  await refresh();
});
$("show-log").addEventListener("click", async () => {
  const reply = await ask({op: "error-log"});
  const entries = (reply && reply.entries) || [];
  $("log").hidden = false;
  $("log").textContent = entries.length
    ? entries.map((e) => new Date(e.at).toLocaleString() + "  " +
        e.kind + "  " + e.detail).join("\n")
    : "Nothing here yet.";
});
// Granted/revoked in Chrome's own settings while this page is open:
// reflect it at once instead of showing a stale state.
chrome.permissions.onAdded.addListener(refresh);
chrome.permissions.onRemoved.addListener(refresh);

document.getElementById("copy-help")?.addEventListener("click", async () => {
  const words = "Set up Visaly in my Chrome for me. Read AGENTS.md and docs/SETUP-FOR-AGENTS.md in the Visaly project and follow them. Do every technical step yourself. Show me each click only I can make, one at a time, in super simple words: click “Get the folder ready” (Visaly makes a folder on my computer; it is named Visaly-extension), pick my Chrome profile if Visaly asks, click “Open Manage extensions in my Chrome”, turn ON “Developer mode” (top right corner), click “Load unpacked” (top left; a window opens), pick the folder named Visaly-extension and click “Select Folder” one time, the Visaly app shows me a code here on its screen, in the highlighted box, so I can click “Copy the code”, then go to the extension page Chrome opened for me, paste the code in the box there and click Save, then click “Allow Visaly on employer sites” and Allow. Never ask me for a password, code or technical detail.";
  const out = document.getElementById("copy-result");
  try { await navigator.clipboard.writeText(words); out.textContent = "Copied — paste it to Claude Code or Codex."; }
  catch { out.textContent = words; }
});
