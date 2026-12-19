// Visaly extension shared logic (Bit 30): permission state machine, bounded
// retry timing, plain failure words, and the local-only error log rules.
// Pure functions only — no chrome.* calls — so the service worker, popup and
// options page all read the same truth, and tests can run this file in Node.
// Nothing here sends anything anywhere; the log it shapes stays on this
// computer, capped, with no answers and no addresses carrying codes.
globalThis.VisalyExtCore = (() => {
  const HTTPS = "https://*/*";
  const CHECK_TIMEOUT_MS = 3000;
  const LOG_CAP = 100;

  // Every user-visible check is bounded. Chrome APIs, storage, a waking
  // service worker and localhost can each stall independently; none may
  // strand a spinner. The fallback is a truthful "could not check" value,
  // never a guessed success. Late replies are ignored by the race.
  const bounded = (work, ms, fallback) => new Promise((resolve, reject) => {
    let done = false;
    const finish = (value) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      resolve(value);
    };
    const fail = (error) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      reject(error);
    };
    const timer = setTimeout(() => finish(fallback),
                             ms || CHECK_TIMEOUT_MS);
    // Only a timeout yields the fallback; a real rejection stays a
    // rejection so callers can classify it (e.g. injection CSP vs hang).
    Promise.resolve().then(work).then(finish, fail);
  });
  const LOG_DETAIL = 160;

  // Employer-site permission state. Chrome requires the candidate to grant
  // optional access themselves — no code can grant it silently — so this
  // machine only ever describes what Chrome reports plus what Visaly
  // remembers being asked/granted before (to tell "never asked" from
  // "declined" from "granted once, since revoked").
  //   https: employer-site host access granted now
  //   tabs:  optional tabs permission granted now
  //   asked / declined / everGranted: remembered onboarding history
  const permissionState = (input) => {
    const https = Boolean(input && input.https);
    const tabs = Boolean(input && input.tabs);
    const asked = Boolean(input && input.asked);
    const declined = Boolean(input && input.declined);
    const everGranted = Boolean(input && input.everGranted);
    let state, label, detail;
    if (input && input.unknown) {
      state = "unknown";
      label = "Visaly could not check Allow.";
      detail = "Chrome did not answer the check in time. The Allow " +
        "buttons below still work, and “Fill this tab” still works.";
    } else if (https && tabs) {
      state = "granted";
      label = "✓ Done. Visaly can work on employer sites (secure sites).";
      detail = "Forms fill as they open. Visaly can see tab names, " +
        "so it knows which form is where.";
    } else if (https && !tabs) {
      state = "partial-https";
      label = "Visaly can work on employer sites. Tab names are off.";
      detail = "Forms fill as they open. Click “Allow tab names " +
        "only” if you want Visaly to see tab names too.";
    } else if (!https && tabs) {
      state = "partial-tabs";
      label = "Allow is off. Tab names are on.";
      detail = "Visaly cannot fill a form until you click “Fill " +
        "this tab”. Click “Allow Visaly on employer sites” and " +
        "forms fill as they open.";
    } else if (everGranted) {
      state = "revoked";
      label = "Allow is off.";
      detail = "You turned Allow off. “Fill this tab” still works. " +
        "Or click Allow again and forms fill as they open.";
    } else if (declined || asked) {
      state = "declined";
      label = "Allow is off.";
      detail = "“Fill this tab” still works, one click at a time. " +
        "You can click Allow any time.";
    } else {
      state = "not-asked";
      label = "Allow is not on yet.";
      detail = "Click “Allow Visaly on employer sites”. Then click " +
        "Allow. Forms then fill as they open.";
    }
    return {state, https, tabs, canAutoFill: https, label, detail,
            unknown: state === "unknown",
            checkFailed: Boolean(input && input.checkFailed),
            recommended: !(https && tabs)};
  };

  // What the Allow step should LOOK like for each permission state. The
  // bug this fixes: granted showed "Done" above three greyed-out Allow
  // buttons and a live "Not now" — a dead end with no way forward. Every
  // state now has exactly one obvious next click: granted collapses the
  // choices and offers Continue; a partial grant enables only the choice
  // that is still missing (the rest say why they are off); declined and
  // revoked keep "Fill this tab" plus Continue, with Allow re-enabled.
  // A disabled button always carries its why and the next action.
  const permissionUx = (permission, opts) => {
    const p = permission || {};
    const paired = Boolean(opts && opts.paired && opts.reachable);
    const on = (why) => ({enabled: true, why: why || ""});
    const off = (why) => ({enabled: false, why});
    const cont = (show, label, action) => ({
      show, enabled: show, label: label || "Continue",
      action: action || (paired ? "summary" : "code"),
      why: show ? "" : "Continue appears once you choose Allow or " +
                        "“Not now” above."});
    const base = {state: p.state || "not-asked", showChoices: true,
                  showDecline: true, autoAdvance: false};
    switch (p.state) {
      case "granted":
        return Object.assign(base, {
          tone: "success", showChoices: false, showDecline: false,
          autoAdvance: true,
          title: "✓ Done. Allow is on.",
          detail: "Visaly can work on secure employer sites and see tab " +
                  "names, so forms fill as they open. There is " +
                  "nothing left to allow.",
          next: paired
            ? "Next click: “Continue” below."
            : "Next click: “Continue” below — it takes you to the " +
              "code step, the one thing still missing.",
          choices: {
            recommended: off("Already allowed — nothing to click."),
            all: off("Employer sites are already allowed."),
            tabs: off("Tab names are already allowed."),
            decline: off("Allow is already on, so “Not now” no " +
                         "longer applies. “Turn Allow off” below " +
                         "explains how to undo it.")},
          continue: cont(true, paired ? "Continue" :
                                      "Continue to the code step"),
          summary: {title: paired ? "✓ You are set up." : "Allow is on. One step left.",
                    detail: paired
                      ? "Code saved and checked, Allow on: forms " +
                        "fill as they open on secure employer sites. " +
                        "You check every answer and press Submit yourself."
                      : "Allow is on. Your code is not in yet — " +
                        "paste it in the code step so Visaly can " +
                        "fill forms for you."}});
      case "partial-https":
        return Object.assign(base, {
          tone: "success", autoAdvance: true,
          title: "✓ Allow is on. Forms fill as they open.",
          detail: "Only tab names are off. That part is optional — " +
                  "it just helps Visaly know which form is where.",
          next: "Next click: “Continue” below. Or click “Allow tab " +
                "names only” first if you want that too.",
          choices: {
            recommended: off("Employer sites are already allowed; " +
                             "only tab names remain, below."),
            all: off("Employer sites are already allowed."),
            tabs: on("The one choice still missing."),
            decline: off("Allow is already on, so “Not now” no " +
                         "longer applies.")},
          showDecline: false,
          continue: cont(true, paired ? "Continue" :
                                      "Continue to the code step"),
          summary: {title: paired ? "✓ You are set up." : "Allow is on. One step left.",
                    detail: paired
                      ? "Code saved and checked, Allow on: forms " +
                        "fill as they open on secure employer sites. " +
                        "Tab names are off, which is fine."
                      : "Allow is on. Your code is not in yet — " +
                        "paste it in the code step so Visaly can " +
                        "fill forms for you."}});
      case "partial-tabs":
        return Object.assign(base, {
          tone: "failure",
          title: "Tab names are on. Allow is still off.",
          detail: "Visaly cannot fill a form as it opens until " +
                  "employer sites are allowed. “Fill this tab” " +
                  "works meanwhile, one click at a time.",
          next: "Next click: “Allow Visaly on employer sites”, " +
                "then click Allow.",
          choices: {
            recommended: on("The one choice still missing."),
            all: on("Employer sites without tab names."),
            tabs: off("Tab names are already allowed."),
            decline: on("Skip Allow and use “Fill this tab”.")},
          continue: cont(true, paired ? "Continue with “Fill this tab”" :
                                      "Continue to the code step"),
          summary: {title: "✓ You are set up — with “Fill this tab”.",
                    detail: "Allow is off, so Visaly fills a form " +
                            "only when you click “Fill this tab” in " +
                            "the Visaly popup. You can turn Allow on " +
                            "here any time."}});
      case "declined":
        return Object.assign(base, {
          tone: "info", showDecline: false,
          title: "Allow is off. That is OK.",
          detail: "Visaly fills a form only when you click “Fill " +
                  "this tab” in the Visaly popup, one click at a " +
                  "time. You can turn Allow on here any time.",
          next: "Next click: “Continue” below. Or click “Allow " +
                "Visaly on employer sites” if you changed your mind.",
          choices: {
            recommended: on("Turn Allow on after all."),
            all: on("Employer sites without tab names."),
            tabs: on("Tab names without employer sites."),
            decline: off("You already chose “Not now”.")},
          continue: cont(true, paired ? "Continue" :
                                      "Continue to the code step"),
          summary: {title: "✓ You are set up — with “Fill this tab”.",
                    detail: "Allow is off, so Visaly fills a form " +
                            "only when you click “Fill this tab” in " +
                            "the Visaly popup. You can turn Allow on " +
                            "here any time."}});
      case "revoked":
        return Object.assign(base, {
          tone: "failure",
          title: "Allow was turned off.",
          detail: "Forms no longer fill as they open. “Fill this " +
                  "tab” still works, one click at a time — or turn " +
                  "Allow back on below.",
          next: "Next click: “Allow Visaly on employer sites”, " +
                "then click Allow. Or “Continue” to keep using " +
                "“Fill this tab”.",
          choices: {
            recommended: on("Turn Allow back on."),
            all: on("Employer sites without tab names."),
            tabs: on("Tab names without employer sites."),
            decline: on("Keep Allow off and use “Fill this tab”.")},
          continue: cont(true, paired ? "Continue with “Fill this tab”" :
                                      "Continue to the code step"),
          summary: {title: "✓ You are set up — with “Fill this tab”.",
                    detail: "Allow is off, so Visaly fills a form " +
                            "only when you click “Fill this tab” in " +
                            "the Visaly popup. You can turn Allow on " +
                            "here any time."}});
      case "unknown":
        return Object.assign(base, {
          tone: "failure",
          title: "Visaly could not check Allow.",
          detail: "Chrome did not answer within 3 seconds, so " +
                  "Visaly will not guess. The buttons below are " +
                  "still usable: click Allow, or check again. " +
                  "“Fill this tab” works either way.",
          next: "Next click: “Check Allow again” below. Or click " +
                "“Allow Visaly on employer sites”, then click Allow.",
          choices: {
            recommended: p.https
              ? off("Employer sites were already allowed when last checked.")
              : on("Ask Chrome to allow employer sites and tab names."),
            all: p.https
              ? off("Employer sites were already allowed when last checked.")
              : on("Employer sites without tab names."),
            tabs: p.tabs
              ? off("Tab names were already allowed when last checked.")
              : on("Tab names without employer sites."),
            decline: on("Skip Allow and use “Fill this tab”.")},
          continue: cont(true, paired ? "Continue with “Fill this tab”" :
                                      "Continue to the code step"),
          summary: {title: "✓ You are set up — with “Fill this tab”.",
                    detail: "Allow could not be checked, so Visaly " +
                            "fills a form only when you click “Fill " +
                            "this tab”. You can check Allow again " +
                            "here any time."}});
      default:  // not-asked
        return Object.assign(base, {
          tone: "info",
          title: "Allow is not on yet.",
          detail: "Click the big button, then click Allow. Forms " +
                  "then fill as they open. You can turn this off " +
                  "any time; without it, “Fill this tab” fills one " +
                  "form at a time.",
          next: "Next click: “Allow Visaly on employer sites”, " +
                "then click Allow. Or “Not now” to use “Fill " +
                "this tab” instead.",
          choices: {
            recommended: on("Employer sites and tab names together."),
            all: on("Employer sites without tab names."),
            tabs: on("Tab names without employer sites."),
            decline: on("Skip Allow and use “Fill this tab”.")},
          continue: cont(false),
          summary: {title: "✓ You are set up.",
                    detail: "Open an employer's form and Visaly " +
                            "fills it. You check every answer and " +
                            "press Submit yourself."}});
    }
  };

  // Truthful server state for popup/options: never claim "paired" is the
  // same as "answering", and tell a wrong/rotated code apart from the app
  // simply not running.
  const serverState = (input) => {
    const paired = Boolean(input && input.paired);
    const status = input && input.status;
    if (!paired) {
      return {state: "unpaired", tone: "failure",
              label: "Your code is not in yet. The code is in the " +
                     "Visaly app, on the ‘Add Visaly to Chrome’ " +
                     "screen. Copy it there. Paste it here.",
              next: "Next click: “Code and Allow…”, paste the code, " +
                    "then click “Check and save code”."};
    }
    if (status === 200) {
      return {state: "ok", tone: "success",
              label: "✓ Done. Visaly is answering on this computer.",
              next: ""};
    }
    if (status === 401 || status === 403 || status === 404) {
      return {state: "wrong-code", tone: "failure",
              label: "That code did not work. Copy the code in the " +
                     "Visaly app, on the ‘Add Visaly to Chrome’ " +
                     "screen. Paste it here.",
              next: "Next click: “Code and Allow…”, paste the fresh " +
                    "code, then click “Check and save code”."};
    }
    return {state: "down", tone: "failure",
            label: "Visaly is not answering. Is Visaly open on " +
                   "this computer? Open Visaly, then try again.",
            next: "Next: open Visaly on this computer, wait for its " +
                  "screen, then click “Code and Allow…” and “Check " +
                  "and save code”."};
  };

  // --- pairing: clean the pasted code, pick the numbers to try, and say
  // exactly what happened. A code copied out of chat, a note or a PDF often
  // arrives with spaces, line breaks or quotes around it; none of those are
  // part of the code, so they all come off before anything is checked.
  const cleanCode = (value) => String(value == null ? "" : value)
    .replace(/[\s\u200b-\u200d\ufeff"'`‘’“”«»]/g, "");

  // The number on the page first, then every number Visaly may use:
  // 8765 normally, 8766 for a second copy, 8767-8776 when the usual
  // number is held by a stale/foreign process and the launcher starts
  // the current build on a spare number (Bit 52). Discovery is by
  // identity/hello handshake on each number — the code is still only
  // sent to a service that has shown itself to be Visaly.
  // Bit 80: waking the app. The Mac app and the Windows installer
  // register this address; opening it starts Visaly (or brings it
  // forward) and its launcher ensures the server. Chrome asks the
  // person once before handing over — that click is theirs.
  const WAKE_URL = "visaly://open";
  const pairingPorts = (entered) => {
    const ports = [];
    const candidates = [Number(entered)];
    for (let port = 8765; port <= 8776; port++) candidates.push(port);
    for (const port of candidates) {
      if (Number.isInteger(port) && port >= 1024 && port <= 65535 &&
          !ports.includes(port)) ports.push(port);
    }
    return ports;
  };

  // Is this page Visaly's own front page? The pairing probe reads the front
  // page WITHOUT the code first, so the code is only ever sent to a service
  // that has shown itself to be Visaly — never to whatever else happens to
  // be listening on a number.
  const isVisalyPage = (text) =>
    /<title>\s*Visaly\s*<\/title>/i.test(String(text || ""));

  // The identity answer (Bit 48): Visaly says who it is, which pairing
  // protocol it speaks and which extension build it expects — before the
  // code is sent anywhere. An older Visaly has no identity answer; its
  // front page still proves it is Visaly, just a stale one.
  const isVisalyIdentity = (json) =>
    Boolean(json && json.app === "Visaly" &&
            Number.isInteger(json.pairing_protocol));

  // Which side is older? Builds look like bit51-1. An app older than
  // this extension is a stale APP (restart/update the app); an app
  // newer than this extension is a stale EXTENSION (reload the
  // folder). Naming the wrong side sends the person in circles.
  const buildNumber = (build) => {
    const match = /^bit(\d+)-(\d+)$/.exec(String(build || ""));
    return match ? Number(match[1]) * 1000 + Number(match[2]) : null;
  };
  const olderSide = (appBuild, extensionBuild) => {
    const app = buildNumber(appBuild);
    const ext = buildNumber(extensionBuild);
    if (app === null || ext === null || app === ext) return null;
    return app < ext ? "app" : "extension";
  };

  // A short, safe diagnostic the person can read out or paste to support:
  // stage, HTTP status, number and builds only — never the code.
  const diagnostic = (stage, opts) => {
    const o = opts || {};
    const clean = (v) => String(v == null ? "" : v)
      .replace(/[^a-z0-9-]/gi, "").slice(0, 24) || "-";
    return "VIS-PAIR-" + clean(stage).toUpperCase() +
      "-" + (Number.isInteger(o.status) ? o.status : "none") +
      "-P" + (Number.isInteger(o.port) ? o.port : "-") +
      "-E" + clean(o.build) + "-A" + clean(o.appBuild);
  };

  const checkDiagnostic = (stage, opts) => {
    const o = opts || {};
    const clean = (v) => String(v == null ? "" : v)
      .replace(/[^a-z0-9-]/gi, "").slice(0, 24) || "-";
    return "VIS-CHECK-" + clean(stage).toUpperCase() + "-" +
      clean(o.reason || "timeout").toUpperCase() + "-E" + clean(o.build);
  };

  // One truthful result for every pairing outcome, with the reason and the
  // next click in plain words. `keptSaved`: an older saved code is still
  // saved untouched (a failed check never overwrites a working code).
  const pairingResult = (state, opts) => {
    const o = opts || {};
    const kept = o.keptSaved
      ? " Your older saved code is still saved — nothing was changed."
      : "";
    const results = {
      "checking": {ok: false, tone: "checking",
        title: "Checking your code…",
        detail: "Visaly is asking the Visaly app on this computer. " +
                "This takes a moment.",
        next: "Wait for the green “Code saved” message. Do not " +
              "click again yet."},
      "saved": {ok: true, tone: "success",
        title: "✓ Code saved. Visaly is answering.",
        detail: (o.moved
          ? "Visaly was answering on number " + o.port + ", so that " +
            "number is saved too. "
          : "") + "Your code was checked with the Visaly app and " +
          "only then saved." + (o.warning ? " " + o.warning : ""),
        next: o.allowDone
          ? "You are done. Open an employer's form and Visaly " +
            "fills it as it opens."
          : "Next click: “Allow Visaly on employer sites” below, " +
            "then click Allow."},
      "no-code": {ok: false, tone: "failure",
        title: "No code yet.",
        detail: "The code box is empty, so there was nothing to check.",
        next: "In the Visaly app, on the ‘Add Visaly to Chrome’ " +
              "screen, click “Copy the code” — it is shown there " +
              "even if that step says Done. Paste it above, then " +
              "click “Check and save code”."},
      "wrong-code": {ok: false, tone: "failure",
        title: "That code did not work.",
        detail: "Visaly is open on this computer, but it said no to " +
                "that code. The code may be old, or a letter may be " +
                "missing." + kept,
        next: "In the Visaly app, on the ‘Add Visaly to Chrome’ " +
              "screen, click “Copy the code”. Paste it above, then " +
              "click “Check and save code”."},
      "not-found": {ok: false, tone: "failure", action: "open-app",
        title: "The Visaly app is not answering.",
        detail: "Nothing answered on the numbers Visaly uses, so " +
                "your code was not sent anywhere. The Visaly app " +
                "is closed, or it did not start." + kept,
        next: "Click “Open Visaly for me” below. Chrome may ask " +
              "first — click Open. Visaly starts, and this page " +
              "keeps checking by itself and saves your code as " +
              "soon as Visaly answers; you do not need to click " +
              "Check again. If nothing opens, open Visaly.app in " +
              "Applications on a Mac, or the Visaly button on " +
              "your desktop on Windows, and wait for its screen."},
      "not-visaly": {ok: false, tone: "failure", action: "open-app",
        title: "That number is not Visaly.",
        detail: "Something else on this computer answered, so your " +
                "code was not sent there. Visaly itself was not " +
                "found." + kept,
        next: "Close Visaly completely (Mac: right-click Visaly " +
              "in the Dock, click Quit; Windows: close the " +
              "Visaly window), then open Visaly again and wait " +
              "for its screen. Leave the number as 8765, then " +
              "click “Check and save code” again."},
      "bad-port": {ok: false, tone: "failure",
        title: "That number is wrong.",
        detail: "The number must be between 1024 and 65535. " +
                "Visaly normally uses 8765.",
        next: "Put the number back to 8765, then click “Check and " +
              "save code”."},
      "stale-extension": {ok: false, tone: "failure",
        title: "This copy of Visaly in Chrome is out of date.",
        detail: "The Visaly app is newer than the extension Chrome " +
                "is running, and it did not accept the pairing " +
                "check. This happens " +
                "when the staged extension folder is old." + kept,
        next: "In the Visaly app, on the ‘Add Visaly to Chrome’ " +
              "screen, click “Get the folder ready”. Then in Chrome " +
              "open Manage extensions, find Visaly and click its " +
              "reload arrow. Come back here and click “Check and " +
              "save code”. If there is no reload arrow, click “Load " +
              "unpacked” and pick the Visaly-extension folder in " +
              "Downloads."},
      "stale-app": {ok: false, tone: "failure",
        title: "An old Visaly app is still running.",
        detail: "Visaly answered, but it is an old copy from " +
                "before the update, and it did not accept the " +
                "pairing check either." + kept,
        next: "Close Visaly completely: on a Mac, right-click " +
              "Visaly in the Dock and click Quit; on Windows, " +
              "close the Visaly window. Then open Visaly again " +
              "(Visaly.app in Applications, or the Visaly button " +
              "on your desktop), wait for its screen — opening " +
              "it now restarts the old copy for you — then come " +
              "back here and click “Check and save code”. If it " +
              "still says this, run the Visaly installer again, " +
              "then open Visaly and retry."},
      "server-error": {ok: false, tone: "failure",
        title: "Visaly answered with an error" +
               (o.status ? " (" + o.status + ")" : "") + ".",
        detail: "Visaly is open, but its answer to the check was an " +
                "error, so nothing new was saved. Visaly in Chrome " +
                "tried twice." + kept,
        next: "Close Visaly, open it again, wait for its screen, " +
              "then click “Check and save code”. If it keeps " +
              "failing, send the diagnostic code below to support — " +
              "it contains no code or personal detail."},
      "timeout": {ok: false, tone: "failure",
        title: "Visaly took too long to answer.",
        detail: "Visaly's page answered, but the check itself did " +
                "not finish in time, twice. Visaly may still be " +
                "starting, or the computer is very busy." + kept,
        next: "Wait until the Visaly app screen is fully loaded, " +
              "then click “Check and save code” again. If it keeps " +
              "timing out, close Visaly, open it again, and retry."},
      "saved-unverified": {ok: true, tone: "success",
        title: "✓ Code saved. One last check is still running.",
        detail: (o.warning ? o.warning + " " : "") +
                "Visaly accepted your code and it is saved. The " +
                "final confirmation hello did not finish, which " +
                "usually means Visaly was busy for a moment.",
        next: "Click “Check and save code” once more (leave the " +
              "box as it is) to see the full green confirmation. " +
              "Then allow Visaly on employer sites below if asked."},
      "error": {ok: false, tone: "failure",
        title: "Visaly answered, but something went wrong.",
        detail: "The check did not finish, so nothing new was " +
                "saved." + kept,
        next: "Wait a moment, then click “Check and save code” " +
              "again. If it keeps failing, close Visaly, open it " +
              "again, and retry."},
    };
    const found = results[state] || results.error;
    return Object.assign({state: results[state] ? state : "error"}, found);
  };

  // Bounded injection retry: a tab mid-navigation or a frame being replaced
  // gets a few spaced tries, then a plain message — never an endless loop.
  const RETRY_DELAYS = [400, 1200, 3000];
  const retryDelay = (attempt) =>
    attempt >= 0 && attempt < RETRY_DELAYS.length ? RETRY_DELAYS[attempt] : null;

  // Reconnect to the local app after it restarts: bounded backoff, capped.
  const RECONNECT_DELAYS = [5000, 15000, 30000, 60000];
  const reconnectDelay = (attempt) =>
    RECONNECT_DELAYS[Math.min(Math.max(attempt, 0), RECONNECT_DELAYS.length - 1)];

  // Plain words for injection failures, and whether retrying can help.
  // A page's own CSP does not block extension isolated-world scripts, but
  // browser-internal pages, the Web Store and some locked-down pages refuse
  // outright; those are said plainly, never silently swallowed.
  const classifyInjectError = (message) => {
    const text = String(message || "");
    if (/chrome:\/\/|chrome-extension:\/\/|extensions gallery|web store|Cannot access contents of url/i.test(text)) {
      return {kind: "restricted", retryable: false,
              plain: "Visaly cannot work on this page. Open the " +
                     "employer's form and try there."};
    }
    if (/missing host permission|not been granted|Cannot access/i.test(text)) {
      return {kind: "no-access", retryable: false,
              plain: "Visaly cannot work on this site yet. Click " +
                     "“Fill this tab”, or click “Allow Visaly on " +
                     "employer sites”."};
    }
    if (/no frame|frame.*(removed|gone)|no tab|tab.*closed|receiving end does not exist/i.test(text)) {
      return {kind: "frame-gone", retryable: true,
              plain: "The page moved while Visaly was starting. If the " +
                     "form is still open, click “Fill this tab” again."};
    }
    if (/content security policy|csp|refused to (load|execute)/i.test(text)) {
      return {kind: "csp", retryable: false,
              plain: "This page stopped Visaly. Fill this form " +
                     "yourself, or open it in Visaly."};
    }
    return {kind: "unknown", retryable: true,
            plain: "Visaly could not start on this page. Open the " +
                   "form again and click “Fill this tab”."};
  };

  // Local-only error log shaping: fixed fields only, addresses reduced to
  // origin+path (query strings can carry codes and are dropped), anything
  // credential-shaped redacted, detail truncated, list capped. Answers are
  // never a field here, so they cannot be logged by accident.
  const redact = (text) => String(text || "")
    .replace(/https?:\/\/[^\s"'<>]+/gi, (url) => {
      try { const u = new URL(url); return u.origin + u.pathname; }
      catch (error) { return "[address removed]"; }
    })
    .replace(/\b(token|password|passwd|code|secret|authorization)\b\s*[:=]\s*\S+/gi,
             "$1=[removed]")
    .replace(/\bAPP-[0-9a-f]{6,40}\b/gi, "APP-[removed]")
    .replace(/\b[A-Za-z0-9_-]{32,}\b/g, "[removed]")
    .slice(0, LOG_DETAIL);
  const logEntry = (kind, detail, at) => ({
    at: typeof at === "number" ? at : Date.now(),
    kind: String(kind || "note").replace(/[^a-z0-9-]/gi, "").slice(0, 40) || "note",
    detail: redact(detail),
  });
  const capLog = (entries, entry, cap) => {
    const list = Array.isArray(entries) ? entries.slice() : [];
    list.push(entry);
    return list.slice(-(cap || LOG_CAP));
  };

  // Duplicate-injection guard decision: the same tab+address injected a
  // moment ago (navigation + SPA route events fire together) is one
  // injection, not two. An explicit “Fill this tab” always wakes the agent.
  const isDuplicate = (last, tabId, url, now, explicit) => {
    if (explicit || !last) return false;
    return last.tabId === tabId && last.url === url &&
           now - last.at >= 0 && now - last.at < 3000;
  };

  return {HTTPS, CHECK_TIMEOUT_MS, bounded, LOG_CAP, permissionState,
          permissionUx, serverState,
          cleanCode,
          WAKE_URL, pairingPorts, isVisalyPage, isVisalyIdentity, olderSide,
          diagnostic,
          checkDiagnostic,
          pairingResult, retryDelay,
          reconnectDelay, classifyInjectError, logEntry, capLog, isDuplicate};
})();
