const $ = (id) => document.getElementById(id);
(async () => {
  const kept = await chrome.storage.local.get(["port", "token"]);
  if (kept.port) $("port").value = kept.port;
  if (kept.token) $("token").placeholder = "Paired — paste a new code to replace it";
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
  const reply = await new Promise((resolve) => {
    chrome.runtime.sendMessage({op: "status"}, (r) =>
      resolve(chrome.runtime.lastError ? null : r));
  });
  $("result").textContent = reply && reply.reachable
    ? "Paired. Visaly answered on port " + port + "."
    : "Saved, but Visaly did not answer. Is the app running, and is the code right?";
});
$("grant-all").addEventListener("click", async () => {
  const granted = await chrome.permissions.request({origins: ["https://*/*"]})
    .catch(() => false);
  $("grant-result").textContent = granted
    ? "Site access granted. Employer forms now fill as they load in this browser."
    : "Not granted. “Fill this tab” still works, one click at a time.";
});
$("grant-tabs").addEventListener("click", async () => {
  const granted = await chrome.permissions.request({permissions: ["tabs"]})
    .catch(() => false);
  $("grant-result").textContent = granted
    ? "The panel can now see which tab holds which form."
    : "Not granted. The panel still works for the tab in front.";
});
