// Options / first-run onboarding (Bit 30; pairing + Allow UX Bit 35).
// Pairing is check-first: this page sends the pasted code to the service
// worker, which probes for Visaly without the code, sends the code only
// to Visaly, and saves only after Visaly accepts it. The Allow step
// renders from core.permissionUx, so every permission state has one
// obvious next click: granted collapses the choices and offers Continue
// to a success summary with proof; a partial grant enables only the
// missing choice; declined/revoked keep "Fill this tab" plus Continue
// with Allow re-enabled. A disabled button always says why. Wording
// comes from core.js so popup, options and the worker never disagree.
const $ = (id) => document.getElementById(id);
const core = globalThis.VisalyExtCore;
const BUILD = "bit84-1";
// Script-alive proof, set before anything else can fail: if this line
// never replaces "starting…", Chrome is running an old/broken copy and
// the app's Repair button is the next click.
$("build").textContent = "Build " + BUILD + " · buttons ready ✓";
// The worker may be waking, wedged or gone: every message races a bound.
// A timeout resolves null and the page renders a truthful failure with a
// next click — it never waits on a spinner forever.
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
const containsPermission = (want) => new Promise((resolve) => {
  let done = false;
  const finish = (value) => {
    if (done) return;
    done = true;
    clearTimeout(timer);
    resolve(value);
  };
  const timer = setTimeout(() => finish(null), core.CHECK_TIMEOUT_MS);
  try {
    const maybePromise = chrome.permissions.contains(want, (granted) =>
      finish(chrome.runtime.lastError ? null : Boolean(granted)));
    if (maybePromise && typeof maybePromise.then === "function") {
      maybePromise.then((granted) => finish(Boolean(granted)),
                        () => finish(null));
    }
  } catch (error) { finish(null); }
});
// Allow is rendered from Chrome directly, in parallel with the worker's
// hello — a slow app or sleeping worker can no longer strand step 2.
const directPermission = async () => {
  const [https, tabs, kept] = await Promise.all([
    containsPermission({origins: [core.HTTPS]}),
    containsPermission({permissions: ["tabs"]}),
    core.bounded(() => chrome.storage.local.get(
      ["permAsked", "permDeclined", "permEverGranted"]).catch(() => ({})),
      core.CHECK_TIMEOUT_MS, {}),
  ]);
  const unknown = https === null || tabs === null;
  const permission = core.permissionState({
    https: Boolean(https), tabs: Boolean(tabs), unknown,
    checkFailed: unknown, asked: kept.permAsked,
    declined: kept.permDeclined, everGranted: kept.permEverGranted});
  if (unknown) {
    permission.diagnostic = core.checkDiagnostic("permission",
      {build: BUILD});
  }
  return permission;
};
// One banner shape everywhere: big title, plain reason, bold next click.
const fillBanner = (banner, tone, title, detail, next) => {
  banner.className = "banner " + (tone || "info");
  const failed = tone === "failure";
  banner.setAttribute("role", failed ? "alert" : "status");
  banner.setAttribute("aria-live", failed ? "assertive" : "polite");
  banner.hidden = false;
  banner.textContent = "";
  for (const [cls, text] of [["banner-title", title],
                             ["banner-detail", detail],
                             ["banner-next", next]]) {
    if (!text) continue;
    const line = document.createElement("p");
    line.className = cls;
    line.textContent = text;
    banner.appendChild(line);
  }
  return banner;
};
const showBanner = (id, tone, title, detail, next, focus) => {
  const banner = fillBanner($(id), tone, title, detail, next);
  if (focus) { banner.tabIndex = -1; banner.focus({preventScroll: true}); }
  return banner;
};

