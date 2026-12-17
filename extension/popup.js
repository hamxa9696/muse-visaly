// Popup (Bits 29-30, pairing/brand Bit 35): truthful pairing/server state
// as a prominent banner with the next click, employer-site permission
// state, one-click recommended grant (Chrome asks the candidate to
// confirm — it cannot be granted silently), and the activeTab “Fill this
// tab” fallback that always works without a grant.
const $ = (id) => document.getElementById(id);
const core = globalThis.VisalyExtCore;
const BUILD = "bit51-1";
$("build").textContent = "Build " + BUILD + " · buttons ready ✓";
const ask = (message, timeoutMs) => new Promise((resolve) => {
  let done = false;
  const finish = (value) => {
    if (done) return;
    done = true;
    clearTimeout(timer);
    resolve(value);
  };
  const timer = setTimeout(() => finish(null),
                           timeoutMs || core.CHECK_TIMEOUT_MS + 500);
  try {
    chrome.runtime.sendMessage(message, (reply) =>
      finish(chrome.runtime.lastError ? null : reply));
  } catch (error) { finish(null); }
});
const showBanner = (tone, title, next) => {
  const banner = $("status");
  banner.className = "banner " + (tone || "info");
  banner.textContent = "";
  const head = document.createElement("p");
  head.className = "banner-title";
  head.textContent = title;
  banner.appendChild(head);
  if (next) {
    const step = document.createElement("p");
    step.className = "banner-next";
    step.textContent = next;
    banner.appendChild(step);
  }
};
let lastStatus = null;
const show = (status) => {
  lastStatus = status;
  $("build").textContent = "Build " +
    (status && status.build ? status.build : BUILD) + " · buttons ready ✓";
  if (!status) {
    showBanner("failure",
      "Visaly in Chrome did not answer the check in time.",
      "Next click: “Code and Allow…” below. Diagnostic code " +
      "(safe to send to support): " +
      core.checkDiagnostic("status", {build: BUILD}));
  } else if (status.reachable && status.permission &&
             status.permission.state !== "granted") {
    showBanner("success", status.serverLabel,
      "Next click: “Allow Visaly on employer sites” below, then " +
      "click Allow. Forms then fill as they open.");
  } else {
    showBanner(status.serverTone, status.serverLabel, status.serverNext);
  }
  const permission = status && status.permission;
  const ux = permission ? core.permissionUx(permission,
    {paired: status.paired, reachable: status.reachable}) : null;
  $("perm").textContent = ux ? ux.title + " " +
    (permission.canAutoFill
      ? "Forms fill as they open."
      : "“Fill this tab” fills one form at a time.") : "";
  // Offer only the grant that is still missing, named for what it does:
  // granted hides it entirely (no grey dead end), partial-https asks for
  // tab names only, partial-tabs for employer sites only.
  $("grant").hidden = !permission || permission.state === "granted";
  if (permission && permission.state === "partial-https") {
    $("grant").textContent = "Allow tab names only";
    $("grant").title = ux.choices.tabs.why;
  } else if (permission && permission.state === "partial-tabs") {
    $("grant").textContent = "Allow Visaly on employer sites";
    $("grant").title = ux.choices.recommended.why;
  } else {
    $("grant").textContent = "Allow Visaly on employer sites";
    $("grant").title = ux ? ux.choices.recommended.why : "";
  }
  $("fill").disabled = !(status && status.paired && status.reachable);
  $("fill").title = $("fill").disabled
    ? "Off until your code is saved and Visaly is answering — " +
      "click “Code and Allow…” below."
    : "Fill the form in this tab. Visaly never presses Submit.";
  // When pairing is the problem, the way to fix it is the loud button.
  const pairingBroken = !(status && status.paired && status.reachable);
  $("options").classList.toggle("quiet", !pairingBroken);
  $("fill").classList.toggle("quiet", pairingBroken);
};
(async () => { show(await ask({op: "status"})); })();
$("fill").addEventListener("click", async () => {
  const [tab] = await core.bounded(
    () => chrome.tabs.query({active: true, currentWindow: true}).catch(() => []),
    core.CHECK_TIMEOUT_MS, []);
  if (!tab) return;
  $("fill").disabled = true;
  const reply = await ask({op: "fill-tab", tabId: tab.id, url: tab.url}, 15000);
  if (reply && reply.ok) {
    showBanner("success",
      "Visaly is looking at this page. If Visaly opened this form, " +
      "it fills here.", "");
  } else {
    showBanner("failure",
      (reply && reply.plain) || "Visaly cannot work on this page.", "");
  }
  $("fill").disabled = !(lastStatus && lastStatus.paired && lastStatus.reachable);
});
$("grant").addEventListener("click", async () => {
  const permission = lastStatus && lastStatus.permission;
  const want = permission && permission.state === "partial-https"
    ? {permissions: ["tabs"]}
    : permission && permission.state === "partial-tabs"
      ? {origins: ["https://*/*"]}
      : {origins: ["https://*/*"], permissions: ["tabs"]};
  const granted = await chrome.permissions.request(want).catch(() => false);
  await ask({op: "permission-asked", declined: !granted});
  show(await ask({op: "status"}));
  if (!granted) {
    $("perm").textContent += " Allow is off. “Fill this tab” still works.";
  }
});
$("panel").addEventListener("click", async () => {
  const win = await core.bounded(() => chrome.windows.getCurrent().catch(() => null),
                                 core.CHECK_TIMEOUT_MS, null);
  if (win) await core.bounded(
    () => chrome.sidePanel.open({windowId: win.id}).catch(() => null),
    core.CHECK_TIMEOUT_MS, null);
  window.close();
});
$("options").addEventListener("click", () => chrome.runtime.openOptionsPage());
