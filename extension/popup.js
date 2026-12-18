// Popup (Bits 29-30, pairing/brand Bit 35): truthful pairing/server state
// as a prominent banner with the next click, employer-site permission
// state, one-click recommended grant (Chrome asks the candidate to
// confirm — it cannot be granted silently), and the activeTab “Fill this
// tab” fallback that always works without a grant.
const $ = (id) => document.getElementById(id);
const core = globalThis.VisalyExtCore;
const BUILD = "bit57-1";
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
  banner.setAttribute("role", tone === "failure" ? "alert" : "status");
  banner.setAttribute("aria-live", tone === "failure" ? "assertive" : "polite");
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
    const state = status.permission.state;
    showBanner("success", status.serverLabel,
      state === "partial-https"
        ? "Forms fill as they open on secure employer sites. Only " +
          "tab names are off — that is optional."
        : state === "declined" || state === "revoked"
        ? "You chose “Fill this tab” instead of Allow. That works, " +
          "one form at a time. Allow stays in “Code and Allow…”."
        : state === "unknown"
        ? "Visaly could not check Allow. “Fill this tab” still works."
        : "Next click: “Allow Visaly on employer sites” below, then " +
          "click Allow. Forms then fill as they open on secure sites.");
  } else {
    showBanner(status.serverTone, status.serverLabel, status.serverNext);
  }
  const permission = status && status.permission;
  const ux = permission ? core.permissionUx(permission,
    {paired: status.paired, reachable: status.reachable}) : null;
  $("perm").textContent = ux ? ux.title + " " +
    (permission.canAutoFill
      ? "Forms fill as they open on secure employer sites. On a " +
        "site that is not secure, click “Fill this tab”."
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
  $("fill-why").textContent = $("fill").disabled
    ? "“Fill this tab” is off until your code is saved and Visaly " +
      "is answering — click “Code and Allow…” below."
    : "";
  // Exactly one loud (primary) button at a time: the next click.
  // Pairing broken -> "Code and Allow…"; Allow missing -> the grant;
  // otherwise "Fill this tab".
  const pairingBroken = !(status && status.paired && status.reachable);
  const grantShown = !$("grant").hidden;
  $("options").classList.toggle("quiet", !pairingBroken);
  $("grant").classList.toggle("quiet", pairingBroken);
  $("fill").classList.toggle("quiet", pairingBroken || grantShown);
};
(async () => { show(await ask({op: "status"})); })();
let busy = "";
$("fill").addEventListener("click", async () => {
  if (busy || $("fill").disabled) return;
  busy = "fill";
  $("fill").setAttribute("aria-busy", "true");
  const [tab] = await core.bounded(
    () => chrome.tabs.query({active: true, currentWindow: true}).catch(() => []),
    core.CHECK_TIMEOUT_MS, []);
  if (!tab) {
    busy = "";
    $("fill").removeAttribute("aria-busy");
    showBanner("failure", "Visaly could not see this tab.",
      "Open the employer's form, then click “Fill this tab” again.");
    return;
  }
  $("fill").disabled = true;
  const reply = await ask({op: "fill-tab", tabId: tab.id, url: tab.url}, 15000);
  if (reply && reply.ok) {
    showBanner("success",
      "Visaly is looking at this page. If Visaly opened this form, " +
      "it fills here. Check every answer before you press Submit.", "");
  } else {
    showBanner("failure",
      (reply && reply.plain) || "Visaly cannot work on this page.", "");
  }
  $("fill").disabled = !(lastStatus && lastStatus.paired && lastStatus.reachable);
  $("fill").removeAttribute("aria-busy");
  busy = "";
});
$("grant").addEventListener("click", async () => {
  if (busy) return;
  busy = "grant";
  $("grant").disabled = true;
  $("grant").setAttribute("aria-busy", "true");
  const permission = lastStatus && lastStatus.permission;
  const want = permission && permission.state === "partial-https"
    ? {permissions: ["tabs"]}
    : permission && permission.state === "partial-tabs"
      ? {origins: ["https://*/*"]}
      : {origins: ["https://*/*"], permissions: ["tabs"]};
  const granted = await core.bounded(
    () => chrome.permissions.request(want).catch(() => false), 60000, null);
  $("grant").disabled = false;
  $("grant").removeAttribute("aria-busy");
  busy = "";
  if (granted === null) {
    showBanner("failure", "Chrome did not answer.",
      "Nothing was changed. Click Allow again, or use “Fill this tab”.");
    show(await ask({op: "status"}));
    return;
  }
  await ask({op: "permission-asked", declined: !granted});
  show(await ask({op: "status"}));
  if (!granted) {
    $("perm").textContent += " Allow is off. “Fill this tab” still works.";
  }
});
$("panel").addEventListener("click", async () => {
  if (busy) return;
  busy = "panel";
  $("panel").disabled = true;
  const win = await core.bounded(() => chrome.windows.getCurrent().catch(() => null),
                                 core.CHECK_TIMEOUT_MS, null);
  if (win) await core.bounded(
    () => chrome.sidePanel.open({windowId: win.id}).catch(() => null),
    core.CHECK_TIMEOUT_MS, null);
  window.close();
});
$("options").addEventListener("click", () => {
  if (busy) return;
  busy = "options";
  $("options").disabled = true;
  chrome.runtime.openOptionsPage();
});