let lastStatus = null;
let lastUx = null;
const showPermission = (permission, status) => {
  if (!permission) return null;
  const ux = core.permissionUx(permission,
    {paired: status && status.paired, reachable: status && status.reachable});
  lastUx = ux;
  const banner = fillBanner($("perm-state"), ux.tone, ux.title,
                            ux.detail, ux.next);
  if (permission.diagnostic) {
    const line = document.createElement("p");
    line.className = "banner-detail";
    line.textContent = "Diagnostic code (safe to send to support): " +
                       permission.diagnostic;
    banner.appendChild(line);
  }
  $("perm-retry").hidden = permission.state !== "unknown";
  $("allow-choices").hidden = !ux.showChoices;
  const buttons = {"grant-recommended": ux.choices.recommended,
                   "grant-all": ux.choices.all,
                   "grant-tabs": ux.choices.tabs,
                   "decline": ux.choices.decline};
  const whys = [];
  for (const [id, choice] of Object.entries(buttons)) {
    $(id).disabled = !choice.enabled;
    $(id).title = choice.why || "";
    if (!choice.enabled && choice.why && ux.showChoices &&
        (id !== "decline" || ux.showDecline)) {
      whys.push($(id).textContent + ": " + choice.why);
    }
  }
  $("decline").hidden = !ux.showDecline;
  $("allow-why").textContent = whys.length
    ? "Why some buttons are off: " + whys.join(" ") : "";
  $("continue").hidden = !ux.continue.show;
  $("continue").disabled = !ux.continue.enabled;
  $("continue").textContent = ux.continue.label;
  $("continue").title = ux.continue.why || "";
  $("continue-why").textContent = ux.continue.show && ux.continue.enabled
    ? "" : ux.continue.why || "";
  return ux;
};
const showSummary = (status, scroll, fresh) => {
  if (!status || !lastUx) return;
  $("done-title").textContent = lastUx.summary.title.replace(/^✓ /, "");
  $("done-detail").textContent = lastUx.summary.detail;
  const proof = $("done-proof");
  proof.textContent = "";
  const lines = [
    status.paired && status.reachable
      ? "✓ Code saved — Visaly answered on number " + status.port +
        (fresh ? " just now." : " when last checked.")
      : "Code: not checked yet — step 1 above finishes that.",
    "Allow: " + (status.permission ? status.permission.label : "unknown"),
    "Visaly in Chrome build " + (status.build || "") + ".",
  ];
  for (const text of lines) {
    const item = document.createElement("li");
    item.textContent = text;
    proof.appendChild(item);
  }
  $("step-done").hidden = false;
  if (scroll) {
    $("step-done").scrollIntoView({block: "nearest"});
    $("done-close").focus({preventScroll: true});
  }
};
let refreshSeq = 0;
const refresh = async (autoAdvance) => {
  const seq = ++refreshSeq;
  const directPromise = directPermission();
  const statusPromise = ask({op: "status"});
  const direct = await directPromise;  // bounded: at most 3 seconds
  if (seq !== refreshSeq) return null;  // a newer refresh owns the page
  showPermission(direct, lastStatus);
  const status = await statusPromise;  // bounded: at most 3.5 seconds
  if (seq !== refreshSeq) return null;
  if (!status) {
    $("server-state").textContent =
      "Visaly in Chrome did not answer the check in time. " +
      "Diagnostic code (safe to send to support): " +
      core.checkDiagnostic("status", {build: BUILD}) +
      ". Next click: “Check Allow again” above, or close this " +
      "page and open it again. The Allow buttons still work.";
    return null;
  }
  if ((!status.permission || status.permission.state === "unknown") &&
      direct.state !== "unknown") {
    status.permission = direct;  // Chrome answered here; do not regress
  }
  lastStatus = status;
  $("build").textContent = "Build " + (status.build || BUILD) +
    " · buttons ready ✓";
  const ux = showPermission(status.permission, status);
  if (autoAdvance && ux && ux.autoAdvance) {
    // Allow just landed during the flow: move on by itself — to the
    // summary when the code is done, otherwise to the code step.
    if (status.paired && status.reachable) showSummary(status, true, true);
    else {
      $("step-code").scrollIntoView({block: "nearest"});
      $("token").focus({preventScroll: true});
    }
  }
  $("server-state").textContent = status.serverLabel;
  if (status.lastInjectFailure) {
    $("server-state").textContent += " Last problem: " +
      status.lastInjectFailure.plain;
  }
  return status;
};
(async () => {
  core.bounded(() => chrome.storage.local.get(["port", "token"]).catch(() => ({})),
               core.CHECK_TIMEOUT_MS, {}).then((kept) => {
    if (kept.port) $("port").value = kept.port;
    if (kept.token) $("saved-hint").hidden = false;
  });
  const status = await refresh(false);
  if (status && status.paired && status.reachable && lastUx &&
      (lastUx.autoAdvance || status.permission.state === "declined")) {
    showSummary(status, false, true);  // returning set-up: fresh check, no scroll yank
  }
  if (status && status.paired && status.reachable) {
    showBanner("result", "success",
      "✓ Code saved. Visaly is answering.",
      "Your saved code was checked with the Visaly app just now.",
      status.permission && status.permission.state === "granted"
        ? "You are done. Open an employer's form and Visaly fills " +
          "it as it opens."
        : "Next click: “Allow Visaly on employer sites” below, " +
          "then click Allow.");
  } else if (status && !status.paired) {
    showBanner("result", "info",
      "No code saved in this extension yet.",
      "This extension copy has an empty code box — for example after reinstalling it. That is normal; nothing is broken.",
      "Next click: in the Visaly app, on the ‘Add Visaly to Chrome’ screen, click “Copy the code” — the code is shown there even if that step says Done. Paste it above, then click “Check and save code”.");
  } else if (status && status.paired) {
    showBanner("result", "failure", status.serverLabel, "",
      "Next click: “Check and save code” — leave the box empty to " +
      "check your saved code again, or paste a fresh code first.");
  }
})();
$("show-code").addEventListener("click", () => {
  const token = $("token");
  const showing = token.type === "text";
  token.type = showing ? "password" : "text";
  $("show-code").textContent = showing
    ? "Show the code I pasted" : "Hide the code";
  $("show-code").setAttribute("aria-pressed", String(!showing));
  token.focus();
});
for (const id of ["token", "port"]) {
  $(id).addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !$("save").disabled) {
      event.preventDefault();
      $("save").click();
    }
  });
}
let watching = false;
const watchForApp = async () => {
  if (watching) return;
  watching = true;
  const until = Date.now() + 90000;
  showBanner("result", "checking", "Opening Visaly…",
    "If Chrome asks, click Open. This page checks every few " +
    "seconds and saves your code by itself as soon as Visaly " +
    "answers.",
    "Wait for the green “Code saved” message.");
  while (Date.now() < until) {
    await new Promise((resolve) => setTimeout(resolve, 3000));
    const reply = await ask(
      {op: "pair", code: $("token").value,
       port: Number($("port").value) || 8765}, 45000);
    if (reply && reply.ok) {
      watching = false;
      $("save").click();  // renders the green proof via the normal path
      return;
    }
    if (reply && reply.state && reply.state !== "not-found" &&
        reply.state !== "not-visaly") {
      watching = false;
      $("save").click();  // a different, named problem: show it plainly
      return;
    }
  }
  watching = false;
  showBanner("result", "failure", "Visaly still is not answering.",
    "Visaly did not start within a minute and a half, so your " +
    "code was not sent anywhere.",
    "Open Visaly.app in Applications on a Mac, or the Visaly " +
    "button on your desktop on Windows. If it opens but this " +
    "keeps happening, run the Visaly installer again, then " +
    "click “Check and save code”.");
};
$("save").addEventListener("click", async () => {
  if ($("save").disabled) return;
  const port = Number($("port").value);
  if (!Number.isInteger(port) || port < 1024 || port > 65535) {
    const bad = core.pairingResult("bad-port", {});
    showBanner("result", bad.tone, bad.title, bad.detail, bad.next, true);
    return;
  }
  const checking = core.pairingResult("checking", {});
  const banner = showBanner("result", checking.tone, checking.title,
                            checking.detail, checking.next);
  $("save").disabled = true;
  $("save").setAttribute("aria-busy", "true");
  $("token").disabled = true;
  $("port").disabled = true;
  banner.scrollIntoView({block: "nearest"});
  // The raw paste goes to the worker, which cleans it (spaces, line
  // breaks, quotes) before checking. Nothing is written to storage here.
  const reply = await ask({op: "pair", code: $("token").value, port: port}, 45000);
  $("save").disabled = false;
  $("save").removeAttribute("aria-busy");
  $("token").disabled = false;
  $("port").disabled = false;
  const result = reply && reply.title ? reply : core.pairingResult("error", {});
  const resultBanner = showBanner("result", result.tone, result.title,
                            result.detail, result.next, true);
  if (result.diagnostic) {
    // Safe to send to support: stage/status/number/builds, never the code.
    const line = document.createElement("p");
    line.className = "banner-detail";
    line.textContent = "Diagnostic code (safe to send to support): " +
                       result.diagnostic;
    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "secondary";
    copy.textContent = "Copy diagnostic code";
    copy.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(result.diagnostic);
        copy.textContent = "Copied — paste it to support.";
      } catch { copy.textContent = result.diagnostic; }
    });
    resultBanner.append(line, copy);
  }
  if (result.action === "open-app") {
    // Bit 80: one click wakes Visaly (Chrome asks first), then this
    // page keeps checking by itself — no second Check click needed.
    const wake = document.createElement("button");
    wake.type = "button";
    wake.className = "primary";
    wake.textContent = "Open Visaly for me";
    wake.addEventListener("click", () => {
      window.location.href = core.WAKE_URL;
      watchForApp();
    });
    resultBanner.appendChild(wake);
  }
  resultBanner.scrollIntoView({block: "nearest"});
  if (result.ok) {
    $("token").value = "";  // clear only on success; failure keeps the code
    if (result.port) $("port").value = result.port;
    $("saved-hint").hidden = false;
    const status = await refresh(false);
    if (status && lastUx && lastUx.autoAdvance) {
      showSummary(status, true, true);
    } else if (!status || !status.permission ||
               status.permission.state !== "granted") {
      $("step-allow").classList.add("next-step");
      $("grant-recommended").focus({preventScroll: false});
    }
  } else {
    await refresh(false);  // truthful state; pairing banner stays up
  }
});
const request = async (want) => {
  // chrome.permissions.request must come from this click; Chrome shows its
  // own confirmation. Visaly cannot grant this silently and does not try.
  for (const id of ["grant-recommended", "grant-all", "grant-tabs",
                    "decline"]) $(id).disabled = true;
  showBanner("grant-result", "checking", "Chrome is asking…",
    "Click Allow in Chrome's own box. If no box appeared, wait a " +
    "moment — this message changes by itself.",
    "Next click: Allow in Chrome's box.");
  const requestPromise = chrome.permissions.request(want)
    .catch(() => false);
  const slow = setTimeout(() => {
    showBanner("grant-result", "info", "Still waiting for Chrome.",
      "Chrome has not answered yet. Look for Chrome's Allow box; " +
      "if there is none, close this page, open it again, and " +
      "click Allow once more.",
      "Diagnostic code (safe to send to support): " +
      core.checkDiagnostic("allow-request", {build: BUILD}));
  }, 10000);
  const granted = await core.bounded(() => requestPromise, 60000, null);
  clearTimeout(slow);
  if (granted === null) {
    showBanner("grant-result", "failure", "Chrome did not answer.",
      "Visaly waited a full minute and Chrome's Allow box never " +
      "finished. Nothing was changed.",
      "Next click: “Allow Visaly on employer sites” again. If " +
      "Chrome's box appears late and you click Allow, this page " +
      "updates by itself.");
    await refresh(false);
    return;
  }
  await ask({op: "permission-asked", declined: !granted});
  $("step-allow").classList.remove("next-step");
  $("grant-result").hidden = true;
  const status = await refresh(true);  // banner + auto-advance tell the truth
  if (!granted && status) $("continue").focus({preventScroll: false});
};
$("perm-retry").addEventListener("click", async () => {
  $("perm-retry").disabled = true;
  showBanner("perm-state", "checking", "Checking Allow again…",
    "This takes at most 3 seconds.", "");
  await refresh(false);
  $("perm-retry").disabled = false;
});
$("grant-recommended").addEventListener("click", () => request(
  {origins: ["https://*/*"], permissions: ["tabs"]}));
