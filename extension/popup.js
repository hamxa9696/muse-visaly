// Popup (Bits 29-30): truthful pairing/server state, employer-site
// permission state, one-click recommended grant (Chrome asks the
// candidate to confirm — it cannot be granted silently), and the
// activeTab “Fill this tab” fallback that always works without a grant.
const $ = (id) => document.getElementById(id);
const ask = (message) => new Promise((resolve) => {
  chrome.runtime.sendMessage(message, (reply) =>
    resolve(chrome.runtime.lastError ? null : reply));
});
let lastStatus = null;
const show = (status) => {
  lastStatus = status;
  $("build").textContent = status ? status.build : "";
  $("status").textContent = status ? status.serverLabel
    : "Visaly in Chrome did not answer. Close this and try again.";
  const permission = status && status.permission;
  $("perm").textContent = permission ? permission.label + ". " +
    (permission.canAutoFill
      ? "Forms fill as they open."
      : "Click “Fill this tab” for one form.") : "";
  // Offer the recommended grant whenever it is not fully in place.
  $("grant").hidden = !permission || permission.state === "granted";
  $("fill").disabled = !(status && status.paired && status.reachable);
};
(async () => { show(await ask({op: "status"})); })();
$("fill").addEventListener("click", async () => {
  const [tab] = await chrome.tabs.query({active: true, currentWindow: true});
  if (!tab) return;
  $("fill").disabled = true;
  const reply = await ask({op: "fill-tab", tabId: tab.id, url: tab.url});
  $("status").textContent = reply && reply.ok
    ? "Visaly is looking at this page. If Visaly opened this form, it fills here."
    : (reply && reply.plain) ||
      "Visaly cannot work on this page.";
  $("fill").disabled = !(lastStatus && lastStatus.paired && lastStatus.reachable);
});
$("grant").addEventListener("click", async () => {
  const granted = await chrome.permissions.request(
    {origins: ["https://*/*"], permissions: ["tabs"]}).catch(() => false);
  await ask({op: "permission-asked", declined: !granted});
  show(await ask({op: "status"}));
  if (!granted) {
    $("perm").textContent += " Allow is off. “Fill this tab” still works.";
  }
});
$("panel").addEventListener("click", async () => {
  const win = await chrome.windows.getCurrent();
  await chrome.sidePanel.open({windowId: win.id}).catch(() => {});
  window.close();
});
$("options").addEventListener("click", () => chrome.runtime.openOptionsPage());
