const $ = (id) => document.getElementById(id);
const ask = (message) => new Promise((resolve) => {
  chrome.runtime.sendMessage(message, (reply) =>
    resolve(chrome.runtime.lastError ? null : reply));
});
(async () => {
  const status = await ask({op: "status"});
  $("build").textContent = status ? status.build : "";
  $("status").textContent = !status || !status.paired
    ? "Not paired yet. Open pairing and paste the code from Visaly on this computer."
    : status.reachable
      ? "Paired. Visaly is answering on this computer (port " + status.port + ")."
      : "Paired, but Visaly is not answering. Is the Visaly app running?";
  $("fill").disabled = !(status && status.paired && status.reachable);
})();
$("fill").addEventListener("click", async () => {
  const [tab] = await chrome.tabs.query({active: true, currentWindow: true});
  if (!tab) return;
  $("fill").disabled = true;
  const reply = await ask({op: "fill-tab", tabId: tab.id, url: tab.url});
  $("status").textContent = reply && reply.ok
    ? "Visaly is looking at this page. If it is a form Visaly opened, it fills here."
    : "Visaly could not run on this page. Browser pages and the Web Store are off limits.";
  $("fill").disabled = false;
});
$("panel").addEventListener("click", async () => {
  const win = await chrome.windows.getCurrent();
  await chrome.sidePanel.open({windowId: win.id}).catch(() => {});
  window.close();
});
$("options").addEventListener("click", () => chrome.runtime.openOptionsPage());