$("grant-all").addEventListener("click", () => request(
  {origins: ["https://*/*"]}));
$("grant-tabs").addEventListener("click", () => request(
  {permissions: ["tabs"]}));
$("decline").addEventListener("click", async () => {
  if ($("decline").disabled) return;
  $("decline").disabled = true;
  await ask({op: "permission-asked", declined: true});
  $("grant-result").hidden = true;
  await refresh(false);  // declined: Fill-this-tab fallback + Continue
  $("continue").focus({preventScroll: false});
});
$("continue").addEventListener("click", async () => {
  if ($("continue").disabled) return;
  if (lastUx && lastUx.continue.action === "code") {
    $("step-code").scrollIntoView({block: "nearest"});
    $("token").focus({preventScroll: true});
    return;
  }
  $("continue").disabled = true;
  $("continue").setAttribute("aria-busy", "true");
  const status = await refresh(false);
  $("continue").disabled = false;
  $("continue").removeAttribute("aria-busy");
  if (status) showSummary(status, true, true);
  else if (lastStatus) showSummary(lastStatus, true, false);
});
$("done-close").addEventListener("click", () => {
  window.close();
  setTimeout(() => { $("done-close-hint").hidden = false; }, 400);
});
$("show-log").addEventListener("click", async () => {
  if ($("show-log").disabled) return;
  $("show-log").disabled = true;
  const reply = await ask({op: "error-log"});
  $("show-log").disabled = false;
  $("log").hidden = false;
  if (!reply || !Array.isArray(reply.entries)) {
    $("log").textContent =
      "Visaly could not read the list just now. That does not mean " +
      "it is empty. Click “Show the list” to try again.";
    return;
  }
  const entries = reply.entries.filter((e) => e && typeof e === "object");
  $("log").textContent = entries.length
    ? entries.map((e) => {
        const when = new Date(e.at);
        return (Number.isNaN(when.getTime()) ? "Time unknown" : when.toLocaleString()) +
          "  " + String(e.kind || "note") + "  " + String(e.detail || "");
      }).join("\n")
    : "Nothing here yet.";
});
// Granted in Chrome's settings mid-flow: auto-advance. Revoked mid-flow:
// choices re-enable at once with the reason in the banner.
chrome.permissions.onAdded.addListener(() => refresh(true));
chrome.permissions.onRemoved.addListener(() => refresh(false));

document.getElementById("copy-help")?.addEventListener("click", async () => {
  const words = "Set up Visaly in my Chrome for me. Read AGENTS.md and docs/SETUP-FOR-AGENTS.md in the Visaly project and follow them. Do every technical step yourself. Show me each click only I can make, one at a time, in super simple words: click “Get the folder ready” (Visaly makes a folder on my computer; it is named Visaly-extension), pick my Chrome profile if Visaly asks, click “Open Manage extensions in my Chrome”, turn ON “Developer mode” (top right corner), click “Load unpacked” (top left; a window opens), pick the folder named Visaly-extension and click “Select” on a Mac (or “Select Folder” on Windows) one time, the Visaly app shows me a code here on its screen, in the highlighted box, so I can click “Copy the code”, then go to the extension page Chrome opened for me, paste the code in the box there and click “Check and save code”, wait for the message “✓ Code saved. Visaly is answering.” (if it is red, read me the reason and the next click it shows), then click “Allow Visaly on employer sites” and Allow, then click the Continue button Visaly shows (its words may say “Continue to the code step” or “Continue with Fill this tab”). Never ask me for a password, code or technical detail.";
  const out = document.getElementById("copy-result");
  const button = document.getElementById("copy-help");
  if (button.disabled) return;
  button.disabled = true;
  try { await navigator.clipboard.writeText(words); out.textContent = "Copied — paste it to Claude Code or Codex."; }
  catch {
    out.textContent = "Copy did not work. Select these words and copy them yourself: " + words;
    out.style.userSelect = "all";
  } finally { button.disabled = false; }
});
