// Fills an application form that is open in a browser: the answers Visaly worked out, and
// the CV. Visaly's helper in that browser runs it (handoff.py); the browser reads this file
// from disk each time, so a change here needs no reload. It never presses Submit and never
// touches a robot check: the candidate checks the form and sends it themselves. It returns
// what it did.
//
// The field reader below is the form walker's own, so labels match what Visaly answered.
//
// What it does, and never does:
// - presses only the posting's own "Apply now" (which opens the form), "Apply manually" where
//   a page offers to read the CV instead (Visaly fills the form itself; "Autofill with resume"
//   and "Apply with LinkedIn" are never pressed), and a cookie banner's button: its decline
//   button, or, when the banner offers no way to decline and stays in the way, its accept
//   button; never Submit, Send or any button that sends a form, never a robot check;
// - gets to the form first (Bit 6): cookie banners declined (behind Manage layers too,
//   optional toggles turned off; an accept-only banner is answered only when it blocks
//   the form, otherwise left for the candidate), non-essential overlays dismissed,
//   already-applied/closed/email-only postings parked with a plain reason;
// - never fills a sign-in page or a password field;
// - asks Visaly for any question the saved answers do not cover (the answer bank, the
//   candidate's standing answers, the AI when needed) and fills the answer;
// - checks each value stayed in place, and fills questions that appear later (a follow-up
//   question, the next step the candidate moves to) without touching what was filled or typed.
async (data) => {
  var key = function (s) {
    return String(s || '').toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '')
      .replace(/[^\p{L}\p{N}_ ]/gu, ' ').replace(/\brequired\b/g, ' ').split(/\s+/).filter(Boolean).join(' ');
  };
  // The card in the corner that tells the candidate what Visaly did and what is left:
  //   note(lines, tone, more): lines[0] is the headline, the rest short sentences;
  //   tone 'ok' (done, or working when the headline ends in an ellipsis), 'warn' (needs you),
  //   'wait' (waiting for the AI); more = {stats: ['14 fields filled', ...],
  //   left: [{name, why}], extra: n more left, wait: {doing, left: seconds}, next: 'sentence'}.
  // Inline styles only, each reset, so the employer's page cannot restyle it.
  var noteTimer = null, lastNote = null, cardClosed = false;
  var note = function (lines, tone, more) {
    lastNote = [lines, tone, more];  // restored if the page replaces its body (Bit 22)
    cardClosed = false;
    more = more || {};
    var old = document.getElementById('visaly-note');
    if (old) { old.remove(); }
    if (noteTimer) { clearInterval(noteTimer); noteTimer = null; }
    var working = tone === 'ok' && /…$|\.\.\.$/.test(String(lines[0] || ''));
    // an error is never green and never a tick (Bit 10); warn is amber, wait blue
    var look = working ? {ring: '#0f766e', soft: '#f0fdfa', mark: ''}
      : tone === 'warn' ? {ring: '#b45309', soft: '#fffbeb', mark: '!'}
      : tone === 'error' ? {ring: '#b91c1c', soft: '#fef2f2', mark: '!'}
      : tone === 'wait' ? {ring: '#1d4ed8', soft: '#eff6ff', mark: ''}
      : {ring: '#047857', soft: '#ecfdf5', mark: '✓'};
    var still = false;
    try { still = window.matchMedia('(prefers-reduced-motion: reduce)').matches; }
    catch (e) { still = false; }
    var FONT = '-apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif';
    var el = function (tag, style, text) {
      var made = document.createElement(tag);
      made.setAttribute('style', 'all:initial;box-sizing:border-box;display:block;font-family:' + FONT +
        ';color:#0f2a37;' + (style || ''));
      if (text !== undefined) { made.textContent = text; }
      return made;
    };
    var box = el('div', 'position:fixed;bottom:16px;right:16px;z-index:2147483647;width:360px;' +
      'max-width:calc(100% - 32px);max-height:calc(100% - 32px);overflow:auto;background:#fff;' +
      'border-radius:16px;border:1px solid #dbe4e8;box-shadow:0 18px 50px rgba(6,40,58,.22);' +
      'font-size:14px;line-height:1.45;text-align:left;');
    box.id = 'visaly-note';
    box.setAttribute('role', 'status');
    box.setAttribute('aria-live', 'polite');

    // the headline, with a sign of where things stand
    var head = el('div', 'display:flex;align-items:flex-start;gap:10px;padding:14px 40px 10px 14px;');
    var sign = el('div', 'flex:none;width:26px;height:26px;border-radius:50%;display:flex;align-items:center;' +
      'justify-content:center;font-size:14px;font-weight:700;color:#fff;background:' + look.ring + ';');
    if (working || tone === 'wait') {
      sign.setAttribute('style', sign.getAttribute('style') + 'background:' + look.soft + ';border:3px solid ' +
        look.soft + ';border-top-color:' + look.ring + (still ? '' : ';animation:visaly-spin 0.9s linear infinite') + ';');
    } else {
      sign.textContent = look.mark;
    }
    head.appendChild(sign);
    var words = el('div', 'flex:1;min-width:0;');
    words.appendChild(el('div', 'font-size:15px;font-weight:650;line-height:1.3;', lines[0]));
    lines.slice(1).forEach(function (text) {
      words.appendChild(el('div', 'margin-top:3px;color:#475569;font-size:13px;', text));
    });
    head.appendChild(words);
    box.appendChild(head);
    var spin = el('style', '');
    spin.setAttribute('style', 'display:none');
    spin.textContent = '@keyframes visaly-spin{to{transform:rotate(360deg)}}' +
      '#visaly-note button:focus-visible{outline:2px solid #0f766e;outline-offset:2px}' +
      '@media (prefers-reduced-motion: reduce){#visaly-note *{animation:none!important;' +
      'transition:none!important}}';
    box.appendChild(spin);

    // what was done, as small chips
    if ((more.stats || []).length) {
      var chips = el('div', 'display:flex;flex-wrap:wrap;gap:6px;padding:0 14px 10px 50px;');
      more.stats.forEach(function (text) {
        chips.appendChild(el('span', 'display:inline-block;padding:2px 9px;border-radius:999px;background:#ecfdf5;' +
          'color:#047857;font-size:12px;font-weight:600;', '✓ ' + text));
      });
      box.appendChild(chips);
    }

    // waiting for the AI: what it is doing, and a bar that fills as the wait passes
    if (more.wait) {
      var panel = el('div', 'margin:0 14px 10px;padding:10px 12px;border-radius:12px;background:#eff6ff;');
      panel.appendChild(el('div', 'font-size:12px;font-weight:700;color:#1d4ed8;', 'Waiting for the AI'));
      panel.appendChild(el('div', 'margin-top:2px;font-size:13px;color:#1e3a8a;',
        'It is ' + (more.wait.doing || 'busy with another Visaly task') + '. Your form goes next.'));
      var track = el('div', 'margin-top:8px;height:6px;border-radius:999px;background:#dbeafe;overflow:hidden;');
      var bar = el('div', 'height:6px;width:4%;border-radius:999px;background:#2563eb;transition:width .8s ease;');
      track.appendChild(bar);
      panel.appendChild(track);
      var eta = el('div', 'margin-top:5px;font-size:12px;color:#1e40af;');
      panel.appendChild(eta);
      box.appendChild(panel);
      var total = Math.max(15, more.wait.left || 60), began = Date.now();
      var tick = function () {
        var gone = (Date.now() - began) / 1000, rest = Math.max(0, total - gone);
        bar.style.width = Math.min(96, 4 + 92 * gone / total) + '%';
        eta.textContent = rest > 50 ? 'Free in about ' + Math.round(rest / 60 || 1) + ' min'
          : rest > 5 ? 'Free in under a minute' : 'Almost free: asking again…';
      };
      tick();
      noteTimer = setInterval(function () {
        if (!document.body.contains(box)) { clearInterval(noteTimer); noteTimer = null; return; }
        tick();
      }, 1000);
    }

    // what is left for the candidate: one line each, the reason under it; a click goes there
    if ((more.left || []).length) {
      var list = el('div', 'margin:0 14px 10px;border:1px solid #fde68a;border-radius:12px;overflow:hidden;');
      list.appendChild(el('div', 'padding:7px 12px;background:#fffbeb;font-size:12px;font-weight:700;color:#92400e;',
        'Left for you (outlined in orange) \u00b7 click one to go there'));
      var lastGroup = null;
      more.left.forEach(function (item, i) {
        if (item.group && item.group !== lastGroup) {
          lastGroup = item.group;
          list.appendChild(el('div', 'padding:6px 12px 2px;background:#fff;font-size:11.5px;' +
            'font-weight:700;color:#92400e;border-top:1px solid #fef3c7;',
            item.group + (item.groupCount > 1 ? ' (' + item.groupCount + ')' : '')));
        }
        var row = el('button', 'display:block;width:100%;padding:7px 12px;background:#fff;cursor:pointer;' +
          'border-top:' + (i ? '1px solid #fef3c7' : '0') + ';text-align:left;');
        row.type = 'button';
        row.appendChild(el('span', 'display:block;font-size:13px;font-weight:600;', item.name + '  \u2192'));
        if (item.why) { row.appendChild(el('span', 'display:block;font-size:12px;color:#64748b;', item.why)); }
        row.onclick = function () {
          var target = goTo(item.name, 'data-visaly-goto') || [].slice.call(document.querySelectorAll('[data-visaly-left]')).filter(function (x) {
            return String(x.getAttribute('data-visaly-left')).indexOf(item.name.replace(/\s*\(.*$/, '')) === 0;
          })[0] || [].slice.call(document.querySelectorAll('*')).filter(function (x) {
            return x.style && /f59e0b/i.test(x.style.outline || '') ;
          })[0];
          if (target) {
            target.scrollIntoView({block: 'center', behavior: still ? 'auto' : 'smooth'});
            try { target.focus({preventScroll: true}); } catch (e) { /* not focusable */ }
          }
        };
        list.appendChild(row);
      });
      if (more.extra) {
        list.appendChild(el('div', 'padding:6px 12px;border-top:1px solid #fef3c7;font-size:12px;color:#92400e;',
          'and ' + more.extra + ' more, outlined on the page'));
      }
      if (more.rest) {  // candidate-asked only: AI best answers, outlined to check
        var rest = el('button', 'display:block;width:100%;padding:9px 12px;border-top:1px solid #fde68a;' +
          'background:#1d4ed8;color:#fff;font-size:13px;font-weight:650;cursor:pointer;text-align:center;',
          'Fill the rest with the AI');
        rest.type = 'button';
        rest.setAttribute('data-visaly-rest', '1');
        rest.onclick = function () { more.rest(); };
        list.appendChild(rest);
      }
      box.appendChild(list);
    }

    // answers the AI wrote (outlined in blue dashes on the page): the candidate checks them
    if ((more.ai || []).length) {
      var mine = el('div', 'margin:0 14px 10px;border:1px dashed #93c5fd;border-radius:12px;overflow:hidden;');
      mine.appendChild(el('div', 'padding:7px 12px;background:#eff6ff;font-size:12px;font-weight:700;color:#1d4ed8;',
        'Written by the AI: check these before you submit'));
      more.ai.slice(0, 6).forEach(function (name, i) {
        var row = el('button', 'display:block;width:100%;padding:6px 12px;background:#fff;cursor:pointer;' +
          'border-top:' + (i ? '1px solid #dbeafe' : '0') + ';text-align:left;');
        row.type = 'button';
        row.appendChild(el('span', 'display:block;font-size:13px;font-weight:600;', name + '  →'));
        row.onclick = function () {
          var target = goTo(name, 'data-visaly-ai');
          if (target) {
            target.scrollIntoView({block: 'center', behavior: still ? 'auto' : 'smooth'});
            try { target.focus({preventScroll: true}); } catch (e) { /* not focusable */ }
          }
        };
        mine.appendChild(row);
      });
      if (more.ai.length > 6) {
        mine.appendChild(el('div', 'padding:6px 12px;border-top:1px solid #dbeafe;font-size:12px;color:#1d4ed8;',
          'and ' + (more.ai.length - 6) + ' more, outlined in blue on the page'));
      }
      box.appendChild(mine);
    }

    // candidate actions (Bit 13 guided mode / account confirm): plain
    // buttons, keyboard reachable, dismissible by the close button
    if ((more.actions || []).length) {
      var acts = el('div', 'display:flex;flex-wrap:wrap;gap:8px;padding:0 14px 12px 50px;');
      more.actions.forEach(function (action) {
        var btn = el('button', 'padding:8px 14px;border-radius:10px;cursor:pointer;' +
          'font-size:13px;font-weight:650;' + (action.primary
            ? 'background:#0f766e;color:#fff;border:1px solid #0f766e;'
            : 'background:#fff;color:#0f2a37;border:1px solid #cbd5e1;'), action.label);
        btn.type = 'button';
        if (action.id) { btn.setAttribute('data-visaly-action', action.id); }
        btn.onclick = function () { action.fn(); };
        acts.appendChild(btn);
      });
      box.appendChild(acts);
    }

    // the next step, and the panel beside the page
    var foot = el('div', 'display:flex;align-items:center;justify-content:space-between;gap:10px;' +
      'padding:10px 14px;border-top:1px solid #eef2f4;background:#f8fafb;');
    foot.appendChild(el('div', 'font-size:13px;font-weight:600;color:#0f2a37;', more.next || ''));
    var show = el('button', 'flex:none;cursor:pointer;color:#2563eb;font-size:12.5px;font-weight:600;' +
      'text-decoration:underline;background:none;', 'Show the Visaly panel');
    show.type = 'button';
    show.id = 'visaly-show-panel';
    show.onclick = function () {
      try { chrome.runtime.sendMessage({op: 'panel'}, function () { void chrome.runtime.lastError; }); }
      catch (e) { /* Visaly's browser is updating */ }
    };
    foot.appendChild(show);
    box.appendChild(foot);

    var close = el('button', 'position:absolute;top:10px;right:10px;width:24px;height:24px;border-radius:8px;' +
      'cursor:pointer;font-size:18px;line-height:24px;text-align:center;color:#64748b;background:none;', '×');
    close.type = 'button';
    close.setAttribute('aria-label', 'Close');
    close.onclick = function () { cardClosed = true; box.remove(); if (noteTimer) { clearInterval(noteTimer); noteTimer = null; } };
    box.appendChild(close);
    document.body.appendChild(box);
  };

  // Once for a page (Bit 22): a duplicate injection or an SPA route change
  // wakes the survival watcher from the first fill instead of filling twice
  // over the candidate's edits. A different application in the same tab
  // stops the old watcher and fills its own form.
  if (globalThis.visalyFilled && typeof globalThis.visalyFilled === 'object') {
    if (globalThis.visalyFilled.app === data.app &&
        globalThis.visalySurvival && globalThis.visalySurvival.alive) {
      globalThis.visalySurvival.wake('duplicate');
      return {again: true, surviving: true};
    }
    if (globalThis.visalySurvival) { globalThis.visalySurvival.stop('replaced'); }
  } else if (globalThis.visalyFilled) { return {again: true}; }
  var host = location.hostname;
  // No followed bypass (round-2 C1): even a form the posting led to must
  // be on the employer's site, an exact remembered host, or a known ATS
  // tenant host — never merely "wherever this tab ended up".
  var ATS_HOST = /(greenhouse\.io|lever\.co|ashbyhq\.com|workable\.com|smartrecruiters\.com|recruitee\.com|teamtailor\.com|personio\.(de|com)|bamboohr\.com|jobvite\.com|breezy\.hr|pinpointhq\.com|myworkdayjobs\.com|icims\.com|workday\.com|successfactors\.(com|eu)|taleo\.net|oraclecloud\.com|join\.com|rippling\.com|gusto\.com|factorialhr\.com|softgarden\.io|onlyfy\.jobs)$/i;
  var loopback = function (h) {
    return ['localhost', '127.0.0.1', '::1', '[::1]'].indexOf(String(h || '').toLowerCase()) >= 0;
  };
  var siteOk = !data.site || host === data.site ||
    (loopback(host) && loopback(data.site)) ||
    host.slice(-data.site.length - 1) === '.' + data.site ||
    (data.allowed_hosts || []).indexOf(host) >= 0 ||
    (data.followed && ATS_HOST.test(host));
  if (!siteOk) {
    note(['Nothing was filled in.', 'These answers are for ' + (data.company || 'another employer') +
      ', not for this page.'], 'warn');
    return {ok: false, why: 'This page is not the employer\'s form.'};
  }

  var inspectAll = __INSPECT__;
  var ledgerCheck = __LEDGER__;
  var lastLedger = null;

  // Multi-step & conditional forms (Bit 7): the step graph as the helper
  // sees it — progress the page claims, steps in order, branch answers, a
  // review sweep. Labels and dispositions only, never answers; the server
  // merges it into the fill session (steps.py is the same reading).
  var stepGraph = {steps: [], transitions: [], current: null, stale: [],
                   review: null, draft_saved: false};
  var progressOf = function () {
    var text = (document.body.innerText || '').slice(0, 4000);
    var hit = text.match(/\bstep\s+(\d{1,2})\s+(?:of|\/)\s+(\d{1,2})\b/i) ||
      text.match(/\bpage\s+(\d{1,2})\s+(?:of|\/)\s+(\d{1,2})\b/i) ||
      text.match(/\bschritt\s+(\d{1,2})\s+von\s+(\d{1,2})\b/i) ||
      text.match(/\b[ée]tape\s+(\d{1,2})\s+sur\s+(\d{1,2})\b/i) ||
      text.match(/\bstap\s+(\d{1,2})\s+van\s+(\d{1,2})\b/i);
    if (hit && +hit[1] >= 1 && +hit[1] <= +hit[2] && +hit[2] <= 30) {
      return {current: +hit[1], total: +hit[2],
              percent: Math.round(100 * hit[1] / hit[2])};
    }
    var bar = document.querySelector('[role=progressbar][aria-valuenow]');
    if (bar) {
      var now = +bar.getAttribute('aria-valuenow'),
        most = +(bar.getAttribute('aria-valuemax') || 100);
      if (most > 0 && now >= 0 && now <= most) {
        return {percent: Math.round(100 * now / most)};
      }
    }
    var pct = text.match(/\b(\d{1,3})\s*%\s*(complete|completed|done)\b/i);
    return pct ? {percent: +pct[1]} : {};
  };
  var stepTitle = function () {
    var head = document.querySelector('h1, h2');
    return head ? String(head.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 120) : '';
  };
  var isReviewStep = function (list) {
    var text = (document.body.innerText || '').slice(0, 4000);
    return /\b(review|check|confirm)\b.{0,40}\b(application|answers|details|information|submission)\b|\bapplication summary\b|\bplease review\b/i
      .test(text) && (list || []).length <= 3;
  };
  var recordStep = function (list, out, timingMs) {
    var labels = list.map(function (f) { return String(f.label || '').slice(0, 200); })
      .filter(Boolean);
    var identity = location.pathname + '|' + labels.map(key).sort().join('|');
    var dispositions = {}, branches = {};
    list.forEach(function (f) {
      var name = String(f.label || '').slice(0, 200);
      if (!name) { return; }
      dispositions[name] = out.left.indexOf(name) >= 0 || empty(f)
        ? (f.required ? 'parked-required' : 'parked') : 'filled';
      var want = answers[key(f.label)];
      if (want && ['radio', 'select', 'listbox', 'checkbox'].indexOf(f.type) >= 0 &&
          String(want).split(/\s+/).length <= 4) {
        branches[name] = String(want).slice(0, 40);
      }
    });
    var known = stepGraph.steps.filter(function (st) { return st.id === identity; })[0];
    var entry = {id: identity, url: location.href, title: stepTitle(),
      progress: progressOf(), fields: labels.slice(0, 60),
      dispositions: dispositions, branches: branches,
      review: isReviewStep(list), timing_ms: timingMs || null, visits: 1};
    if (/draft (saved|autosaved)|saved as (a )?draft|progress saved/i
        .test((document.body.innerText || '').slice(0, 4000))) {
      stepGraph.draft_saved = true;
    }
    if (!known) {
      if (stepGraph.steps.length < 40) { stepGraph.steps.push(entry); }
      known = entry;
    } else {
      var changed = Object.keys(branches).some(function (k) {
        return known.branches[k] && known.branches[k] !== branches[k];
      });
      if (changed) {  // an earlier branch answer changed: later steps are stale
        var at = stepGraph.steps.indexOf(known);
        stepGraph.steps.slice(at + 1).forEach(function (st) {
          if (stepGraph.stale.indexOf(st.id) < 0) { stepGraph.stale.push(st.id); }
        });
      }
      entry.visits = (known.visits || 1) + 1;
      Object.assign(known, entry);
      var staleAt = stepGraph.stale.indexOf(identity);
      if (staleAt >= 0) { stepGraph.stale.splice(staleAt, 1); }
    }
    if (stepGraph.current && stepGraph.current !== identity) {
      stepGraph.transitions.push([stepGraph.current, identity]);
    }
    stepGraph.current = identity;
    return known;
  };
  var progressLine = function () {
    if (stepGraph.steps.length < 2 && !progressOf().total) { return ''; }
    var current = stepGraph.steps.filter(function (st) {
      return st.id === stepGraph.current;
    })[0];
    var progress = (current && current.progress) || progressOf();
    var at = current ? stepGraph.steps.indexOf(current) + 1 : progress.current;
    var total = Math.max(progress.total || 0, stepGraph.steps.length);
    if (!at || total < 2) { return ''; }
    var line = 'Step ' + at + ' of ' + total;
    if (current && current.title) { line += ' — ' + current.title; }
    if (stepGraph.stale.length) {
      line += '; an earlier answer changed, so later steps need another check';
    }
    if (stepGraph.draft_saved) { line += '; the site saved a draft'; }
    return line;
  };
  var nextWords = function (needsYou) {
    var progress = progressOf();
    if (needsYou) {
      return 'Answer what is left for you, check everything, then press Submit yourself.';
    }
    if (progress.total && progress.current && progress.current < progress.total) {
      return 'Check this step, then press Next yourself — Visaly fills the next step by itself.';
    }
    return 'Check everything, then press Submit yourself.';
  };
  // The review sweep: what the summary shows against what Visaly filled.
  var reviewSweep = function () {
    var shown = {};
    document.querySelectorAll('dt').forEach(function (dt) {
      var dd = dt.nextElementSibling;
      if (dd && dd.tagName === 'DD') {
        shown[key(dt.innerText)] = String(dd.innerText || '').replace(/\s+/g, ' ').trim();
      }
    });
    document.querySelectorAll('tr').forEach(function (row) {
      var cells = row.querySelectorAll('th, td');
      if (cells.length >= 2 && key(cells[0].innerText)) {
        shown[key(cells[0].innerText)] =
          String(cells[1].innerText || '').replace(/\s+/g, ' ').trim();
      }
    });
    var fold = function (v) {
      return String(v || '').toLowerCase().replace(/[^0-9a-z]+/g, '');
    };
    var matched = [], mismatched = [], notShown = [];
    Object.keys(answers).forEach(function (label) {
      var want = answers[label];
      if (!String(want || '').trim()) { return; }
      var got = shown[key(label)];
      if (got === undefined) { notShown.push(label); return; }
      var digits = function (v) { return String(v).replace(/\D/g, ''); };
      var same = fold(got) === fold(want) ||
        (digits(got).length >= 7 && digits(want).length >= 7 &&
         digits(got).slice(-9) === digits(want).slice(-9));
      (same ? matched : mismatched).push(label);
    });
    stepGraph.review = {matched: matched, mismatched: mismatched,
                        not_shown: notShown, clean: !mismatched.length,
                        swept_at: new Date().toISOString()};
    return stepGraph.review;
  };
  // a box the reader marked, also inside a web component's shadow root
  var frameDoc = function (el) {  // same-site frame (a text editor); another site stays closed
    if (el.tagName !== 'IFRAME') { return null; }
    try { return el.contentDocument && el.contentDocument.body ? el.contentDocument : null; }
    catch (e) { return null; }
  };
  var deepOne = function (selector, root) {
    root = root || document;
    var hit = root.querySelector(selector);
    if (hit) { return hit; }
    var all = root.querySelectorAll('*');
    for (var i = 0; i < all.length; i += 1) {
      if (all[i].shadowRoot) { hit = deepOne(selector, all[i].shadowRoot); if (hit) { return hit; } }
      var inner = frameDoc(all[i]);
      if (inner) { hit = deepOne(selector, inner); if (hit) { return hit; } }
    }
    return null;
  };
  // the box an id names, wherever it is: a list drawn by another web component than its
  // typing box (SmartRecruiters: the city box's suggestions live in spl-autocomplete)
  var byIdDeep = function (id) {
    if (!id) { return null; }
    return document.getElementById(id) || deepOne('[id="' + String(id).replace(/["\\]/g, '') + '"]');
  };
  // a choice whose words are put in from outside its web component (its slot): the
  // component itself is the choice to read and press
  var outer = function (items) {
    var said = function (x) { return String(x.innerText || '').trim(); };  // shown words only
    return items.map(function (o) {
      // up through each component whose slot shows its words (spl-dropdown-item inside
      // spl-select-option): the first one that has them
      for (var x = o, i = 0; i < 4 && !said(x); i += 1) {
        var root = x.getRootNode && x.getRootNode();
        if (!(root instanceof ShadowRoot)) { break; }
        x = root.host;
      }
      return said(x) ? x : o;
    }).filter(function (x, i, all) { return all.indexOf(x) === i; });
  };
  var deepAll = function (selector, root, out) {
    root = root || document;
    out = out || [];
    [].push.apply(out, [].slice.call(root.querySelectorAll(selector)));
    [].slice.call(root.querySelectorAll('*')).forEach(function (el) {
      if (el.shadowRoot) { deepAll(selector, el.shadowRoot, out); }
      var inner = frameDoc(el);
      if (inner) { deepAll(selector, inner, out); }
    });
    return out;
  };
  // What the shared reader of forms sees, made fit for the forms a person fills in a browser
  // (Greenhouse's new boards): a typing box that opens a list is a list; the hidden twin a
  // list keeps for the browser's own checks is no question; tick boxes that share a name and
  // a question (pick the ones that apply) are one question with choices.
  // The words shown just above a box, as a person reads the page: for a box whose question
  // the page's structure does not give (SmartRecruiters draws a question's words inside a
  // component of their own, beside the one that holds the box). The text on the line nearest
  // above the box and overlapping it, within a few lines; never Visaly's own card, a box's
  // value, a button or a list's choices.
  var shownText = null;
  // what is drawn at points just above the box, read from the element there (also one whose
  // words a closed component draws: its own label attribute or its shown text)
  var probeAbove = function (el, box) {
    var mine = function (x) { return x === el || (x.contains && x.contains(el)); };
    for (var dy = 6; dy <= 72; dy += 6) {
      var y = box.top - dy, x = box.left + Math.min(40, box.width / 4);
      if (y < 0) { break; }
      var hits = document.elementsFromPoint(x, y);
      for (var i = 0; i < hits.length && i < 6; i += 1) {
        var hit = hits[i];
        for (var d = 0; d < 4 && hit && hit.shadowRoot; d += 1) {  // into open components
          var inner = hit.shadowRoot.elementFromPoint(x, y);
          if (!inner || inner === hit) { break; }
          hit = inner;
        }
        if (!hit || mine(hit) || hit.closest('#visaly-note, button, [role=option], [role=listbox], input, textarea, select')) { continue; }
        var r = hit.getBoundingClientRect();  // one line or two above the box, not a whole section
        if (r.height > 60 || r.bottom > box.top + 2 || r.width > Math.max(box.width * 1.6, 700)) { continue; }
        var said = String(hit.getAttribute('label') || hit.getAttribute('aria-label') || hit.innerText || hit.textContent || '')
          .replace(/\s+/g, ' ').replace(/\s*\*\s*$/, '').trim();
        if (said.length > 3 && said.length < 300 && !/^(gbp|usd|eur|search)$/i.test(said)) { return said; }
      }
    }
    return '';
  };
  var textAbove = function (el) {
    if (!shownText) {
      shownText = [];
      var roots = [document];
      deepAll('*').forEach(function (n) { if (n.shadowRoot) { roots.push(n.shadowRoot); } });
      roots.forEach(function (root) {
        var walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        for (var t = walk.nextNode(); t; t = walk.nextNode()) {
          var said = String(t.nodeValue || '').replace(/\s+/g, ' ').trim();
          var host = t.parentElement;
          if (!said || !host || host.closest('#visaly-note, button, option, [role=option], [role=listbox], script, style, noscript, [aria-hidden=true]')) { continue; }
          var range = document.createRange();
          range.selectNodeContents(t);
          var r = range.getBoundingClientRect();
          if (r.width > 0 && r.height > 0) { shownText.push({said: said, r: r}); }
        }
      });
    }
    var box = el.getBoundingClientRect();
    if (!box.width || !box.height) { return ''; }
    var near = shownText.filter(function (t) {
      return t.r.bottom <= box.top + 2 && box.top - t.r.bottom < 90 && t.r.left < box.right && t.r.right > box.left - 40;
    });
    if (!near.length) { return probeAbove(el, box); }
    var line = Math.max.apply(null, near.map(function (t) { return t.r.bottom; }));
    var words = near.filter(function (t) { return Math.abs(t.r.bottom - line) < 6; })
      .sort(function (a, b) { return a.r.left - b.r.left; }).map(function (t) { return t.said; }).join(' ');
    words = words.replace(/\s*\*\s*$/, '').trim();
    return words.length > 3 && words.length < 300 ? words : probeAbove(el, box);
  };
  // how a box with no question sits in the page, for Visaly's log (tags and the page's own
  // words only): where a form keeps its questions that Visaly does not read yet
  var traceShape = function (el) {
    var lines = [];
    for (var x = el, i = 0; x && i < 12; i += 1) {
      var root = x.getRootNode && x.getRootNode();
      var own = x.shadowRoot ? String(x.shadowRoot.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 50) : '';
      lines.push([x.tagName, String(x.className && x.className.baseVal === undefined ? x.className : '')
        .replace(/[^a-zA-Z0-9 _-]/g, '').slice(0, 30),
        x.getAttribute && x.getAttribute('role') || '', own ? 'shadow' : ''].join('~'));
      x = x.parentElement || (root instanceof ShadowRoot ? root.host : null);
    }
    var attrs = function (x) {
      // attribute names and safe shape only: never a value, placeholder,
      // aria-label or data-* content, which can carry the candidate's words
      var safe = ['type', 'role', 'name', 'id', 'class', 'autocomplete',
        'aria-required', 'required', 'disabled', 'readonly', 'maxlength'];
      return x && x.attributes ? [].slice.call(x.attributes)
        .filter(function (a) { return safe.indexOf(a.name) >= 0; })
        .map(function (a) {
          return a.name + '=' + String(a.value).replace(/[^a-zA-Z0-9 _-]/g, '')
            .slice(0, 40);
        }).join(',') : '';
    };
    var root0 = el.getRootNode && el.getRootNode();
    trace('shape-box', attrs(el).slice(0, 400));
    trace('shape-host', (root0 instanceof ShadowRoot ? root0.host.tagName + ' ' + attrs(root0.host) +
      ' | own: ' + String(root0.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 120) : 'none').slice(0, 600));
    trace('shape-above', textAbove(el) ? 'words above' : '(nothing shown above)');
    trace('shape', lines.join(' > ').slice(0, 1500));
  };
  var shapesTraced = 0;
  var inspect = function () {
    var out = [], boxes = {};
    shownText = null;
    inspectAll().forEach(function (f) {
      var el = f.id >= 0 && deepOne('[data-rc="' + f.id + '"]');
      if (!el) { out.push(f); return; }
      // no question in the page's structure (none, or only its "*" for required, as on
      // SmartRecruiters' questions): the words shown above the box
      if (!/[0-9a-z\u00c0-\u024f\u0400-\u04ff\u0600-\u06ff\u4e00-\u9fff]/i.test(String(f.label || '')) && f.type !== 'radio') {
        if (/^\s*\*\s*$/.test(String(f.label || ''))) { f.required = true; }
        var frame = el.ownerDocument !== document && el.ownerDocument.defaultView &&
          el.ownerDocument.defaultView.frameElement;
        f.label = textAbove(frame || el);  // an editor in a frame: words above the frame
        if (shapesTraced < 3 && typeof trace === 'function') { shapesTraced += 1; try { traceShape(el); } catch (e) { trace('shape-failed', String(e).slice(0, 100)); } }
      }
      if (!f.label && !f.rich && (el.tabIndex < 0 || el.getAttribute('aria-hidden') === 'true')) { return; }
      if (trap(el, f)) { el.setAttribute('data-visaly-trap', '1'); return; }  // a honeypot: never a question
      if (el.tagName === 'INPUT' && el.getAttribute('role') === 'combobox' && f.type !== 'listbox') {
        var holder = el.closest('[class*=control], [class*=container]');
        var shownValue = holder && holder.parentElement &&
          holder.parentElement.querySelector('[class*=single-value], [class*=singleValue]');
        f.type = 'listbox';
        f.label = String(f.label).replace(/\*\s*$/, '').trim();
        f.value = shownValue ? String(shownValue.innerText || '').trim() : '';
        out.push(f);
        return;
      }
      var box = f.type === 'checkbox' && /\[\]$/.test(el.name || '') && el.closest('fieldset');
      var legend = box && box.querySelector('legend');
      if (legend) {
        var group = boxes[el.name];
        if (!group) {
          group = boxes[el.name] = {id: 'g' + f.id, type: 'radio', many: true, options: [], value: '',
            label: String(legend.innerText || '').replace(/\s+/g, ' ').replace(/\*\s*$/, '').trim(),
            required: f.required || /\*\s*$/.test(legend.innerText || ''), accepts: ''};
          out.push(group);
        }
        el.setAttribute('data-rc', group.id + ':' + group.options.length);
        group.options.push(f.label);
        if (el.checked) { group.value = f.label; }
        return;
      }
      out.push(f);
    });
    // a date asked as day, month and year lists: one question, named by its box
    var parts = {};
    out.forEach(function (f) {
      var part = ['select', 'text', 'number'].indexOf(f.type) >= 0 &&
        (key(f.label).match(/^(day|month|year)$/) || [])[1];
      // (inspect runs before the helpers further down are set: the page is asked directly)
      var el = part && deepOne('[data-rc="' + f.id + '"]');
      var box = el && el.closest('fieldset, [role=group]');
      if (!box) { return; }
      var name = box.tagName === 'FIELDSET' && box.querySelector('legend') ? String(box.querySelector('legend').innerText || '').replace(/\s+/g, ' ').trim()
        : String(box.getAttribute('aria-label') || '').trim();
      if (!name) { return; }
      var date = parts[name] = parts[name] || {id: 'd' + f.id, type: 'dateparts', label: name.replace(/\*\s*$/, '').trim(),
        parts: {}, required: false, options: [], accepts: '', value: '', members: []};
      date.parts[part] = f.id;
      date.required = date.required || f.required;
      date.members.push(f);
    });
    Object.keys(parts).forEach(function (name) {
      var date = parts[name];
      if (date.parts.month === undefined || date.parts.year === undefined) { return; }
      var at = out.indexOf(date.members[0]);
      out = out.filter(function (f) { return date.members.indexOf(f) < 0; });
      date.value = date.members.every(function (f) { return f.value; }) ? 'set' : '';
      delete date.members;
      out.splice(at, 0, date);
    });
    return out;
  };
  // A box a person cannot see or reach is a trap for programs (a "honeypot"): filling it marks
  // the application as a robot's. Never filled, never listed for the candidate. Only boxes
  // typed into count, and only when nothing on the page stands for them: an upload, a tick
  // box, or a native box drawn over by the page's own control (a styled list, a component in
  // a shadow root) is hidden on purpose.
  var TRAP_WORDS = /honey ?pot|leave (this|it)? ?(field |box )?(empty|blank)|keep (this )?(field |box )?(empty|blank)|do not fill|don'?t fill|if you are (a )?human/i;
  var TRAP_NAMES = /(^|[\s_\-])(hp|url|website|website_?url|homepage|home_?page|fax)([\s_\-]|$)|^hp_|_hp$/i;
  var TRAP_TYPES = /^(text|email|tel|url|number|textarea)$/;
  var faded = function (n) {  // drawn where nobody sees it, or not at all
    var r = n.getBoundingClientRect(), s = getComputedStyle(n);
    var x = r.left + window.scrollX, wide = Math.max(innerWidth, document.documentElement.clientWidth);
    return r.width < 2 || r.height < 2 || r.right + window.scrollX <= 0 || r.bottom + window.scrollY <= 0 ||
      x > wide + 3000 || s.opacity === '0' || s.visibility === 'hidden';
  };
  var upOne = function (n) {
    var root = n.getRootNode && n.getRootNode();
    return n.parentElement || (root instanceof ShadowRoot ? root.host : null);
  };
  var boxCount = function (n) {
    return n.querySelectorAll ? n.querySelectorAll('input:not([type=hidden]), select, textarea').length : 0;
  };
  var trap = function (el, f) {
    var type = el.tagName === 'TEXTAREA' ? 'textarea' : el.tagName === 'INPUT' ? (el.type || 'text') : '';
    if (!TRAP_TYPES.test(type) || el.isContentEditable) { return false; }
    var said = [el.name, el.id, f && f.label, el.getAttribute('placeholder'), el.getAttribute('aria-label'),
      typeof el.className === 'string' ? el.className : ''].join(' ');
    if (TRAP_WORDS.test(said)) { return true; }
    // what hides it: the box itself, or a small box around it (never a whole step of the form)
    var hider = null;
    for (var n = el, i = 0; n && n !== document.body && i < 8; n = upOne(n), i += 1) {
      if (n !== el && boxCount(n) > 2) { break; }
      if (faded(n) || n.getAttribute('aria-hidden') === 'true') { hider = n; }
    }
    if (!hider) { return false; }
    if (TRAP_NAMES.test([el.name, el.id].join(' '))) { return true; }
    // something the candidate sees stands for it: its label, the component it lives in, a
    // control that names it, or a control beside it in its own small box
    var seen = function (x) { return x && x !== el && x.nodeType === 1 && !x.contains(el) && !faded(x); };
    if ([].slice.call(el.labels || []).some(function (l) { return !faded(l); })) { return false; }
    var root = el.getRootNode && el.getRootNode();
    if (root instanceof ShadowRoot && !faded(root.host)) { return false; }
    if (el.id && [].slice.call(document.querySelectorAll('[aria-controls], [aria-owns], [aria-labelledby]')).some(function (x) {
      return seen(x) && [x.getAttribute('aria-controls'), x.getAttribute('aria-owns'), x.getAttribute('aria-labelledby')]
        .join(' ').split(/\s+/).indexOf(el.id) >= 0;
    })) { return false; }
    var near = upOne(hider);
    if (near && boxCount(near) <= 2) {
      var faces = near.querySelectorAll('button, [role], [contenteditable], [tabindex]:not([tabindex="-1"]), input, select, textarea, label');
      if ([].slice.call(faces).some(seen)) { return false; }
    }
    return true;
  };
  // A page in a window the candidate is not looking at (on another desktop, minimised) has
  // its timers held back by the browser, up to a minute each: a step with dozens of short
  // waits would take half an hour. There the wait is kept by messages, which are not held back.
  var wait = function (ms) {
    if (document.visibilityState !== 'hidden') {
      return new Promise(function (resolve) { setTimeout(resolve, ms); });
    }
    var until = Date.now() + ms;
    return new Promise(function (resolve) {
      var channel = new MessageChannel();
      channel.port1.onmessage = function () {
        if (Date.now() >= until) { channel.port1.close(); resolve(); return; }
        channel.port2.postMessage(0);
      };
      channel.port2.postMessage(0);
    });
  };
  // Event-driven waiting (Bit 5): poll a condition with early exit instead of
  // sleeping a fixed time and hoping the page kept up. `until` returns as soon
  // as the page shows what is wanted; the cap is the old fixed wait, so a slow
  // page gets exactly as long as before, a fast page is not held back.
  var until = async function (check, most, step) {
    var end = Date.now() + most;
    for (;;) {
      var got;
      try { got = check(); } catch (error) { got = false; }
      if (got) { return got; }
      if (Date.now() >= end) { return false; }
      await wait(Math.min(step || 25, Math.max(1, end - Date.now())));
    }
  };
  // Wait for the page to stop changing (a redraw, an animation settling):
  // resolves after `quietMs` with no mutation, never before `least`, never
  // after `most`. Mutations of Visaly's own card do not count.
  var quiet = function (least, quietMs, most) {
    return new Promise(function (resolve) {
      var from = Date.now(), last = from, done = false;
      var finish = function () {
        if (done) { return; }
        done = true;
        try { watcher.disconnect(); } catch (error) { /* already gone */ }
        resolve();
      };
      var watcher = new MutationObserver(function (records) {
        var ours = records.every(function (r) {
          return r.target && r.target.closest && r.target.closest('#visaly-note');
        });
        if (!ours) { last = Date.now(); }
      });
      try {
        watcher.observe(document.documentElement,
          {childList: true, subtree: true, attributes: true, characterData: true});
      } catch (error) { /* no observer: the timed fallback below still runs */ }
      var tick = function () {
        var now = Date.now();
        if ((now - from >= least && now - last >= quietMs) || now - from >= most) {
          finish(); return;
        }
        setTimeout(tick, 20);
      };
      setTimeout(tick, 20);
    });
  };
  // Visaly on this computer, reached through the helper's loader
  var ask = function (path, body, seconds) {
    return new Promise(function (resolve) {
      var timer = setTimeout(function () { resolve(null); }, (seconds || 20) * 1000);
      try {
        chrome.runtime.sendMessage({op: 'call', path: path, body: body}, function (reply) {
          clearTimeout(timer);
          resolve(chrome.runtime.lastError || !reply || reply.status !== 200 ? null : reply.json);
        });
      } catch (error) { clearTimeout(timer); resolve(null); }
    });
  };
  // A question to the AI through Visaly: answered within a few seconds, or "still working",
  // and then asked again (the same questions: the same job, never a second one) every few
  // seconds, until it answers or `most` seconds have passed. No request is left waiting
  // minutes and given up on while the AI is still at work.
  // how far the helper got on this page, for Visaly's log (stage names and counts only)
  var trace = function (stage, more) {
    try { ask('/trace', {app: data.app || '', host: location.hostname, stage: stage, more: String(more == null ? '' : more)}, 5); } catch (e) { /* no log */ }
  };
  var askAI = async function (path, body, most) {
    // Poll the same job until it answers. A single lost reply (null) or one failed job
    // never ends the wait by itself: the same questions are asked again, which rejoins
    // the running job or retries a failed one. Only a helper that never answers at all
    // (several silences in a row, before any "still working") gives up early, so a dead
    // helper does not hold the form for the whole budget.
    var until = Date.now() + (most || 330) * 1000, silences = 0, failures = 0, heard = false;
    // one name for this ask: polls rejoin the same job, a later ask is a new job
    body = Object.assign({}, body, {_job: Date.now().toString(36) + Math.random().toString(36).slice(2, 10)});
    while (Date.now() < until) {
      var reply = await ask(path, body, 30);
      if (reply && reply.pending) { heard = true; silences = 0; await wait(700); continue; }
      if (reply && reply.failed) {
        failures += 1;
        if (failures > 1) { return null; }  // tried twice: park, do not loop on a broken AI
        await wait(3000);
        continue;
      }
      if (reply) { return reply; }
      silences += 1;
      if (!heard && silences >= 4) { return null; }  // the helper is not there
      await wait(1000);
    }
    return null;
  };
  var shown = function (el) {
    var box = el.getBoundingClientRect();
    return box.width > 0 && box.height > 0;
  };
  var words = function (el) { return String(el.innerText || el.value || '').replace(/\s+/g, ' ').trim(); };
  // a button that sends a form is never pressed by Visaly
  var NEVER = /submit|\bsend\b|absenden|senden|verzenden|envoyer|enviar|invia/i;
  var sends = function (el) {
    return NEVER.test(words(el)) || NEVER.test(String(el.getAttribute('aria-label') || '')) ||
      NEVER.test(String(el.getAttribute('title') || '')) ||
      (el.type === 'submit' && el.form &&
      !!el.form.querySelector('input:not([type=hidden]):not([type=submit]), textarea, select'));
  };
  // Submit-like (round-2 C4): pressing it sends or finally commits the
  // application, whatever it calls itself. "Apply now" is only an opener
  // on a posting; on a review/declaration/final page it is the send.
  var SUBMIT_LIKE = /\b(submit|send|complete|finish|confirm and (submit|send|apply)|review and (submit|send)|submit (your |the )?application|send (your |the )?application|complete (your |the )?application|finish (your |the )?application|apply now|absenden|senden|bewerbung absenden|envoyer|enviar|invia|verzenden)\b/i;
  var submitLike = function (el) {
    var said = [words(el), el.getAttribute('aria-label') || '',
      el.getAttribute('title') || '', el.value || ''].join(' ');
    return sends(el) || SUBMIT_LIKE.test(said) ||
      ((el.type === 'submit' || el.type === 'image') && !!el.form);
  };
  // Hard declarations (round-2 C3), mirrored from screening.declaration_kind:
  // a tick that legally binds the candidate is theirs alone. Only a narrow
  // privacy/AI-notice acknowledgement may be ticked, and only because the
  // server sent that answer under the candidate's own setting.
  var TALENT_POOL = /talent (pool|community|network)|future (opportunities|roles|vacancies|positions|openings)|keep (my|your|me) (details|data|information|application|cv|resume|profile)|retain (my|your) (details|data|information|application|cv|resume|profile)|job alerts?|marketing (emails?|messages?|communications?)|newsletter/i;
  var PRIVACY_NOTICE = /(privacy|data protection|datenschutz|confidentialit\w*|ai|artificial intelligence)([- ]use)? (notice|policy|statement)|(processing|collection|use) of (my|your) (personal )?data/i;
  var DECL_EXTRA = /terms( and conditions| of (use|service|employment))?|conditions of|background (check|screening|investigation)|drug (test|screening)|reference (check|checks)|truth|true and (complete|accurate)|accurate and complete|declaration|declare|certify|authori[sz]ation to|share (my|your) (data|details|information)|third part/i;
  var DECL_SAY = /\bi (confirm|declare|agree|consent|certify|acknowledge|understand|authori[sz]e|accept)\b|\bby (submitting|applying|ticking|checking)\b|\b(confirm|declare|certify) that\b|legal(ly)? (agree|confirm|declare)|\bdeclaration\b|\bsignature\b|\bsign (below|here)\b/i;
  var declarationKind = function (label) {
    var text = String(label || '').replace(/\s+/g, ' ').trim();
    if (!text) { return null; }
    if (TALENT_POOL.test(text)) { return 'talent_pool'; }
    if (PRIVACY_NOTICE.test(text) && !DECL_EXTRA.test(text)) { return 'privacy_notice'; }
    if (DECL_SAY.test(text) || DECL_EXTRA.test(text)) {
      if (/^\s*(are|do|does|did|have|has|will|would|can)\s+you\b/i.test(text) &&
          !DECL_SAY.test(text)) { return null; }
      return 'declaration';
    }
    return null;
  };
  var elLabel = function (el) {
    if (!el) { return ''; }
    var wrap = el.closest && el.closest('label');
    var lab = el.id && document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
    return String((el.labels && el.labels[0] && el.labels[0].innerText) ||
      (wrap && wrap.innerText) || (lab && lab.innerText) ||
      el.getAttribute('aria-label') || el.getAttribute('title') || '')
      .replace(/\s+/g, ' ').trim().slice(0, 300);
  };
  // Cookie banners, and only inside the banner itself: declined where the banner lets you.
  // A banner with no way to decline ("OK", "Accept") that stays over the page blocks the form
  // until it is answered: then, and only then, it is accepted.
  var DECLINE = ['reject all', 'reject', 'decline', 'decline all', 'deny', 'deny all', 'refuse all',
    'only necessary', 'necessary only', 'only essential', 'essential only',
    'use necessary cookies only', 'reject optional cookies', 'reject non-essential',
    'decline optional cookies', 'decline non-essential', 'reject all cookies', 'decline all cookies',
    'accept only essential cookies', 'accept only necessary cookies', 'accept essential cookies',
    'accept necessary cookies', 'allow necessary cookies only', 'allow essential cookies only',
    'only accept necessary cookies', 'only allow essential cookies', 'necessary cookies only',
    'essential cookies only', 'continue without accepting', 'refuse', 'refuse non-essential',
    'alle ablehnen', 'ablehnen', 'nur notwendige', 'nur notwendige cookies', 'nur essenzielle cookies',
    'nur erforderliche cookies', 'tout refuser', 'refuser', 'refuser tout', 'continuer sans accepter',
    'alles weigeren', 'weigeren', 'alleen noodzakelijke cookies', 'alleen noodzakelijk',
    'rifiuta', 'rifiuta tutti', 'rechazar', 'rechazar todo', 'rechazar todas', 'recusar', 'rejeitar',
    'vain v\u00e4ltt\u00e4m\u00e4tt\u00f6m\u00e4t', 'hylk\u00e4\u00e4 kaikki', 'hylk\u00e4\u00e4', 'endast n\u00f6dv\u00e4ndiga', 'avvisa alla', 'avvisa',
    'kun n\u00f8dvendige', 'kun n\u00f8dvendige cookies', 'afvis alle', 'afvis', 'avvis alle', 'avvis', 'bare n\u00f8dvendige'];
  var ACCEPT = ['accept', 'accept all', 'accept all cookies', 'accept cookies', 'allow all',
    'allow all cookies', 'allow cookies', 'i accept', 'agree', 'i agree', 'agree and close',
    'accept and close', 'accept & close', 'ok', 'okay', 'got it', 'i understand', 'understood',
    'alle akzeptieren', 'akzeptieren', 'zustimmen', 'alle zulassen', 'einverstanden',
    'tout accepter', 'accepter', "j'accepte", 'accepter et fermer', 'alles accepteren',
    'accepteren', 'akkoord', 'accetta', 'accetta tutti', 'accetto', 'aceptar', 'aceptar todo',
    'aceptar todas', 'aceitar', 'aceitar todos'];
  // Consent platforms by their own container fingerprints (OneTrust, CookieBot,
  // UserCentrics, Didomi, TrustArc, Sourcepoint, Quantcast, Civic, Osano, Termly,
  // Iubenda, CookieYes, Complianz, Borlabs, Axeptio, Tarteaucitron, Klaro,
  // CookieScript, ConsentManager, Funding Choices, Securiti, Ketch): Visaly's own
  // patterns from public behaviour, in step with gettoform.CMP_SELECTORS.
  var BANNER = '[id*=cookie i], [class*=cookie i], [id*=consent i], [class*=consent i], ' +
    '[aria-label*=cookie i], [aria-label*=consent i], [class*=cmp i], [id*=cmp i], ' +
    '[id*=gdpr i], [class*=gdpr i], [class*=privacy-banner i], ' +
    '[id*=onetrust i], [class*=onetrust i], [id*=optanon i], [id*=cookiebot i], ' +
    '[class*=cookiebot i], [id*=cybot i], [id*=usercentrics i], [class*=usercentrics i], ' +
    '[id*=didomi i], [class*=didomi i], [id*=trustarc i], [class*=trustarc i], ' +
    '[id*=truste i], [id*=sourcepoint i], [class*=sp_message i], [id*=sp_message i], ' +
    '[class*=qc-cmp i], [id*=quantcast i], [id*=ccc- i], [class*=ccc- i], ' +
    '[class*=osano i], [id*=osano i], [class*=termly i], [id*=iubenda i], ' +
    '[class*=cky- i], [class*=cmplz i], [id*=borlabs i], [class*=borlabs i], ' +
    '[class*=real-cookie-banner i], [id*=axeptio i], [class*=axeptio i], ' +
    '[id*=tarteaucitron i], [class*=klaro i], [id*=cookiescript i], ' +
    '[id*=cmpbox i], [class*=fc-consent i], [class*=securiti i], [id*=ketch i]';
  var CMP_MARKS = [['onetrust', /onetrust|optanon/], ['cookiebot', /cookiebot|cybot/],
    ['usercentrics', /usercentrics/], ['didomi', /didomi/], ['trustarc', /trustarc|truste/],
    ['sourcepoint', /sourcepoint|sp_message/], ['quantcast', /quantcast|qc-cmp/],
    ['civic', /civic|ccc-/], ['osano', /osano/], ['termly', /termly/],
    ['iubenda', /iubenda/], ['cookieyes', /cookieyes|cky-/], ['complianz', /complianz|cmplz/],
    ['borlabs', /borlabs/], ['axeptio', /axeptio/], ['tarteaucitron', /tarteaucitron/],
    ['klaro', /klaro/], ['cookie-script', /cookiescript/],
    ['consentmanager', /consentmanager|cmpbox/], ['funding-choices', /fc-consent/],
    ['securiti', /securiti/], ['ketch', /ketch/]];
  var consentOutcome = '', consentCmp = '';
  var cmpOf = function (el) {
    var box = closestDeep(el, BANNER);
    var said = ((box && (box.id + ' ' + box.className)) || '') + ' ' +
      (el.id || '') + ' ' + (typeof el.className === 'string' ? el.className : '');
    for (var i = 0; i < CMP_MARKS.length; i += 1) {
      if (CMP_MARKS[i][1].test(said.toLowerCase())) { return CMP_MARKS[i][0]; }
    }
    return '';
  };
  // the same wordings, and others like them, by pattern ("Reject non-essential cookies",
  // "Essential cookies only", "Continue without accepting", "Nur notwendige")
  var DECLINES = /^(reject|decline|deny|refuse|disagree)\b|\b(reject|decline|refuse|deny)\b.*\b(all|cookies|optional|non[ -]?essential|additional|tracking|marketing)\b|\b(only|just)\b.*\b(necessary|essential|required|functional)\b|\b(strictly )?(necessary|essential|required|functional)( cookies)? only$|continue without (accepting|agreeing|cookies|consent)|^(accept|allow|use) (only )?(the )?(strictly )?(necessary|essential|required|functional)( cookies)?( only)?$|ablehnen|\bnur (die )?(technisch )?(notwendige|essenzielle|erforderliche)|\brefuser\b|tout refuser|continuer sans accepter|weigeren|alleen (noodzakelijke?|functionele)|rifiuta|solo (necessari|essenziali)|rechazar|solo (necesarias|esenciales)|recusar|rejeitar|apenas (necessarios|essenciais)|hylkaa|vain valttamattomat|endast nodvandiga|avvisa|kun n[oø]dvendige|afvis|avvis|bare n[oø]dvendige/;
  // a banner's own way to its choices, where the decline often waits
  var MANAGE = /^(manage|customi[sz]e|personali[sz]e|adjust|change|more|show|view|set)?\s*(cookie |my |your )?(settings|preferences|options|choices|purposes|cookies)$|^(cookie )?(settings|preferences)$|^(manage|customi[sz]e)\b|einstellungen|anpassen|personnaliser|parametres|\bgerer\b|instellingen|aanpassen|personalizza|preferenze|configurar|personalizar|gestionar|ajustes|asetukset|installningar|indstillinger|innstillinger/;
  // once the banner's choices are open: keeping them as they are declines what is optional
  var KEEP = /^(save|confirm|accept|allow)( my| the)? (choices|selection|settings|preferences|current settings)$|^(save|confirm)( and (close|exit|continue))?$|auswahl (speichern|bestatigen)|einstellungen speichern|enregistrer|confirmer (mes|la) (choix|selection)|opslaan|keuze (opslaan|bevestigen)/;
  // up through a component's shadow root to the page around it
  var upOf = function (n) {
    var root = n.getRootNode && n.getRootNode();
    return n.parentElement || (root instanceof ShadowRoot ? root.host : null);
  };
  var closestDeep = function (el, selector) {
    for (var x = el; x; ) {
      var hit = x.closest && x.closest(selector);
      if (hit) { return hit; }
      var root = x.getRootNode && x.getRootNode();
      x = root instanceof ShadowRoot ? root.host : null;
    }
    return null;
  };
  var textOf = function (n) {
    return String(n.innerText || '') + (n.shadowRoot ? ' ' + String(n.shadowRoot.textContent || '') : '');
  };
  // in the banner: a cookie container, or within a few levels of text that talks of cookies
  // (accepting needs the word "cookie" itself: an "I agree" on a privacy step of the
  // application form is the candidate's to press)
  // A declaration/background/terms modal is never a cookie banner, however
  // it is dressed: its "I agree" is the candidate's legal act (round-2 C5).
  var BANNER_VETO = /declaration|i (confirm|declare|certify)|background (check|screening)|terms and conditions|information (provided|given) is (true|correct|accurate)|talent pool|consent to (a|the) (background|reference|drug)|criminal|convict/i;
  var bannerBox = function (el) { return closestDeep(el, BANNER); };
  var strongBanner = function (el) {
    // Strong CMP evidence only: a known consent platform's container, or a
    // container that names itself cookie/consent/gdpr/cmp AND talks about
    // cookies. An ancestor that merely mentions cookies somewhere (a
    // footer link beside a declaration modal) proves nothing.
    var box = bannerBox(el);
    if (!box) { return false; }
    var text = textOf(box);
    if (BANNER_VETO.test(text.slice(0, 3000))) { return false; }
    if (cmpOf(el)) { return /cookie|consent|datenschutz|privacy/i.test(text); }
    var named = (box.id + ' ' + (typeof box.className === 'string' ? box.className : '') +
      ' ' + (box.getAttribute('aria-label') || ''));
    return /cookie|consent|gdpr|cmp|privacy-banner/i.test(named) && /cookie/i.test(text);
  };
  var inBanner = function (el, strict) {
    var box = bannerBox(el);
    if (box && BANNER_VETO.test(textOf(box).slice(0, 3000))) { return false; }
    if (strict) { return strongBanner(el); }
    if (box && /cookie|consent|datenschutz|privacy|privacidad|confidentialit/i
        .test(textOf(box) + box.id + box.className)) { return true; }
    for (var n = upOf(el), i = 0; n && i < 6; n = upOf(n), i += 1) {
      var text = textOf(n);
      if (text.length > 3000) { return false; }
      if (BANNER_VETO.test(text)) { return false; }
      if (/cookie|consent|datenschutz|privacy|privacidad|confidentialit/i.test(text)) {
        return true;
      }
    }
    return false;
  };
  // the page's buttons, and those inside open shadow roots (some banners draw there)
  var controls = function (root, out) {
    out = out || [];
    [].push.apply(out, [].slice.call(root.querySelectorAll('button, [role=button], a, input[type=button]')));
    [].slice.call(root.querySelectorAll('*')).forEach(function (node) {
      if (node.shadowRoot) { controls(node.shadowRoot, out); }
      else if (node.tagName === 'IFRAME') {  // a banner/overlay drawn in a frame
        try {
          if (node.contentDocument && node.contentDocument.body) {
            controls(node.contentDocument, out);
          }
        } catch (error) { /* another site's frame: left alone */ }
      }
    });
    return out;
  };
  // Is this banner actually in the way? A fixed strip across the page, a modal
  // over the middle, or a page that will not scroll until it is answered. A
  // small corner notice is not blocking: an accept-only one is left alone.
  var bannerBlocks = function (el) {
    var box = closestDeep(el, BANNER) || el;
    var r = box.getBoundingClientRect();
    var style = getComputedStyle(box);
    if (box.getAttribute && (box.getAttribute('aria-modal') === 'true' ||
        box.getAttribute('role') === 'alertdialog')) { return true; }
    if (document.body && /hidden/.test(getComputedStyle(document.body).overflow) &&
        r.width > innerWidth * 0.5) { return true; }
    if ((style.position === 'fixed' || style.position === 'sticky') &&
        r.width > innerWidth * 0.6 && r.height > 16) { return true; }
    return r.width > innerWidth * 0.5 && r.height > innerHeight * 0.4 &&
      r.top < innerHeight / 2 && r.bottom > innerHeight / 2;
  };
  // Behind Manage, optional purposes often start switched on: turn every
  // optional toggle off before saving. Strictly-necessary ones (disabled, or
  // named so) are never touched.
  var OPTIONAL = /analytics|marketing|advertis|tracking|performance|functional|personal|social|targeting|statistics|preferences|third.party|partner/i;
  var NECESSARY = /strictly necessary|necessary|essential|required|always active|always on/i;
  var turnOffOptional = function () {
    var off = 0;
    deepAll('input[type=checkbox], [role=switch], [role=checkbox]').forEach(function (el) {
      if (!shown(el) || el.disabled || !strongBanner(el)) { return; }
      var on = el.checked === true || el.getAttribute('aria-checked') === 'true';
      if (!on) { return; }
      var label = nameOf(el) + ' ' + words(el.closest('label, li, div') || el);
      if (declarationKind(label)) { return; }  // never flip a declaration toggle
      if (NECESSARY.test(label) && !OPTIONAL.test(label)) { return; }
      el.click();
      off += 1;
    });
    return off;
  };
  // Declined at once where the banner lets you. A banner that shows only an accept is
  // looked at once more a moment later (a decline may still be drawing) and opened at its
  // own "Manage preferences" once, for a decline behind it; only then is it accepted.
  var declined = 0, bannerWait = false, managed = 0, bannerLeft = null;
  var declineCookies = function (last) {
    if (declined >= 3 || (bannerWait && !last)) { return; }
    var said = function (el) { return fold(nameOf(el)).replace(/[.!]+$/, ''); };
    var buttons = controls(document).filter(function (el) {
      var t = said(el);
      return t && t.length <= 60 && shown(el) && !sends(el);
    });
    var no = buttons.filter(function (el) {
      var t = said(el);
      return (DECLINE.indexOf(t) >= 0 || DECLINES.test(t)) && strongBanner(el);
    })[0] || (managed && buttons.filter(function (el) { return KEEP.test(said(el)) && inBanner(el, true); })[0]);
    if (no) {
      if (managed) { turnOffOptional(); }
      declined += 1; bannerWait = false;
      consentOutcome = 'declined'; consentCmp = cmpOf(no);
      no.click(); return;
    }
    var yes = buttons.filter(function (el) { return ACCEPT.indexOf(said(el)) >= 0 && inBanner(el, true); })[0];
    if (!yes) { bannerWait = false; bannerLeft = null; return; }
    if (yes === bannerLeft) { bannerWait = false; return; }
    var manage = managed < 3 && buttons.filter(function (el) {
      return MANAGE.test(said(el)) && inBanner(el, true) && !el.dataset.visalyManaged;
    })[0];
    if (manage) {
      manage.dataset.visalyManaged = '1';
      managed += 1;
      bannerWait = true;
      manage.click();
      quiet(0, 60, 250).then(function () { bannerWait = false; declineCookies(); });
      return;
    }
    if (!last) {  // a second look before accepting
      bannerWait = true;
      quiet(120, 60, 250).then(function () { declineCookies(true); });
      return;
    }
    bannerWait = false;
    if (!bannerBlocks(yes)) {
      // accept-only and not in the way: consent is the candidate's to give,
      // and looking again must not hold the form up
      consentOutcome = 'left-for-candidate'; consentCmp = cmpOf(yes);
      bannerLeft = yes;
      return;
    }
    declined += 1;
    consentOutcome = 'accepted-blocking'; consentCmp = cmpOf(yes);
    yes.click();
  };
  // Non-essential overlays between the candidate and the form: chat widgets,
  // newsletter/app/survey popups. Only their own close/dismiss control is
  // pressed, only inside a container that names itself as one of those, and
  // never a dialog holding a form, a sign-in, a code or a validation message.
  var OVERLAY = '[class*=newsletter i], [id*=newsletter i], [class*=popup i], [id*=popup i], ' +
    '[class*=modal i], [id*=modal i], [class*=chat-widget i], [id*=chat-widget i], ' +
    '[class*=intercom i], [id*=intercom i], [class*=drift i], [class*=crisp i], ' +
    '[class*=tawk i], [class*=zendesk i], [class*=hubspot-messages i], ' +
    '[class*=app-banner i], [class*=smartbanner i], [class*=survey i], [id*=survey i], ' +
    '[class*=feedback-widget i], [aria-label*=newsletter i], [aria-label*=chat i]';
  var OVERLAY_WORDS = /newsletter|subscribe|sign up for (our|job) alerts|job alerts|get the app|download (our|the) app|chat with us|need help|how can we help|take (our|a) survey|feedback|rate your experience|before you go|wait!|special offer/i;
  var CLOSE = /^(close|dismiss|no thanks|no, thanks|not now|maybe later|skip|continue to (site|website)|x|\u00d7|\u2715)$/i;
  var dismissed = 0;
  var dismissOverlays = function () {
    if (dismissed >= 4) { return; }
    controls(document).forEach(function (el) {
      if (dismissed >= 4 || !shown(el) || sends(el)) { return; }
      var label = fold(nameOf(el)).replace(/[.!]+$/, '');
      if (!CLOSE.test(label) && !/close|dismiss/.test(label)) { return; }
      var box = closestDeep(el, OVERLAY);
      if (!box) { return; }
      var text = textOf(box).slice(0, 1200);
      // Bit 24: password-manager and browser-autofill surfaces are never
      // interacted with — no credential UI is clicked, read or dismissed.
      if (/password manager|1password|bitwarden|lastpass|dashlane|keepass|saved (password|login|credential)|autofill|suggested (address|profile)/i
          .test(text + ' ' + box.id + ' ' + box.className)) { return; }
      if (!OVERLAY_WORDS.test(text + ' ' + box.id + ' ' + box.className)) { return; }
      // never a form, sign-in, code, consent or validation dialog in disguise
      if (box.querySelector('input[type=password], input[type=file], textarea, select') ||
          /sign in|log in|verification code|cookie|consent|required|error/i.test(text)) { return; }
      var typed = box.querySelectorAll('input:not([type=hidden])');
      if (typed.length > 1) { return; }  // one email box is a newsletter; more is a form
      dismissed += 1;
      el.click();
    });
  };
  // A posting that announces there is no form to fill: already applied,
  // closed, email-only, age gate, paywall, geo wall. Read from the main
  // posting text only, so a similar-jobs rail cannot park this job.
  var ROUTE_STOPS = [
    ['already_applied', /you (have|'ve) (already )?applied|application (already )?(submitted|received|on file)|already applied for this (job|position|role)|your application (is|was) (submitted|received)/],
    ['expired', /(job|position|vacancy|role|posting|advert|opportunity|requisition)( advert| posting)? (you are looking for |you('re| are) looking for )?(has |is |was )?(now )?(expired|closed|been filled|been removed|no longer (available|active|open|accepting|exists?))|no longer (accepting|taking) applications|applications? (are |is )?(now )?closed|(this|the) (job|vacancy|position|advert) (is )?(not|no longer) (available|found)|job not found|vacancy not found|this job has ended|posting (has )?expired/],
    ['age_gate', /confirm (that )?you are (over|at least) (18|21)|are you (over|at least) (18|21)|age verification|verify your age|you must be (18|21)/],
    ['paywall', /subscribe to (apply|continue|read|view)|subscription required|paywall|premium (members|subscribers) only|upgrade to apply/],
    ['geo_wall', /not available in your (country|region)|content (is )?not available in your location|access from your country is (blocked|restricted)/]
  ];
  var routeStop = function () {
    var main = document.querySelector('main, article, [role=main]') || document.body;
    var text = String((main && main.innerText) || '').slice(0, 6000).toLowerCase();
    for (var i = 0; i < ROUTE_STOPS.length; i += 1) {
      if (!ROUTE_STOPS[i][1].test(text)) { continue; }
      // a closed-job notice beside a real form (a similar-jobs rail, a stale
      // banner) must not decline a live application
      if (ROUTE_STOPS[i][0] === 'expired' &&
          document.querySelectorAll('input[type=file], textarea, input[type=email], input[type=tel]').length) { continue; }
      return ROUTE_STOPS[i][0];
    }
    var mailto = [].slice.call(document.querySelectorAll('a[href^="mailto:"]'))[0];
    if (mailto && /apply (by|via) e-?mail|send your (cv|resume|application) (to|by e-?mail)|e-?mail your (cv|resume|application)/.test(text)) {
      return 'email_apply';
    }
    return '';
  };
  var routeEmail = function () {
    var mailto = [].slice.call(document.querySelectorAll('a[href^="mailto:"]'))[0];
    return mailto ? String(mailto.href).slice(7).split('?')[0].toLowerCase() : '';
  };
  // What kind of page this is, before anything is filled or called filled:
  //   'form'  an application form: something to upload, or at least two of name, email, phone
  //   'gate'  a sign-up or "your email first" step (JOIN): the candidate's to answer
  //   'other' a job search box, a newsletter or a posting's own small box: never filled as the form
  var ROLE = function (f) {
    var t = key([f.label, f.auto, f.code].join(' '));
    if (f.type === 'email' || /\b(e ?mail|email address|e mail adresse)\b/.test(t) || /\bemail\b/.test(f.auto || '')) { return 'email'; }
    if (f.type === 'tel' || /\b(phone|mobile|telefon|telephone|tel)\b/.test(t)) { return 'phone'; }
    if (/\b(first|last|full|given|family|sur|vor|nach)? ?name\b|\bnom\b|\bprenom\b|\bnaam\b/.test(t) && !/\b(company|user)\b/.test(t)) { return 'name'; }
    if (/\b(search|keyword|keywords|suche|suchbegriff|zoek|zoeken|recherche|rechercher|buscar|cerca|job title or|what where)\b/.test(t)) { return 'search'; }
    return 'other';
  };
  var pageKind = function (fields) {
    var visibleTyped = fields.filter(function (f) {
      return ['text', 'email', 'tel', 'textarea', 'url', 'number'].indexOf(f.type) >= 0;
    });
    var roles = visibleTyped.map(ROLE);
    var has = function (r) { return roles.indexOf(r) >= 0; };
    var file = fields.some(function (f) { return f.type === 'file'; });
    var personal = ['name', 'email', 'phone'].filter(has).length;
    // a form drawn mostly as lists and choices (React Select, Workday) has few
    // typed boxes: its questions still make it a form, unless it is a search
    var questions = fields.filter(function (f) {
      return ['listbox', 'select', 'radio', 'checkbox', 'date', 'dateparts', 'range']
        .indexOf(f.type) >= 0;
    }).length;
    if (file || personal >= 2 || (visibleTyped.length >= 3 && !has('search')) ||
        (!has('search') && personal >= 1 && visibleTyped.length + questions >= 3) ||
        (!has('search') && questions >= 5)) { return 'form'; }
    // A sparse step of a multi-step form (Bit 7): one name box and one choice
    // is still the form when the page says "Step 1 of 3" and offers Next.
    var progress = progressOf();
    if (progress.total && progress.current &&
        (personal >= 1 || questions >= 1) && !has('search') &&
        deepAll('button, [role=button], input[type=submit]').some(function (el) {
          return /^(next|continue|save and continue|weiter|volgende|suivant)$/i
            .test(words(el));
        })) { return 'form'; }
    if (has('email') && visibleTyped.length <= 2 && !has('search')) {
      // an email box with a "continue" or "sign up" button is a step towards an account; one
      // with "subscribe" (job alerts, a newsletter) is not the application at all
      var mail = visibleTyped[roles.indexOf('email')];
      var el = mail && byIdEarly(mail.id), box = el;
      for (var i = 0; box && box.parentElement && box.parentElement !== document.documentElement && i < 5; i += 1) {
        box = box.parentElement;
      }
      var said = box ? String(box.innerText || '').toLowerCase() : '';
      if (/subscribe|newsletter|job alert|abonn|benachrichtig|alert/.test(said)) { return 'other'; }
      if (/continue|weiter|next|sign up|sign in|log in|register|create|verify|suivant|continuer|doorgaan|volgende|apply|bewerben|postuler/.test(said)) { return 'gate'; }
    }
    return 'other';
  };
  var byIdEarly = function (id) { return deepOne('[data-rc="' + id + '"]'); };
  // A robot check (a slider, "verify you are human", a blocked request): Visaly never gets
  // past one; the candidate does, and Visaly waits. A data-consent step before the form
  // (Jobvite): consent is the candidate's to give.
  var ROBOT = /verification required|verify (that )?you are (a )?human|are you a robot|i'?m not a robot|checking your browser|just a moment|press (and|&) hold|slide (right|to) |bot detection|captcha/i;
  // A site that refuses this browser outright ("Access is temporarily restricted", SmartRecruiters):
  // nothing for the candidate to complete here, and Visaly never tries to get past it
  var BLOCKED = /access (is )?(temporarily )?(restricted|denied|blocked)|you have been blocked|request (was )?blocked|(triggered|tripped) a security (action|rule|solution|check)|security service to protect itself|your ip( address)? (has been |was )?blocked|\bblocked by (the )?(website|site|firewall|security)/i;
  // Bit 20 block taxonomy, mirrored from ja/blocks.py: name the shape so
  // the next visit changes strategy instead of retrying the same way.
  var BLOCK_KINDS = [
    ['account_restricted', /account (has been |is )?(restricted|suspended|disabled|locked)|unusual activity.*account/i],
    ['firewall', BLOCKED],
    ['rate_limit', /too many requests|rate limit|please wait .* before (trying|applying) again/i],
    ['slow_down', /unusual (traffic|activity) from your (network|computer|device)|additional verification (is )?required|pardon our interruption/i]
  ];
  var blockedKind = function () {
    var text = document.title + ' ' + String((document.body && document.body.innerText) || '').slice(0, 2000);
    if (robotCheck() || document.querySelectorAll('input:not([type=hidden]), textarea').length > 2) { return ''; }
    for (var i = 0; i < BLOCK_KINDS.length; i += 1) {
      if (BLOCK_KINDS[i][1].test(text)) { return BLOCK_KINDS[i][0]; }
    }
    return '';
  };
  var blockedPage = function () { return !!blockedKind(); };
  var robotCheck = function () {
    var text = document.title + ' ' + String((document.body && document.body.innerText) || '').slice(0, 1500);
    var frame = [].slice.call(document.querySelectorAll('iframe[src]')).some(function (f) {
      var box = f.getBoundingClientRect();
      return /captcha-delivery|datadome|hcaptcha|challenges\.cloudflare|recaptcha\/api2\/bframe|geo\.captcha/i.test(f.src) &&
        box.width > 200 && box.height > 150;
    });
    return frame || (ROBOT.test(text) && document.querySelectorAll('input:not([type=hidden]), textarea').length <= 2);
  };
  var CONSENT = /data consent|consent to (the )?(processing|collection|use)|privacy consent|einwilligung|datenschutzerkl\u00e4rung zustimmen|consentement|toestemming/i;
  var consentStep = function (fields) {
    var typedNow = fields.filter(function (f) { return ['text', 'email', 'tel', 'textarea'].indexOf(f.type) >= 0; });
    return typedNow.length <= 1 && fields.length <= 4 && CONSENT.test(String((document.body && document.body.innerText) || '').slice(0, 3000));
  };
  var typed = function (fields) {
    return fields.some(function (f) {
      return ['text', 'email', 'tel', 'textarea', 'url'].indexOf(f.type) >= 0;
    });
  };
  // The employer's page may still be drawing, so look until the form is there and has
  // stopped growing. On a posting whose form opens after its own "Apply now", press that
  // (it only opens the form, nothing is sent). It is never pressed once a form is showing.
  var plainName = function (s) {
    return String(s || '').toLowerCase().replace(/[\u2018\u2019]/g, "'").replace(/\s+/g, ' ').replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, '').trim();
  };
  // the posting's own buttons, then those of the platform this page belongs to (a job board's
  // posting leads to the employer's system, which names its button differently)
  var here = location.hostname.toLowerCase();
  var names = [].concat.apply((data.start || []).slice(), (data.starts_by_site || []).filter(function (p) {
    return (p.hosts || []).some(function (h) { return here === h || here.slice(-h.length - 1) === '.' + h; });
  }).map(function (p) { return p.start || []; })).map(plainName);
  // Where a page offers to read the CV for you or to fill the form yourself, Visaly takes the
  // form: it fills it from the candidate's own answers. The CV is attached on the form.
  var MANUAL = /^(apply manually|apply manual|manual(ly)? apply|fill (in|out) (the )?(application|form)( manually| yourself)?|enter (your )?(details|information) manually|fill (in|out) manually|continue manually|apply without (a )?(resume|cv)|continue without (a )?(resume|cv)|skip( resume| cv)?( upload)?|manuell bewerben|manuell ausfüllen|ohne lebenslauf (fortfahren|bewerben)|postuler manuellement|remplir (le formulaire )?manuellement|handmatig (solliciteren|invullen)|candidatura manuale|compila manualmente|aplicar manualmente|candidatar-se manualmente)$/i;
  var SHORTCUT = /autofill|auto-fill|parse|import (from|your)|upload (your )?(resume|cv) to|with linkedin|with indeed|with xing|with seek|use my last application/i;
  // A control's name as a screen reader says it: what aria-labelledby or aria-label name,
  // else its words on screen, its value, its title
  var nameOf = function (el) {
    var by = String(el.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean).map(function (id) {
      var root = el.getRootNode && el.getRootNode().getElementById ? el.getRootNode() : document;
      var n = root.getElementById(id) || document.getElementById(id);
      return n ? String(n.innerText || n.textContent || '') : '';
    }).join(' ');
    return [by, el.getAttribute('aria-label'), el.innerText, el.tagName === 'INPUT' ? el.value : '',
      el.getAttribute('title')].map(function (t) { return String(t || '').replace(/\s+/g, ' ').trim(); })
      .filter(Boolean)[0] || '';
  };
  // every name a control goes by: its accessible name and its words on screen
  var namesOf = function (el) {
    return [nameOf(el), String(el.innerText || '').replace(/\s+/g, ' ').trim(), el.getAttribute('title') || '']
      .map(plainName).filter(function (t, i, all) { return t && all.indexOf(t) === i; });
  };
  // the other words a posting's own button is written in ("Apply for the Data Analyst role",
  // "Start application", and the languages of the boards in form-types.yaml)
  var fold = function (s) { return plainName(s).normalize('NFKD').replace(/[̀-ͯ]/g, ''); };
  var STARTS = /^(apply|apply (now|today|online|here)|apply for (this|the) (job|role|position|vacancy|opening)( online)?|apply for (the )?[^,;:]{2,80} (role|job|position|vacancy)|apply to (this|the) (job|role|position)|apply (for|to) position|(start|begin|continue)( your| an| the| my)? application|apply on (the )?(company|employer'?s?) (website|site)|i'?m interested|(jetzt |online )*bewerben|jetzt online bewerben|bewerbung (starten|beginnen)|auf diese stelle bewerben|bewerbungsformular ausfullen|ich bin interessiert|postuler( maintenant| en ligne)?|je postule|je suis interesse|solliciteer( nu)?|solliciteren|ik ben geinteresseerd|candidati( ora)?|candidatarsi|inscribete|aplicar( ahora)?|postularme|candidatar-me|hae (nyt|paikkaa)|ansok( nu)?|ans[oø]g|s[oø]k (na|n[aå]|her)|sok tjansten)$/;
  // a known ATS's own address: the link goes to the application itself
  var ATS = /(greenhouse\.io|lever\.co|ashbyhq\.com|workable\.com|smartrecruiters\.com|recruitee\.com|teamtailor\.com|personio\.(de|com)|bamboohr\.com|jobvite\.com|breezy\.hr|myworkdayjobs\.com|workday\.com|icims\.com|successfactors\.(com|eu)|sapsf\.com|taleo\.net|oraclecloud\.com|pinpointhq\.com|join\.com|rippling\.com|gusto\.com|deel\.com|hibob\.com|factorialhr\.com|kenjo\.io|softgarden\.io|prescreen\.io|dvinci\.de|rexx-systems\.com|umantis\.com|concludis\.de|onlyfy\.jobs|moinworks\.com)\b/i;
  var AWAY = /log-?in|sign-?in|sign-?up|register|share|save|bookmark|refer|alert|subscribe|mailto:|linkedin\.com|facebook\.com|twitter\.com|x\.com\/intent/i;
  // a list of other jobs beside the posting ("Similar jobs", "Recommended for you"): its
  // Apply buttons are for another job, never this one
  var SIMILAR = /similar|related|recommend|more[ _-]?jobs|other[ _-]?(jobs|roles|openings)|you (may|might) (also )?like|people also/i;
  var elsewhere = function (el) {
    for (var n = el.parentElement, i = 0; n && n !== document.body && i < 12; n = n.parentElement, i += 1) {
      var said = (n.id || '') + ' ' + (typeof n.className === 'string' ? n.className : '') + ' ' +
        (n.getAttribute('aria-label') || '');
      if (SIMILAR.test(said)) { return true; }
      var heads = [].slice.call(n.children).filter(function (c) { return /^H[1-4]$/.test(c.tagName); });
      if (heads.some(function (h) {
        return SIMILAR.test(words(h)) && (h.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING);
      })) { return true; }
    }
    return false;
  };
  var pressedEls = [];  // openers already pressed: never the same one twice
  var pressedLabels = [];
  // A review, declaration or final page: an "Apply now" here sends the
  // application. The opener is never pressed on one (round-2 C4).
  var finalPage = function () {
    var text = (document.body.innerText || '').slice(0, 6000);
    if (/\b(review|check|confirm)\b.{0,40}\b(application|answers|details|information|submission)\b|application summary|please review|review your application|final step|declaration/i
        .test(text)) { return true; }
    var progress = progressOf();
    if (progress.total && progress.current && progress.current >= progress.total) {
      return true;
    }
    return deepAll('input[type=checkbox]').some(function (el) {
      return declarationKind(elLabel(el)) === 'declaration';
    }) && deepAll('button, [role=button], input[type=submit]').some(submitLike);
  };
  var opener = function () {
    if (finalPage()) { return null; }
    var visible = controls(document).filter(function (el) {
      if (el.tagName === 'A' && !el.getAttribute('href') && el.getAttribute('role') !== 'button') { return false; }
      var box = el.getBoundingClientRect();
      return box.width > 0 && box.height > 0 && !sends(el) &&
        pressedEls.indexOf(el) < 0 &&
        pressedLabels.indexOf(nameOf(el).slice(0, 120)) < 0 &&
        !namesOf(el).some(function (t) { return SHORTCUT.test(t); });
    });
    var inDialog = function (el) { return !!el.closest('[role=dialog], dialog, [aria-modal=true]'); };
    var manual = visible.filter(function (el) { return namesOf(el).some(function (t) { return MANUAL.test(t); }); });
    if (manual.length) {
      return manual.filter(inDialog)[0] || manual[0];
    }
    var scored = [];
    visible.forEach(function (el) {
      var all = namesOf(el);
      var known = all.some(function (t) { return names.indexOf(t) >= 0; }) ||
        (guidedLabel && !submitLike(el) && !declarationKind(guidedLabel) &&
         (words(el) === guidedLabel || nameOf(el) === guidedLabel));
      var variant = !known && all.some(function (t) { return STARTS.test(fold(t)); });
      if (!known && !variant) { return; }
      var score = known ? 100 : 60, href = el.tagName === 'A' ? String(el.href || '') : '';
      if (/\/apply\b|[?&]apply\b/i.test(href)) { score += 15; }
      if (ATS.test(href)) { score += 15; }
      if (AWAY.test(href)) { score -= 80; }
      if (inDialog(el)) { score += 30; }
      if (el.closest('main, article, [role=main]')) { score += 10; }
      if (el.closest('footer, aside, [role=contentinfo], [role=complementary]')) { score -= 60; }
      // a sticky bar or mobile menu may hold the only Apply: count it down, not out
      if (el.closest('nav, [role=navigation]')) { score -= 25; }
      if (/^mailto:/i.test(href)) { score -= 300; }  // email route: parked, never pressed
      if (elsewhere(el)) { score -= 300; }
      if (score > 0) { scored.push({el: el, score: score}); }
    });
    // the best one not pressed yet; a consequential control is never
    // pressed twice, however long the page takes to draw
    scored.sort(function (x, y) { return y.score - x.score; });
    return scored.length ? scored[0].el : null;
  };
  // job boards whose form an employer's site shows in a frame
  var BOARDS = /^https:\/\/([a-z0-9-]+\.)*(greenhouse\.io|lever\.co|ashbyhq\.com|workable\.com|smartrecruiters\.com|recruitee\.com|teamtailor\.com|personio\.(de|com)|bamboohr\.com|jobvite\.com|breezy\.hr|pinpointhq\.com|myworkdayjobs\.com|icims\.com)\//i;
  var embedded = function () {
    var frame = [].slice.call(document.querySelectorAll('iframe[src]')).filter(function (el) {
      var box = el.getBoundingClientRect();
      return BOARDS.test(el.src) && box.width > 200 && box.height >= 100;  // 150: before it grows
    })[0];
    return frame ? frame.src : '';
  };
  globalThis.visalyFilled = {app: data.app || '', url: location.href, at: Date.now()};
  var started = Date.now(), seen = false, presses = 0;
  // when no known name opens the form, the AI picks one of the page's own buttons (never one
  // that sends, signs in or applies elsewhere: Visaly refuses those whatever it says)
  var guidedLabel = '', guideAsks = 0, guiding = false, tried = [], lastPress = null, openedWith = null;
  var pressable = function () {
    if (finalPage()) { return []; }
    return controls(document).filter(function (el) {
      if (el.tagName === 'A' && !el.getAttribute('href') && el.getAttribute('role') !== 'button') { return false; }
      var box = el.getBoundingClientRect(), t = nameOf(el);
      return box.width > 0 && box.height > 0 && t && t.length <= 120 && !sends(el) &&
        !submitLike(el) && !declarationKind(t) && !SHORTCUT.test(t) &&
        pressedEls.indexOf(el) < 0 && pressedLabels.indexOf(t.slice(0, 120)) < 0 &&
        !inBanner(el, false);
    });
  };
  var patience = (data.patience || 130) * 1000;  // how long to wait for the form
  var findForm = function () { return new Promise(function (resolve) {
    var tries = 0, last = -1, pressedAt = -15, asked = false;
    var timer = null, watcher = null, finished = false;
    var done = function (value) {
      if (finished) { return; }
      finished = true;
      if (timer) { clearTimeout(timer); }
      if (watcher) { watcher.disconnect(); }
      resolve(value);
    };
    var again = function (ms) {
      if (finished) { return; }
      if (timer) { clearTimeout(timer); }
      timer = setTimeout(look, ms);
    };
    try {  // a form that draws late is seen when it draws, not at the next poll
      watcher = new MutationObserver(function (records) {
        var ours = records.every(function (r) {
          return r.target && r.target.closest && r.target.closest('#visaly-note');
        });
        if (!ours && !finished) { again(60); }
      });
      watcher.observe(document.documentElement,
        {childList: true, subtree: true, attributes: true, attributeFilter: ['src']});
    } catch (error) { watcher = null; }
    var lastLook = 0;
    var look = function () {
      if (finished) { return; }
      if (tries && Date.now() - lastLook < 220) { again(220 - (Date.now() - lastLook)); return; }
      lastLook = Date.now();
      if (document.visibilityState === 'hidden' && Date.now() - started < patience) {
        again(1000);  // a page nobody can see draws slowly or not at all: wait
        return;
      }
      seen = seen || document.visibilityState !== 'hidden';
      tries += 1;
      declineCookies();
      dismissOverlays();
      var now = inspect();
      if (!(typed(now) && pageKind(now) === 'form') && tries >= 3) {
        var stop = routeStop();
        if (stop) { done('route:' + stop); return; }
      }
      if (now.some(function (f) { return f.type === 'password'; })) { done('signin'); return; }
      var kind = typed(now) ? pageKind(now) : '';
      if (kind === 'gate' && tries >= 4) { done('gate'); return; }
      if (kind !== 'form' && tries >= 3 && robotCheck()) { done('robot'); return; }
      if (kind !== 'form' && tries >= 3 && blockedPage()) { done('blocked'); return; }
      if (kind !== 'form' && tries >= 6 && now.length && consentStep(now)) { done('consent'); return; }
      if (kind === 'form') {
        // a banner that can only be accepted is answered first: it would cover the form
        if (now.length === last && !bannerWait) { openedWith = lastPress; done(now); return; }
        last = now.length;
      } else if (!kind && embedded()) {
        // the form sits in a frame from the employer's job board (Greenhouse on Databricks'
        // own site): open it as the page itself, where Visaly can fill it
        note(['Opening the application form\u2026'], 'ok');
        if (watcher) { watcher.disconnect(); }
        location.assign(embedded());
        return;
      } else {
        last = -1;
        var button = presses < (guidedLabel ? 5 : 3) && tries - pressedAt > (presses ? 5 : 14) && opener();
        if (!button && !guiding && guideAsks < 2 && data.app && tries >= 12 && tries - pressedAt > 8) {
          var offer = pressable().map(nameOf).filter(function (t, i, all) {
            return all.indexOf(t) === i && tried.indexOf(t) < 0;
          }).slice(0, 80);
          if (offer.length) {
            guiding = true;
            guideAsks += 1;
            note(['Asking the AI which button opens the application form\u2026'], 'ok');
            askAI('/guide/' + data.app, {controls: offer, title: document.title, site: location.hostname}, 200)
              .then(function (reply) {
                guiding = false;
                if (reply && reply.label) { guidedLabel = reply.label; pressedAt = -15; }
              });
          }
        }
        if (button) {
          presses += 1;
          pressedAt = tries;
          lastPress = {label: nameOf(button).slice(0, 120), ai: !!guidedLabel && nameOf(button) === guidedLabel};
          if (tried.indexOf(lastPress.label) < 0) { tried.push(lastPress.label); }
          if (pressedEls.indexOf(button) < 0) { pressedEls.push(button); }
          if (pressedLabels.indexOf(lastPress.label) < 0) {
            pressedLabels.push(lastPress.label);
          }
          note(['Opening the application form\u2026'], 'ok');
          if (button.tagName === 'A' && button.target === '_blank' && /^https?:/.test(button.href)) {
            location.assign(button.href);  // a browser blocks a new tab nobody clicked for
            return;
          }
          button.click();
        } else if (!presses && !guiding && tries >= 10 && now.some(function (f) {
          // a form that takes only a file: its upload area is on screen (a hidden one is a
          // form that has not opened yet)
          var input = f.type === 'file' && byIdEarly(f.id);
          var area = input && (input.labels && input.labels[0] || input.parentElement);
          return area && area.getBoundingClientRect().width > 0 && area.getBoundingClientRect().height > 0;
        })) {
          done(now);
          return;
        }
      }
      if (Date.now() - started > patience && !guiding) { done(null); return; }
      if (tries > 60 && !asked) {  // it did not open by itself: the candidate may open it
        asked = true;
        note(['Visaly could not open the application form by itself.',
          'Open it yourself (press the Apply button on this page) and Visaly fills it in.'], 'warn');
      }
      again(tries > 60 ? 1000 : 600);
    };
    look();
  }); };
  var fields = await findForm();
  // A sign-in first (Workday), or a step that asks for an email to make an account (JOIN): the
  // candidate answers it themselves; Visaly waits on the page and then fills the form, also
  // when the site moves to it without loading the page again.
  // What kind of gate this is, read from the page's own words here; only the kind
  // is told to Visaly, never the page text, and never anything typed into it.
  var GATE_KINDS = [
    ['session_expired', /session (has )?expired|you (have been|were) (signed|logged) out|please (sign|log) in again/i],
    ['two_factor', /two[- ]factor|\b2fa\b|authenticator|one[- ]time (code|passcode)|verification code|security code|enter the code|\botp\b/i],
    ['email_code', /check your (e-?mail|inbox)|we (have )?sent you (a|an) (code|link|e-?mail)|magic link|sign[- ]in link|verify your e-?mail/i],
    ['create_account', /create (an |your )?account|register (for|an account)|sign up (to|for|with)|new (user|candidate)\?/i],
    ['sso', /single sign[- ]on|\bsso\b|sign in with (google|microsoft|apple|linkedin)|continue with (google|microsoft|apple|linkedin)|okta|auth0|onelogin/i]
  ];
  var gateKind = function () {
    var text = document.title + ' ' + String((document.body && document.body.innerText) || '').slice(0, 3000);
    for (var i = 0; i < GATE_KINDS.length; i += 1) {
      if (GATE_KINDS[i][1].test(text)) { return GATE_KINDS[i][0]; }
    }
    return fields === 'gate' ? 'gate' : fields === 'robot' ? 'robot'
      : fields === 'consent' ? 'consent' : 'signin';
  };
  var signins = 0;
  var STOPS = {signin: 1, gate: 1, robot: 1, consent: 1};
  var gated = function () {
    var now = inspect();
    if (fields === 'robot') { return robotCheck(); }
    if (fields === 'consent') { return !(typed(now) && pageKind(now) === 'form') && consentStep(now); }
    return now.some(function (f) { return f.type === 'password'; }) || (typed(now) && pageKind(now) === 'gate');
  };
  var SAY = {
    gate: ['This site asks for your email first, to make you an account.',
      'Enter it and continue yourself: Visaly fills in the form once it opens.'],
    robot: ['This site shows a robot check.', 'Complete it yourself: Visaly fills in the form once it opens.'],
    consent: ['This site asks for your consent before the form.',
      'Give it yourself if you agree: Visaly fills in the form once it opens.'],
    signin: ['Sign in with your own account.', 'Visaly fills in the form by itself once you have, whenever that is.'],
    sso: ['Finish signing in through the other service yourself.', 'Visaly fills in the form by itself once you are back.'],
    two_factor: ['Enter the code only you can give.', 'Visaly fills in the form by itself once you are through.'],
    email_code: ['Use the code or link the site emailed you.', 'Visaly fills in the form by itself once you are through.'],
    create_account: ['Make your account on this site yourself.', 'Visaly fills in the form by itself once you are in.'],
    session_expired: ['This site signed you out. Sign in again yourself.', 'Visaly carries on filling the form by itself once you have.']
  };
  while (STOPS[fields] && signins < 12) {
    signins += 1;
    var kind = gateKind();
    note(SAY[kind] || SAY[fields], 'warn');
    await ask('/done', {app: data.app, result: {ok: false, signin: true, gate: fields === 'signin' ? false : fields, gate_kind: kind, host: location.hostname}});
    // Wait as long as the session lives (a week by default; tests set it short):
    // fast at first, then a slow poll, so signing in an hour later still resumes
    // by itself. A heartbeat keeps the session's claim and learns if it expired.
    var gateUntil = Date.now() + (data.signin_wait || 30 * 60) * 1000;
    var gateSince = Date.now(), beatAt = 0, gone = false, saidHour = false,
      saidGone = false, expired = false;
    while (Date.now() < gateUntil && gated()) {
      var waitedFor = Date.now() - gateSince;
      // wake the moment the page changes (the sign-in finishing), with the
      // slowing poll as the cap: an hour-later login still resumes by itself
      await quiet(0, 120, waitedFor < 5 * 60 * 1000 ? 1500
        : waitedFor < 30 * 60 * 1000 ? 5000 : 15000);
      if (data.app && Date.now() - beatAt > 60000) {
        beatAt = Date.now();
        var beat = await ask('/session/' + data.app, undefined, 10);
        if (beat && (beat.state === 'expired' || beat.state === 'done')) {
          expired = beat.state === 'expired'; gone = true; break;
        }
        if (beat && beat.expires_in) { gateUntil = Date.now() + beat.expires_in * 1000; }
        if (!beat && !saidGone) {  // helper/server not answering: say so, never green
          saidGone = true;
          note(['Visaly\u2019s helper is not connected.',
            'Nothing is being filled right now and nothing has been sent. ' +
            'Open Visaly on your computer; this form resumes from where it stopped.'],
            'error');
        } else if (beat && saidGone) {
          saidGone = false;
          note(SAY[kind] || SAY[fields], 'warn');
        }
        if (waitedFor > 60 * 60 * 1000 && !saidHour && !saidGone) {
          saidHour = true;  // an hour later: still waiting, no nagging, resumes itself
          note([(SAY[kind] || SAY[fields])[0],
            'Still waiting, and there is no hurry: Visaly resumes by itself ' +
            'whenever you get through, for up to a week. Nothing to tell Visaly.'],
            'warn');
        }
      }
    }
    if (gone || Date.now() >= gateUntil) {
      if (expired) {
        note(['This wait has expired.',
          'Visaly waited a week and has stopped watching this form. Your ' +
          'answers are kept: open the form from the Application desk and ' +
          'Visaly fills it in from them, with nothing re-asked.'], 'warn');
      }
      return {ok: false, signin: true, again: true, gate: fields === 'signin' ? false : fields, gate_kind: kind};
    }
    note([fields === 'signin' ? 'Signed in. Visaly is filling in the form\u2026' : 'Visaly is filling in the form\u2026'], 'ok');
    started = Date.now();
    presses = 0;
    fields = await findForm();
  }
  if (STOPS[fields]) { return {ok: false, signin: true, again: true, gate: fields === 'signin' ? false : fields, gate_kind: gateKind()}; }
  if (typeof fields === 'string' && fields.indexOf('route:') === 0) {
    var routeKind = fields.slice(6);
    var ROUTE_SAY = {
      already_applied: ['You have already applied for this job.', 'Visaly has left that application as it is.'],
      expired: ['This job has closed.', 'Visaly has declined it for you (job expired or closed), so it will not try it again.'],
      email_apply: ['This employer takes applications by email.', 'Send your CV and letter to ' + (routeEmail() || 'the address on the posting') + ' yourself.'],
      age_gate: ['This site asks you to confirm your age first.', 'Answer that yourself: Visaly fills in the form once it opens.'],
      paywall: ['This job is behind a paywall or subscription.', 'Visaly does not pay or subscribe for you.'],
      geo_wall: ['This site will not show the job from your country.', 'Visaly has left it as it is.']
    };
    globalThis.visalyFilled = false;
    note(ROUTE_SAY[routeKind] || ['Visaly could not reach the application form.'], 'warn');
    return {ok: false, route: routeKind, email: routeEmail(), host: location.hostname,
      consent: consentOutcome, cmp: consentCmp,
      why: (ROUTE_SAY[routeKind] || []).join(' ')};
  }
  if (fields === 'blocked') {
    globalThis.visalyFilled = false;
    var blockKind = blockedKind() || 'firewall';
    var BLOCK_SAY = {
      firewall: 'This site\u2019s security refused Visaly\u2019s browser. Visaly does not try to get past a block: open the job in your own browser and Visaly fills it in with you there.',
      account_restricted: 'This site has restricted your account. Visaly has stopped here so it does not make things worse.',
      rate_limit: 'This site asked Visaly to slow down. Visaly is waiting longer between visits instead of pushing.',
      slow_down: 'This site asked for an extra check or a slower pace. Visaly is spacing its visits out.'
    };
    note(['This site has stopped Visaly for now.', BLOCK_SAY[blockKind]], 'error');
    return {ok: false, blocked: true, block_kind: blockKind, host: location.hostname,
      why: BLOCK_SAY[blockKind] + ' (' + location.hostname + ')'};
  }
  if (!fields) {
    globalThis.visalyFilled = false;
    note(['Visaly could not find the application form on this page.',
      'Open the form yourself, then press "Open the form" on the Application desk again.'], 'error');
    return {ok: false, pressed: presses > 0, hidden: !seen,
      why: seen ? 'The application form did not open on the employer\'s page.'
        : 'The browser window with the form was never in front, so the page did not finish drawing.'};
  }

  // Wrong-account check (Bit 13), privacy-first: identity hints the page
  // itself shows, compared here against the candidate's own name/email.
  // The observed identity never leaves this page; only a state is kept.
  // A weak signal only ever asks in passing; a strong one parks asking,
  // with confirm for a shared/family account. SSO chooser pages excluded.
  var accountConfirmed = !!data.account_confirmed;
  var accountWeak = '';
  var accountHints = function () {
    var hints = [], push = function (text) {
      text = String(text || '').replace(/\s+/g, ' ').trim().slice(0, 160);
      if (text && hints.indexOf(text) < 0 && hints.length < 20) { hints.push(text); }
    };
    var head = document.querySelector('header, nav, [role=banner], [role=navigation]');
    if (head) {
      [].slice.call(head.querySelectorAll('a, button, [role=button], [aria-label], img[alt]'))
        .forEach(function (el) {
          var label = String(el.getAttribute && (el.getAttribute('aria-label') || el.getAttribute('title') || ''));
          var text = String(el.innerText || el.alt || '');
          if (/account|profile|signed in|sign out|log ?out/i.test(label + ' ' + text) ||
              /[\w.+-]+@[\w-]+\.[\w.]+/.test(label + ' ' + text)) { push(label || text); }
        });
      var words = String(head.innerText || '').replace(/\s+/g, ' ');
      var signed = words.match(/signed in as\s+([^|]{2,80})/i);
      if (signed) { push('signed in as ' + signed[1]); }
      (words.match(/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g) || []).forEach(push);
    }
    var body = String((document.body && document.body.innerText) || '').slice(0, 6000);
    var signedBody = body.match(/signed in as\s+([^|]{2,80})/i);
    if (signedBody) { push('signed in as ' + signedBody[1]); }
    return hints;
  };
  var assessAccount = function () {
    if (accountConfirmed) { return {state: 'confirmed', block: false}; }
    if (/(^|\.)(accounts\.google\.com|login\.microsoftonline\.com|login\.live\.com|appleid\.apple\.com|okta\.com|auth0\.com|onelogin\.com|id\.atlassian\.com)$/.test(location.hostname)) {
      return {state: 'unknown', block: false};
    }
    var want = data.identity || {};
    var wantEmail = String(want.email || '').toLowerCase().trim();
    var wantWords = key(want.name || '').split(' ').filter(function (w) { return w.length > 1; });
    var hints = accountHints();
    if (!hints.length || (!wantEmail && !wantWords.length)) {
      return {state: 'unknown', block: false};
    }
    var emails = [];
    hints.forEach(function (h) {
      (h.match(/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g) || []).forEach(function (e) {
        emails.push(e.toLowerCase());
      });
    });
    if (wantEmail && emails.indexOf(wantEmail) >= 0) { return {state: 'match', block: false}; }
    var other = emails.filter(function (e) { return e !== wantEmail; });
    var strong = other.filter(function (e) {
      return !wantWords.some(function (w) { return e.split('@')[0].indexOf(w) >= 0; });
    });
    if (wantEmail && strong.length) { return {state: 'mismatch', block: true}; }
    if (other.length) { return {state: 'weak', block: false}; }
    for (var i = 0; i < hints.length; i += 1) {
      var words = key(hints[i].replace(/signed in as|account|profile|welcome|hello/gi, ' '))
        .split(' ').filter(function (w) { return w.length > 1 && w.indexOf('@') < 0; });
      if (!words.length || !wantWords.length) { continue; }
      if (wantWords.every(function (w) { return words.indexOf(w) >= 0; })) {
        return {state: 'match', block: false};
      }
      if (words.length === 1 && words[0].length <= 3) { return {state: 'weak', block: false}; }
      if (words.length >= 2 && !wantWords.some(function (w) { return words.indexOf(w) >= 0; })) {
        return {state: 'mismatch', block: true};
      }
    }
    return {state: 'unknown', block: false};
  };
  var account = assessAccount();
  trace('account', account.state);
  if (account.state === 'weak') {
    accountWeak = 'This site shows an account that may or may not be yours: ' +
      'carry on if it is yours, Visaly has not stopped.';
  }
  if (account.block) {
    var choice = await new Promise(function (resolve) {
      var timer = setTimeout(function () { resolve('switch'); }, 10 * 60 * 1000);
      note(['This site looks signed in as someone else.',
        'Check the account on this page. If it is not yours, sign in with your ' +
        'own account and Visaly carries on. If it is a shared, family or work ' +
        'account you use, confirm and Visaly will not ask again on this site.'],
        'warn', {actions: [
          {label: 'This account is mine', primary: true, id: 'account-mine',
           fn: function () { clearTimeout(timer); resolve('mine'); }},
          {label: "I'll switch account", id: 'account-switch',
           fn: function () { clearTimeout(timer); resolve('switch'); }}],
          next: 'Nothing has been filled in yet.'});
    });
    if (choice !== 'mine') {
      await ask('/done', {app: data.app, result: {ok: false, signin: true,
        gate_kind: 'wrong_account', host: location.hostname}});
      note(['Waiting for your own account.',
        'Sign in with your own account on this site: Visaly fills in the form ' +
        'by itself once you have, whenever that is.'], 'warn');
      return {ok: false, signin: true, again: true, gate_kind: 'wrong_account',
              host: location.hostname};
    }
    accountConfirmed = true;
  }

  var answers = {};
  var writing = false;  // Visaly is writing a box itself (its insertText is trusted)
  // C1/H2: never-touch fields are never filled and never sent to the AI
  var NEVER_FIELD = /password|passphrase|pass phrase|passwort|kennwort|mot de passe|contrase\w*a|senha|wachtwoord|passcode|pass code|\bpin\b|\botp\b|\bmfa\b|one[- ]time (code|passcode|password|pin)|verification code|security code|authentication code|auth code|confirmation code|access code|login code|sign[- ]in code|two[- ]factor|multi[- ]factor|authenticator|recovery (code|key)|backup (code|key)|sms (code|verification)|(email|e mail|text message|mobile) (verification )?(code|otp|pin)|security (answer|question)|secret (answer|question)|mother s maiden|maiden name|captcha|robot check|enter the code|code (was )?(sent|emailed|texted)|codice di verifica|best\w*tigungscode|sicherheitscode|\bassessment\b|\btests?\b|\bcoding\b|work sample|case study|\bexam\b|\bquiz\b/i;
  var neverField = function (label, f) {
    var spaced = String(label || '').replace(/([a-z])([A-Z])/g, '$1 $2').replace(/[_-]+/g, ' ');
    if (NEVER_FIELD.test(spaced)) { return true; }
    if (f && (f.type === 'password' ||
        /one-time-code|current-password|new-password|passphrase|passwort|\botp\b|\bmfa\b|(verification|recovery|backup|sms|email|security)[-_ ]?(code|answer|question)/i.test(
          String(f.auto || '') + ' ' + String(f.code || '')))) { return true; }
    return false;
  };
  var learn = function (given) {
    Object.keys(given || {}).forEach(function (label) {
      if (neverField(label)) { return; }
      var value = String(given[label] == null ? '' : given[label]).trim();
      if (value) { answers[key(label)] = value; }
    });
  };
  learn(data.answers);
  var wrong = {};  // Visaly's own earlier wrong answers: cleared where the page still has them
  Object.keys(data.withdrawn || {}).forEach(function (label) { wrong[key(label)] = key(data.withdrawn[label]); });
  var files = {};
  (data.files || []).forEach(function (file) { files[file.kind] = file; });
  var byId = function (id) { return deepOne('[data-rc="' + id + '"]'); };
  var changed = function (el) {
    el.dispatchEvent(new Event('input', {bubbles: true}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
  };
  // a box took what was written when it reads the same letters and digits (a mask may add
  // spaces, brackets or dashes: "+44 (7700) 900-123")
  var holds = function (el, value) {
    var fold = function (s) { return String(s).toLowerCase().replace(/[^0-9a-z\u00c0-\u024f]/g, ''); };
    return fold(el.value) === fold(value);
  };
  // boxes the browser edits as text: typed through its own editing (as a person's keys are),
  // so a page that builds its value from what is typed (masks, React, Vue) takes it
  var TYPED = /^(text|email|tel|url|search|number|textarea)$/;
  var insert = function (el, value) {
    if (!TYPED.test(el.tagName === 'TEXTAREA' ? 'textarea' : el.type) || value === '') { return false; }
    try {
      el.select();
      return document.execCommand('insertText', false, value) && holds(el, value);
    } catch (error) { return false; }
  };
  var put = function (el, value) {
    var proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype
      : el.tagName === 'SELECT' ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    try { el.scrollIntoView({block: 'nearest'}); } catch (error) { /* Bit 21: reach the box first */ }
    el.focus();
    if (insert(el, String(value))) {
      el.dispatchEvent(new Event('change', {bubbles: true}));
    } else {  // set as the page's own framework would see a change (React reads the setter)
      Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, value);
      changed(el);
    }
    el.blur();
  };
  // a box with a length limit gets whole paragraphs (or sentences) that fit, never a cut word
  // the first figure in an answer, as a plain number ("£42,000 to £48,000" -> "42000")
  var oneNumber = function (text) {
    var m = String(text).match(/\d{1,3}(?:[,\s]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?/);
    if (!m) { return ''; }
    var n = m[0].replace(/[,\s]/g, '');
    var k = String(text).slice(m.index + m[0].length).match(/^\s*k\b/i);  // "42k"
    return k ? String(Math.round(parseFloat(n) * 1000)) : n;
  };
  var fit = function (el, value) {
    var most = el.maxLength > 0 ? el.maxLength : 0;
    value = String(value);
    if (!most || value.length <= most) { return value; }
    var cut = value.slice(0, most);
    var end = Math.max(cut.lastIndexOf('\n\n'), cut.lastIndexOf('. ') + 1);
    return (end > most / 3 ? cut.slice(0, end) : cut).trim();
  };
  // an upload that takes only pictures is for a photo, never for the CV
  // the words around an upload whose own label says only "Attach" (Greenhouse: "Resume/CV")
  // a list you type into (react-select on Greenhouse) opens only on a whole press on its box:
  // a key or a press on the frame around it is ignored
  var openTyping = function (el) {
    el.focus();
    el.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));
    el.dispatchEvent(new MouseEvent('mousedown', {bubbles: true, cancelable: true, button: 0}));
    el.dispatchEvent(new MouseEvent('mouseup', {bubbles: true, cancelable: true, button: 0}));
    el.click();
    if (el.getAttribute('aria-expanded') !== 'true') {
      el.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowDown', keyCode: 40, bubbles: true}));
    }
  };
  var typeInto = function (el, text) {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, text);
    el.dispatchEvent(new Event('input', {bubbles: true}));
  };
  // the choices of the list this box opens, not those of another list left open on the page
  var optionsOf = function (el) {
    var id = el && (el.getAttribute('aria-controls') || el.getAttribute('aria-owns'));
    var root = el && el.getRootNode && el.getRootNode().getElementById ? el.getRootNode() : document;
    var box = id && (root.getElementById(id) || byIdDeep(id));
    var inside = outer(deepAll(box
      ? '[role=option], [role=menuitemradio], [role=menuitemcheckbox], [role=menuitem]' : '[role=option]', box || root)).filter(shown);
    return inside.length || box ? inside
      : [].slice.call(document.querySelectorAll('[role=option]')).filter(shown);
  };
  // a list that fills from the employer's server as you type (Greenhouse's schools): wait
  // until its choices stop changing (and, after a search, differ from those shown before it,
  // or a second has passed: the old ones stay up while the search is on its way), or until
  // the choice wanted is there (`ready`)
  var settled = async function (el, most, before, ready) {
    var last = null, changedAt = Date.now(), from = Date.now(), end = from + most;
    while (Date.now() < end) {
      var items = optionsOf(el), now = items.map(words).join('|');
      var fresh = before === undefined || now !== before || Date.now() - from > 1000;
      if (ready && now && fresh && !/^loading/i.test(now) && ready(items)) { return items; }
      if (now !== last) { last = now; changedAt = Date.now(); }
      // choices that have stopped changing for a beat are settled; a list
      // still streaming from the server keeps resetting the beat
      if (now && fresh && !/^loading/i.test(now) && Date.now() - changedAt >= 110) { break; }
      await wait(40);
    }
    return optionsOf(el);
  };
  // what a list you type into shows as chosen (react-select keeps it beside the box)
  var shownValue = function (el) {
    if (el && el.tagName === 'BUTTON') {  // a menu button keeps its prompt beside the choice (Teamtailor)
      return words(el).replace(/^(select (an|one or more) options?|choose (an )?options?|please (select|choose)|select\.{0,3})\s*/i, '');
    }
    if (!el || el.tagName !== 'INPUT') { return el ? words(el) : ''; }
    var holder = el.closest('[class*=control], [class*=container]');
    var scope = holder && holder.parentElement;
    var chips = scope && scope.querySelectorAll(
      '[class*=multi-value], [class*=multiValue], [class*=Chip]');
    if (chips && chips.length) {
      return [].slice.call(chips).map(words).join(', ');
    }
    var v = scope && scope.querySelector('[class*=single-value], [class*=singleValue]');
    return v ? words(v) : '';
  };
  // Education lists that offer "Other" for a school or subject they do not know; their
  // search works on the distinctive words ("Education", not "University of Education").
  var EDU_OTHER = /\b(school|university|institution|college|discipline|field of study|major)\b/;
  var searchesFor = function (label, want) {
    var out = [want];
    if (EDU_OTHER.test(key(label))) {
      var core = key(want).split(' ').filter(function (w) {
        return ['university', 'college', 'institute', 'of', 'the', 'and', 'for', 'school'].indexOf(w) < 0;
      }).join(' ');
      if (core && core !== key(want)) { out.push(core); }
    }
    out.push('');  // every choice
    return out.filter(function (s, i) { return out.indexOf(s) === i; });
  };
  // The choice that answers a question without asking the AI (forms.py option_match keeps the
  // same rules and lists: change both together). In order: the same words; a synonym (Yes and
  // "Yes, I do", UK and United Kingdom, the ways of preferring not to say); a choice that
  // begins with the answer ("Yes" -> "Yes, I will require sponsorship") or that the answer
  // begins with; most words in common. A one-word answer other than yes or no is never found
  // inside a longer choice ("Male" never becomes "Female"), a choice that says the opposite
  // is never taken, and a tie is left to the AI. Returns the index in `options`, or -1.
  var SAME = [
    ['yes', 'y', 'yes i do', 'yes i am', 'yes i will', 'yes i have', 'yes i can', 'i do', 'i am', 'true'],
    ['no', 'n', 'no i do not', 'no i don t', 'no i am not', 'no i will not', 'no i won t', 'no i have not',
      'no i cannot', 'i do not', 'i don t', 'i am not', 'false'],
    ['uk', 'u k', 'united kingdom', 'great britain', 'gb'],
    ['us', 'u s', 'usa', 'u s a', 'united states', 'united states of america'],
    ['uae', 'u a e', 'united arab emirates'],
    ['prefer not to say', 'prefer not to answer', 'i prefer not to say', 'i prefer not to answer',
      'decline to self identify', 'i decline to self identify', 'i don t wish to answer',
      'i do not wish to answer', 'rather not say', 'i d rather not say', 'i would rather not say',
      'prefer not to disclose', 'decline to answer', 'i choose not to disclose']
  ];
  var PLACEHOLDER = /^(please )?(select|choose|pick)\b|^no answer$|^none selected$|^bitte (wahlen|auswahlen)$|^selectionnez|^choisissez|^selecciona|^seleziona|^kies\b/;
  var NEGATION = ['not', 'no', 'never', 'don', 'doesn', 'didn', 'won', 'wont', 'cannot', 'isn', 'aren',
    'haven', 'without', 'nicht', 'kein', 'keine', 'pas'];
  var LITTLE = ['the', 'a', 'an', 'of', 'and', 'or', 'to', 'in', 'i', 'my', 'for', 'with', 'is', 'am', 'are', 'be', 's'];
  var placeholder = function (text) {
    var raw = String(text || '').trim();
    return !key(raw) || /^(--|—)/.test(raw) || PLACEHOLDER.test(key(raw));
  };
  var sameGroup = function (k) { return SAME.filter(function (g) { return g.indexOf(k) >= 0; })[0] || null; };
  var polarity = function (k) {
    var g = sameGroup(k);
    if (g === SAME[0] || g === SAME[1]) { return g[0]; }
    var first = k.split(' ')[0];
    return first === 'yes' || first === 'y' ? 'yes' : first === 'no' || first === 'n' ? 'no' : '';
  };
  var negated = function (k) {
    return k.split(' ').some(function (t) { return NEGATION.indexOf(t) >= 0; }) || (' ' + k).indexOf(' can t') >= 0;
  };
  var agree = function (a, o) {
    var pa = polarity(a), po = polarity(o);
    return (!pa || !po || pa === po) && negated(a) === negated(o);
  };
  var bestOption = function (options, answer, label) {
    var want = key(answer);
    if (!want) { return -1; }
    var choices = (options || []).map(function (o, i) { return {i: i, k: key(o), skip: placeholder(o)}; })
      .filter(function (c) { return !c.skip; });
    var one = function (hits) {
      hits = hits.filter(function (h, n) { return hits.indexOf(h) === n; });
      return hits.length === 1 ? hits[0] : -1;
    };
    var exact = choices.filter(function (c) { return c.k === want; });
    if (exact.length > 1) { return -1; }  // H10: exact duplicates park
    if (exact.length) { return exact[0].i; }
    var group = sameGroup(want);
    var same = group ? choices.filter(function (c) { return group.indexOf(c.k) >= 0; }) : [];
    if (same.length > 1) { return -1; }
    if (same.length) { return same[0].i; }
    var variants = [want].concat(group && group !== SAME[0] && group !== SAME[1]
      ? group.filter(function (v) { return v !== want; }) : []);
    var starts = [];
    var consequential = /\b(agree|consent|confirm|declare|certify|acknowledge|accept|terms)\b/;
    var topics = /\b(sponsor\w*|visa|authori\w*|eligible|right to work|convict\w*|criminal)\b/g;
    var asked = key(label || '');
    choices.forEach(function (c) {
      // H10: a bare Yes/No never picks a long consent sentence; a factual
      // sentence about the very topic the question asks is its own yes
      if (['yes', 'no', 'y', 'n'].indexOf(want) >= 0 &&
          c.k.split(' ').length > 3 &&
          (consequential.test(c.k) ||
           (c.k.match(topics) || []).some(function (topic) {
             return asked.indexOf(topic.slice(0, 6)) < 0;
           }))) { return; }
      variants.forEach(function (v) { if (c.k.indexOf(v + ' ') === 0 && agree(want, c.k)) { starts.push(c.i); } });
    });
    if (starts.length) { return one(starts); }
    var within = choices.filter(function (c) {
      return c.k.split(' ').length <= 3 && want.indexOf(c.k + ' ') === 0 && agree(want, c.k);
    }).map(function (c) { return c.i; });
    if (within.length) { return one(within); }
    if (want.split(' ').length < 2) { return -1; }
    var content = function (k) {
      return k.split(' ').filter(function (t, n, all) { return LITTLE.indexOf(t) < 0 && all.indexOf(t) === n; });
    };
    var mine = content(want);
    if (!mine.length) { return -1; }
    var scored = [];
    choices.forEach(function (c) {
      var theirs = content(c.k);
      var common = mine.filter(function (t) { return theirs.indexOf(t) >= 0; }).length;
      if (!common || !agree(want, c.k)) { return; }
      var score = common / (mine.length + theirs.length - common);
      if (common === mine.length || score >= 0.6) { scored.push({i: c.i, score: score}); }
    });
    if (!scored.length) { return -1; }
    scored.sort(function (a, b) { return b.score - a.score; });
    return scored.length > 1 && scored[0].score === scored[1].score ? -1 : scored[0].i;
  };
  // which choice answers this question: the same words, a choice the answer starts with, the
  // same degree level, or (a short choice) the first words of a sentence answer
  var fitsFor = function (label, want) {
    var w = key(want), degree = /\bdegree\b/.test(key(label)), edu = EDU_OTHER.test(key(label));
    var fits = function (choice) {
      var k = key(choice);
      if (!k || !w) { return false; }
      if (k === w) { return true; }
      if (bestOption([choice], want, label) === 0) { return true; }
      if (degree && degreeFits(choice, want)) { return true; }
      if (edu && w.length > 5 && k.indexOf(w) >= 0) { return true; }
      return want.length > 12 && k.split(' ').length <= 3 && (w + ' ').indexOf(k + ' ') === 0 && agree(w, k);
    };
    fits.want = want; fits.label = label;  // choose() takes the best of the choices shown (bestOption) first
    return fits;
  };
  // Picks a choice in a list you type into or press open: each search in turn, the choice
  // that fits, and "Other" (when the list offers it and other is set) once nothing fits.
  // the choices a list or a type-and-pick box showed: offered to the AI when none fitted
  var seenIn = function (el, items) {
    var had = el.__visalySeen || [];
    items.forEach(function (o) { var t = words(o).slice(0, 200); if (t && had.indexOf(t) < 0) { had.push(t); } });
    el.__visalySeen = had.slice(0, 80);
  };
  var choose = async function (el, searches, fits, other) {
    var typing = el.tagName === 'INPUT';
    var tries = typing ? searches.concat(other ? ['Other'] : []) : [''];
    var offered = false;  // whether the box ever showed a choice
    for (var i = 0; i < tries.length; i += 1) {
      var before;
      if (typing) {
        // a press on a list that is already open closes it, and a closed list does not search
        if (el.getAttribute('aria-expanded') !== 'true') { openTyping(el); } else { el.focus(); }
        await until(function () { return optionsOf(el).length; }, 120);
        before = optionsOf(el).map(words).join('|');
        typeInto(el, tries[i]);
      } else if (el.getAttribute('aria-expanded') !== 'true') { el.click(); }
      var choices = await settled(el, typing && tries[i] ? 3000 : 1200, before, function (items) {
        var said = items.map(words);
        return (fits.want !== undefined && bestOption(said, fits.want, fits.label) >= 0) || said.some(fits);
      });
      seenIn(el, choices);
      if (choices.length) { offered = true; }
      if (!choices.some(function (o) { return fits(words(o)) || (fits.want !== undefined && bestOption([words(o)], fits.want, fits.label) >= 0); })) {
        trace('pick-none', 'no choice fitted | ' + choices.length + ' choices');
      }
      var best = fits.want === undefined ? -1 : bestOption(choices.map(words), fits.want, fits.label);
      var pick = best >= 0 ? choices[best] : choices.filter(function (o) { return fits(words(o)); })[0];
      if (!pick && choices.length) {
        // a virtualised list renders only a window of its choices: scroll it
        // through, reading each window, until the choice wanted is drawn
        var scroller = choices[0].parentElement;
        while (scroller && !(scroller.scrollHeight > scroller.clientHeight + 4 &&
               /auto|scroll/.test(getComputedStyle(scroller).overflowY))) {
          scroller = scroller.parentElement;
        }
        for (var step = 0; scroller && step < 40 && !pick; step += 1) {
          var beforeTop = scroller.scrollTop;
          scroller.scrollTop = beforeTop + Math.max(60, scroller.clientHeight - 24);
          scroller.dispatchEvent(new Event('scroll', {bubbles: true}));
          await quiet(0, 35, 90);  // the next window draws, or the cap passes
          choices = optionsOf(el);
          seenIn(el, choices);
          best = fits.want === undefined ? -1 : bestOption(choices.map(words), fits.want, fits.label);
          pick = best >= 0 ? choices[best]
            : choices.filter(function (o) { return fits(words(o)); })[0];
          if (scroller.scrollTop === beforeTop) { break; }
        }
      }
      if (!pick && other && (!typing || i === tries.length - 1)) {
        pick = choices.filter(function (o) { return /^other\b/.test(key(words(o))); })[0];
      }
      if (pick) {
        var said = words(pick), at = choices.indexOf(pick);
        var holding = function () {
          var now = key(shownValue(el) || (typing ? el.value : words(el)));
          return !!now && (now === key(said) || fits(now) || now.indexOf(key(said)) >= 0);
        };
        pick.click();
        await until(holding, 150);
        // a choice drawn inside a component (SmartRecruiters' spl lists) may take only a
        // pointer's press on the words themselves, or the keys a person uses
        if (typing && !holding()) {
          var inner = pick;
          for (var d = 0; d < 4 && inner.shadowRoot && inner.shadowRoot.firstElementChild; d += 1) { inner = inner.shadowRoot.firstElementChild; }
          [inner, pick].forEach(function (x) {
            ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'].forEach(function (type) {
              x.dispatchEvent(new (type.indexOf('pointer') === 0 ? PointerEvent : MouseEvent)(type, {bubbles: true, composed: true, cancelable: true, button: 0}));
            });
          });
          await until(holding, 200);
        }
        if (typing && !holding() && at >= 0) {
          el.focus();
          for (var k2 = 0; k2 <= at; k2 += 1) {
            el.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowDown', keyCode: 40, bubbles: true, composed: true}));
            await wait(12);  // key repeats need a beat each; no state to watch
          }
          el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', keyCode: 13, bubbles: true, composed: true}));
          await until(holding, 200);
        }
        trace('pick', [choices.length + ' choices', 'picked'].join(' | '));
        return true;
      }
      if (!typing) { break; }
    }
    // a box that calls itself a list but never shows a choice, whatever is typed
    // (SmartRecruiters marks its plain boxes, "current salary", as lists): a text box, so the
    // answer is written and kept
    if (typing && !offered && searches[0] && !el.getAttribute('aria-controls') && !el.getAttribute('aria-owns')) {
      el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', keyCode: 27, bubbles: true}));
      if (!insert(el, searches[0])) { put(el, searches[0]); }
      changed(el);
      el.blur();
      return holds(el, searches[0]);
    }
    if (typing) { typeInto(el, ''); }  // what was typed goes again
    el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', keyCode: 27, bubbles: true}));
    el.blur();
    return false;
  };
  // a tick box or radio button drawn over a hidden one (Workable): when a press on the
  // hidden one does not hold, press what the candidate sees
  var isOn = function (el) {
    if (!el) { return false; }
    if (el.tagName === 'INPUT') { return el.checked; }
    return el.getAttribute('aria-checked') === 'true' || el.getAttribute('aria-pressed') === 'true';
  };
  // A readonly date box with a calendar button (MUI, Ant, PrimeReact): open
  // the calendar, walk its months to the answer's, press the day. Only the
  // day press sets the page's own state; writing the box would not.
  var pickDate = async function (el, want) {
    var d = dateOf(want);
    if (!d) { return false; }
    var opener = null;
    for (var box = el.parentElement, up = 0; box && up < 4 && !opener; up += 1) {
      opener = [].slice.call(box.querySelectorAll('button')).filter(function (b) {
        return /calendar|choose date|open.*date|date.*picker/i
          .test(b.getAttribute('aria-label') || '') ||
          b.getAttribute('aria-haspopup') === 'dialog';
      })[0];
      box = box.parentElement;
    }
    if (!opener) { return false; }
    opener.click();
    await until(function () {
      return deepAll('[role=dialog], [role=grid], [class*=calendar i], [class*=datepicker i]')
        .filter(shown).length;
    }, 250);
    for (var hop = 0; hop < 36; hop += 1) {
      var panels = deepAll('[role=dialog], [role=grid], [class*=calendar i], [class*=datepicker i]')
        .filter(shown);
      var panel = panels[panels.length - 1];
      if (!panel) { break; }
      var head = String(panel.getAttribute('aria-label') || panel.innerText || '');
      var said = head.match(new RegExp('(' + MONTHS.join('|') + ')[a-z]*\\s+(\\d{4})', 'i'));
      var grid = panel.querySelector('[role=grid]') || panel;
      var gridSaid = String(grid.getAttribute('aria-label') || '')
        .match(new RegExp('(' + MONTHS.join('|') + ')[a-z]*\\s+(\\d{4})', 'i'));
      said = gridSaid || said;
      if (said) {
        var at = MONTHS.indexOf(said[1].toLowerCase().slice(0, 3)) + 1;
        var diff = (d.year - (+said[2])) * 12 + (d.month - at);
        if (diff !== 0) {
          var nav = [].slice.call(panel.querySelectorAll('button')).filter(function (b) {
            return (diff > 0 ? /next/i : /prev/i)
              .test(b.getAttribute('aria-label') || b.textContent || '');
          })[0];
          if (!nav) { break; }
          nav.click();
          await quiet(0, 35, 90);
          continue;
        }
      }
      var days = [].slice.call(panel.querySelectorAll(
        'button, [role=gridcell], [role=button], td')).filter(function (b) {
        return shown(b) && !b.disabled && b.getAttribute('aria-disabled') !== 'true';
      });
      var day = days.filter(function (b) {
        var label = b.getAttribute('aria-label') || '';
        return new RegExp('^' + d.day + '\\s+' + MONTHS[d.month - 1], 'i').test(label) ||
          new RegExp(MONTHS[d.month - 1] + '[a-z]*\\s+' + d.day + '\\b', 'i').test(label);
      })[0] || days.filter(function (b) {
        return words(b) === String(d.day) &&
          !/outside|other-month|disabled/i.test(String(b.className || ''));
      })[0];
      if (!day) { break; }
      day.click();
      await until(function () { return !!el.value; }, 180);
      return !!el.value;
    }
    el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
    return false;
  };
  // A phone box with its own country-code menu (intl-tel-input): the menu
  // holds the +code as state beside the number, so the code is chosen there
  // and only the national part is typed. Returns what to type.
  var callingCode = async function (el, want) {
    var m = String(want || '').match(/^\+(\d{1,4})[\s\-.]?(.*)$/);
    if (!m) { return want; }
    var button = null;
    for (var box = el.parentElement, up = 0; box && up < 4 && !button; up += 1) {
      button = [].slice.call(box.querySelectorAll('button')).filter(function (b) {
        return /country code|calling code|dial/i.test(b.getAttribute('aria-label') || '');
      })[0];
      box = box.parentElement;
    }
    if (!button) { return want; }
    var national = m[2].replace(/^[\s\-.]+/, '');
    if ((button.getAttribute('aria-label') || '').indexOf('+' + m[1]) >= 0 ||
        words(button) === '+' + m[1]) { return national; }
    button.click();
    await until(function () {
      return deepAll('[role=option], [role=menuitem]').filter(shown).length;
    }, 200);
    var options = deepAll('[role=option], [role=menuitem]').filter(shown);
    var hit = options.filter(function (o) {
      return words(o).indexOf('+' + m[1]) >= 0;
    })[0];
    if (!hit) {
      var search = deepAll('input').filter(function (i) {
        return shown(i) && i !== el &&
          /search|country/i.test((i.getAttribute('aria-label') || '') + ' ' +
            (i.getAttribute('placeholder') || ''));
      })[0];
      if (search) {
        typeInto(search, '+' + m[1]);
        await until(function () {
          return deepAll('[role=option], [role=menuitem]').filter(shown)
            .some(function (o) { return words(o).indexOf('+' + m[1]) >= 0; });
        }, 250);
        options = deepAll('[role=option], [role=menuitem]').filter(shown);
        hit = options.filter(function (o) {
          return words(o).indexOf('+' + m[1]) >= 0;
        })[0];
      }
    }
    if (!hit) {
      el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
      return want;
    }
    hit.click();
    await until(function () {
      return (button.getAttribute('aria-label') || '').indexOf('+' + m[1]) >= 0 ||
        words(button) === '+' + m[1];
    }, 150);
    return national;
  };
  var visalyTicked = new WeakSet();  // ticks Visaly itself made, for truthful reporting
  var tick = async function (el) {
    // A declaration/talent-pool tick is the candidate's alone, whatever
    // answer arrived: refuse here, at the last inch (round-2 C3). A narrow
    // privacy-notice tick may proceed (the server sent it under the
    // candidate's own accept-privacy setting).
    var kind = declarationKind(elLabel(el));
    if (kind === 'declaration' || kind === 'talent_pool') { return false; }
    if (!isOn(el)) { visalyTicked.add(el); el.click(); }
    await until(function () { return isOn(el); }, 600);  // the page redraws it
    if (!isOn(el) && el.tagName === 'INPUT') {
      var face = el.closest('[role=checkbox], [role=radio]') || (el.labels && el.labels[0]);
      if (face) { visalyTicked.add(el); face.click(); }
      await until(function () { return isOn(el); }, 600);
    }
    return isOn(el);
  };
  // A date: from Visaly's 2027-03-01 (or 1 March 2027, 01/03/2027) to its parts
  var MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
  var dateOf = function (text) {
    var s = String(text || '').trim(), m;
    if ((m = s.match(/^(\d{4})-(\d{1,2})(?:-(\d{1,2}))?/))) { return {year: +m[1], month: +m[2], day: +(m[3] || 1)}; }
    if ((m = s.match(/^(\d{1,2})[\/.\-](\d{1,2})[\/.\-](\d{4})$/))) { return {year: +m[3], month: +m[2], day: +m[1]}; }
    var month = MONTHS.map(function (name, i) { return new RegExp('\\b' + name, 'i').test(s) ? i + 1 : 0; }).filter(Boolean)[0];
    var year = s.match(/\b(19|20)\d{2}\b/), day = s.replace(year ? year[0] : '', '').match(/\b(\d{1,2})\b/);
    return month && year ? {year: +year[0], month: month, day: day ? +day[1] : 1} : null;
  };
  // a date typed in the shape the box asks for ("DD/MM/YYYY", "MM-DD-YYYY")
  var shaped = function (want, hint) {
    var d = dateOf(want), shape = String(hint || '').match(/\b(DD|MM|YYYY)([\/.\-])(DD|MM|YYYY)\2(DD|MM|YYYY)\b/i);
    if (!d || !shape) { return want; }
    var pad = function (v) { return ('0' + v).slice(-2); };
    return [shape[1], shape[3], shape[4]].map(function (part) {
      part = part.toUpperCase();
      return part === 'YYYY' ? String(d.year) : part === 'MM' ? pad(d.month) : pad(d.day);
    }).join(shape[2]);
  };
  // the choice of a day, month or year list that is this number
  var partOption = function (sel, part, n) {
    return [].slice.call(sel.options).filter(function (o) {
      if (o.value === '' && !/\d/.test(o.text)) { return false; }
      if (parseInt(o.value, 10) === n || parseInt(o.text, 10) === n) { return true; }
      return part === 'month' && key(o.text).indexOf(MONTHS[n - 1]) === 0;
    })[0];
  };
  // text in a rich text editor, as typing would put it there
  var write = function (el, text) {
    try { el.scrollIntoView({block: 'nearest'}); } catch (error) { /* Bit 21 */ }
    el.focus();
    var doc = el.ownerDocument || document;  // an editor in a frame has its own document
    var range = doc.createRange();
    range.selectNodeContents(el);
    var sel = (doc.defaultView || window).getSelection();
    sel.removeAllRanges(); sel.addRange(range);
    doc.execCommand('insertText', false, text);
    if (words(el) !== String(text).replace(/\s+/g, ' ').trim()) {
      el.innerText = text;
      el.dispatchEvent(new InputEvent('input', {bubbles: true, inputType: 'insertText', data: text}));
    }
    el.blur();
  };
  var around = function (el) {
    var box = el && el.closest('[role=group], fieldset, .field, .file-upload');
    return box ? String(box.innerText || '').slice(0, 80) : '';
  };
  // what the page's own components call an upload, up through the web components around it
  // (SmartRecruiters: spl-dropzone data-test="resume-upload" inside oc-resume-upload)
  var marked = function (el) {
    var out = [];
    for (var x = el, i = 0; x && i < 8; i += 1) {
      if (x.getAttribute) {
        out.push(x.getAttribute('data-test') || '', x.getAttribute('data-testid') || '', x.id || '',
          x.tagName.indexOf('-') > 0 ? x.tagName.toLowerCase() : '');
      }
      var root = x.getRootNode && x.getRootNode();
      x = x.parentElement || (root instanceof ShadowRoot ? root.host : null);
    }
    return out.join(' ').replace(/[-_]/g, ' ');
  };
  // an upload that reads the CV to fill the form for you: Visaly fills the form itself, and
  // a CV put there would write the page's own guesses over its answers
  var READER = /apply with (resume|cv)|autofill|auto fill|parse|resume parser|import (resume|cv)/i;
  // the characters a box's own message says it refuses, read up through its components
  var BANNED = /(?:cannot|can't|can not|must not|may not|should not|is not allowed to) (?:contain|include|use)(?: the)?(?: following)?(?: special)? characters?\s*[:\-]?\s*([^\n]{1,40})/i;
  var bannedIn = function (el) {
    for (var x = el, i = 0; x && i < 6; i += 1) {
      var said = String(x.innerText || '') + ' ' + (x.shadowRoot ? String(x.shadowRoot.textContent || '') : '');
      if (x !== el && x.querySelectorAll && x.querySelectorAll('input, textarea, select').length > 1) { break; }
      var m = said.match(BANNED);
      if (m) {
        return m[1].split(/[\s,]+/).filter(function (t) { return t && t.length <= 3 && !/^[a-z0-9]+$/i.test(t); })
          .map(function (t) { return t.replace(/^["'\u201c\u2018]|["'\u201d\u2019]$/g, '') || t; });
      }
      var root = x.getRootNode && x.getRootNode();
      x = x.parentElement || (root instanceof ShadowRoot ? root.host : null);
    }
    return [];
  };
  // The error a page shows under one box once it has an answer ("This field cannot contain
  // ;", "Must be under 500 characters"), read up through its components; '' when none
  var ERRORISH = '[role=alert], [aria-live=assertive], [class*=error i], [class*=invalid i], [class*=danger i]';
  var errorOf = function (el, label) {
    var said = function (n) { return String(n.innerText || n.textContent || '').replace(/\s+/g, ' ').trim(); };
    var fits = function (t) { return t && t.length < 300 && key(t) !== key(label) && /[a-z]{3}/i.test(t); };
    if (el.getAttribute('aria-invalid') === 'true') {
      var ids = String(el.getAttribute('aria-errormessage') || el.getAttribute('aria-describedby') || '').split(/\s+/);
      for (var d = 0; d < ids.length; d += 1) {
        var note = ids[d] && byIdDeep(ids[d]);
        if (note && fits(said(note))) { return said(note).slice(0, 300); }
      }
    }
    for (var x = el, i = 0; x && i < 6; i += 1) {
      if (x !== el && x.querySelectorAll && x.querySelectorAll('input, textarea, select').length > 1) { break; }
      var places = [x !== el && x.querySelectorAll ? x : null, x.shadowRoot].filter(Boolean);
      for (var p = 0; p < places.length; p += 1) {
        var hits = [].slice.call(places[p].querySelectorAll(ERRORISH)).filter(function (n) {
          return !n.contains(el) && shown(n) && fits(said(n)) && !n.querySelector('input, textarea, select');
        });
        if (hits.length) { return said(hits[hits.length - 1]).slice(0, 300); }
      }
      var root = x.getRootNode && x.getRootNode();
      x = x.parentElement || (root instanceof ShadowRoot ? root.host : null);
    }
    return '';
  };
  var pictures = function (el) {
    var accept = String((el && el.getAttribute('accept')) || '').toLowerCase();
    return !!accept && !/pdf|doc|rtf|odt|text|application|\*\/\*/.test(accept);
  };
  var handled = {};  // questions already filled or left: never touched again
  // Survival (Bit 22): which element each handled question lived in, and the
  // candidate's own words where they changed a box. If the page replaces
  // its boxes (an SPA step, a redraw), an empty replacement is refilled
  // with the candidate's words first, never over an edit they kept, and
  // never after they deliberately cleared the box.
  var handledEls = {}, candidateWords = {}, fieldByEl = new WeakMap();
  var editPending = {}, editTimer = null;
  var rememberCandidate = function (label, value, markName) {
    if (!label || neverField(label) || declarationKind(label)) { return; }
    value = String(value == null ? '' : value).slice(0, 8000);
    if (markName) { candidateWords[markName] = value; }
    if (value.trim()) { answers[key(label)] = value; } else { delete answers[key(label)]; }
    editPending[String(label).slice(0, 300)] = value;
    if (editTimer) { clearTimeout(editTimer); }
    editTimer = setTimeout(function () {
      editTimer = null;
      var typed = editPending; editPending = {};
      if (data.app && Object.keys(typed).length) {
        ask('/typed', {app: data.app, typed: typed, kinds: {}});
      }
    }, 900);  // debounced: kept with the application, so a crash loses no edit
  };
  var candidateValueOf = function (el) {
    if (!el) { return ''; }
    if (el.tagName === 'SELECT') {
      var on = el.selectedOptions && el.selectedOptions[0];
      return on ? String(on.text || '').trim() : '';
    }
    if (el.type === 'radio' || el.type === 'checkbox') {
      if (!el.checked) { return ''; }
      return String((el.labels && el.labels[0] && el.labels[0].innerText) ||
        el.getAttribute('aria-label') || el.value || '').trim();
    }
    if (el.isContentEditable) { return String(el.innerText || '').trim(); }
    return String(el.value || '');
  };
  var onCandidateEdit = function (event) {
    if (!event.isTrusted || writing) { return; }  // Visaly's own writes are not the candidate's
    var info = event.target && fieldByEl.get(event.target);
    if (!info || info.type === 'dateparts' || info.type === 'listbox') { return; }
    if (info.many && event.target.type === 'checkbox') {
      // every ticked choice together, never just the last one touched
      var group = [].slice.call(document.querySelectorAll(
        'input[type=checkbox][name="' + String(event.target.name || '').replace(/"/g, '') + '"]:checked'));
      rememberCandidate(info.label, group.map(candidateValueOf).filter(Boolean).join('; '),
        info.mark);
      return;
    }
    rememberCandidate(info.label, candidateValueOf(event.target), info.mark);
  };
  document.addEventListener('input', onCandidateEdit, true);
  document.addEventListener('change', onCandidateEdit, true);
  // Bit 24: a paste is the candidate's own answer. Remember it once it
  // lands (the paste event fires before the value changes); later rounds
  // refill the candidate's words, never over them. Visaly never writes
  // the clipboard itself: copying a summary is the candidate's action.
  var onCandidatePaste = function (event) {
    if (!event.isTrusted || !event.target) { return; }
    var target = event.target;
    setTimeout(function () {
      onCandidateEdit({isTrusted: true, target: target});
    }, 0);
  };
  document.addEventListener('paste', onCandidatePaste, true);
  // a question by its words, its kind and its place among questions with the same words
  var marks = function (list) {
    var count = {};
    list.forEach(function (f) {
      var base = f.type + ':' + key(f.label || f.type) + ':' + (f.accepts || '');
      count[base] = (count[base] || 0) + 1;
      f.mark = base + '#' + count[base];
    });
    return list;
  };
  var mark = function (f) { return f.mark; };
  // Is a question still unanswered on the page (after Visaly and the page had their say)?
  var empty = function (f) {
    if (f.type === 'radio') {
      return !(f.options || []).some(function (o, i) { return isOn(byId(f.id + ':' + i)); });
    }
    if (f.type === 'dateparts') {
      return ['day', 'month', 'year'].some(function (p) { var s = f.parts[p] !== undefined && byId(f.parts[p]); return s && !s.value; });
    }
    var el = byId(f.id);
    if (el && f.rich) { return !words(el); }
    if (!el) { return false; }
    if (f.type === 'checkbox') { return !el.checked; }
    if (el.tagName === 'SELECT') {  // a list on its prompt ("-- No answer --", value or not) is empty
      var on = el.selectedOptions && el.selectedOptions[0];
      return !on || on.value === '' || /no_?selection|^null$|^none$/i.test(on.value) ||
        /^(--|—|-\s|select\b|choose\b|please (select|choose)|no answer\b|bitte (wählen|auswählen)|sélectionnez|choisissez|kies\b|selecciona|seleziona)/i.test(words(on));
    }
    if (f.type === 'listbox') {  // a list showing only its prompt ("Select...") is empty
      // (a box that called itself a list but took typed words, SmartRecruiters: its value)
      var shownNow = shownValue(el) || (el.tagName === 'INPUT' ? String(el.value || '').trim() : '');
      return !shownNow || /^(select|choose|please (select|choose)|-+)\b/i.test(shownNow);
    }
    return !String(el.value || '').trim();
  };
  // What the form says around a question, for the AI: its help text and the part of the form
  // it sits in ("Education", "Work authorisation").
  var context = function (f) {
    var el = byId(f.type === 'radio' ? f.id + ':0' : f.id), out = {};
    if (!el) { return out; }
    var hint = (el.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean)
      .map(function (id) {
        var root = el.getRootNode && el.getRootNode().getElementById ? el.getRootNode() : document;
        var d = root.getElementById(id) || document.getElementById(id); return d ? words(d) : '';
      })
      .filter(function (t) { return t && key(t) !== key(f.label); }).join(' ');
    var box = el.parentElement;
    for (var i = 0; !hint && i < 4 && box; i += 1, box = box.parentElement) {
      if (box.querySelectorAll('input:not([type=hidden]):not([type=radio]), select, textarea').length > 1) { break; }
      var help = box.querySelector('[class*=hint i], [class*=help i], [class*=description i]');
      if (help && !help.contains(el) && words(help) && key(words(help)) !== key(f.label)) { hint = words(help); }
    }
    if (hint) { out.hint = hint.slice(0, 300); }
    for (var p = el.parentElement, j = 0; p && j < 10; p = p.parentElement, j += 1) {
      var heads = [].slice.call(p.querySelectorAll('h1, h2, h3, h4, legend')).filter(function (h) {
        return !h.contains(el) && (h.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING) &&
          key(words(h)) !== key(f.label);
      });
      if (heads.length) { out.section = words(heads[heads.length - 1]).slice(0, 120); break; }
    }
    if (el.maxLength > 0) { out.max_chars = el.maxLength; }
    if (f.tried) { out.tried = f.tried; }
    if (f.error) { out.error = f.error; }
    return out;
  };
  // Questions still empty once everything Visaly knew was filled go to Visaly in one request:
  // the answer bank (also the same question in other words), the candidate's standing answers
  // and rules, then the AI for what is left. Every answer is kept, so the AI is asked a
  // question once. It returns the reply, or null when Visaly did not answer in time.
  var more = async function (list, best) {
    var need = list.filter(function (f) {
      return f.type !== 'file' && f.type !== 'password' && !neverField(f.label, f) &&
        declarationKind(f.label) !== 'declaration' &&
        declarationKind(f.label) !== 'talent_pool' &&
        key(f.label) && empty(f) &&
        !(f.named && !f.required && !f.auto && !best) && (!answers[key(f.label)] || f.tried || best);
    });
    trace('more', need.length + ' of ' + list.length);
    if (!need.length || !data.app) { return {answers: {}}; }
    // a list you type into shows its choices only when opened: read them first, so the
    // answer is one of them ("Decline to self-identify", not a guess)
    for (var i = 0; i < need.length; i += 1) {
      var box = need[i].type === 'listbox' && !(need[i].options || []).length && byId(need[i].id);
      if (!box || box.tagName !== 'INPUT') { continue; }
      try {
        trace('more-read-list', i);
        openTyping(box);
        need[i].options = (await settled(box, 1500)).map(words).filter(Boolean).slice(0, 60);
        trace('more-read-list-done', need[i].options.length);
        box.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
        box.blur();
      } catch (error) { /* asked without its choices */ }
    }
    trace('more-ask', need.length);
    var reply = await askAI('/answer/' + data.app, {best: !!best, fields: need.map(function (f) {
      return Object.assign({label: f.label, type: f.type === 'listbox' ? 'combobox' : f.type,
              options: f.options || [], required: !!f.required, named: !!f.named,
              auto: f.auto || '', code: f.code || ''}, context(f));
    })}, 330);
    trace('more-reply', reply ? Object.keys(reply.answers || {}).length + (reply.pending ? ' pending' : '') : 'none');
    Object.keys((reply && reply.answers) || {}).slice(0, 30).forEach(function (l) {  // what Visaly answered, in its log
      trace('answer', String(l).slice(0, 80) + ' answered' +
        ((reply.sources || {})[l] ? ' (' + reply.sources[l] + ')' : ''));
    });
    learn(reply && reply.answers);
    heard(reply);  // which answers the AI wrote, and why others are left
    aiBusy = reply && reply.busy && typeof reply.busy === 'object' ? reply.busy : (reply && reply.busy ? {} : null);
    need.forEach(function (f) {
      var got = reply && reply.answers && Object.keys(reply.answers).some(function (l) { return key(l) === key(f.label); });
      if (!got) { aiSaid[key(f.label)] = (!reply || reply.failed) ? 'failed' : reply.busy ? 'busy' : 'unknown'; }
    });
    return reply;
  };
  var CALLING = /calling code|dial(l?ing)? code|country code|phone (country|prefix)/i;
  // Why a question was left for the candidate, in words they understand.
  var aiSaid = {};
  // What the AI is doing while this form waits for it, and about how long until it is free
  var aiBusy = null;
  var minutes = function (seconds) {
    var m = Math.round((seconds || 60) / 60);
    return m <= 1 ? 'about a minute' : 'about ' + m + ' minutes';
  };
  var waitNote = function (count, left, reasons) {
    report(0, [], left || [], reasons || {}, {waiting: count, more: true});
  };
  var reasonFor = function (f, why) {
    var want = answers[key(f.label)];
    if (!why && aiWhy[key(f.label)]) { return aiWhy[key(f.label)]; }  // Visaly's own word for why
    if (why === 'nomatch') {
      return want ? 'your saved answer "' + String(want).slice(0, 40) + '" is not one of its choices'
        : 'none of its choices fits what Visaly knows';
    }
    if (why === 'declaration') { return 'only you can tick or agree to this: Visaly never does it for you'; }
    if (why === 'page') { return 'the page did not take Visaly\'s answer'; }
    if (why === 'suggest') { return 'this box only takes one of its own suggestions: type and pick one'; }
    if (why === 'unread') { return 'Visaly could not read this box — it needs your eyes: fill it in yourself'; }
    if (why === 'never') {
      return /assessment|\btests?\b|coding|work sample|case study|exam|quiz/i.test(String(f.label || ''))
        ? 'this measures your own ability: take the test yourself'
        : 'Visaly never types passwords or verification codes: enter it yourself';
    }
    var said = aiSaid[key(f.label)];
    if (said === 'unknown') { return 'only you know this: it is not in your profile or documents'; }
    if (said === 'busy') { return 'waiting for the AI'; }
    if (said === 'failed') {
      return data.writer && data.writer.ready === false && data.writer.say ? 'the AI could not help: ' + data.writer.say
        : 'the AI did not answer in time';
    }
    return 'Visaly has no saved answer for it yet';
  };
  // The card after filling: what was done, what is left and why, and the next step.
  // `more` true: a later round (a follow-up question, the next step of the form).
  // Why a parked question is parked, grouped in plain words (status.py groups
  // the same way for the desk and digest, so the surfaces cannot disagree).
  var groupOf = function (why) {
    var text = String(why || '').toLowerCase();
    if (/could not read|cannot read|needs your eyes|look inside/.test(text)) {
      return 'Visaly could not read these boxes';
    }
    if (/signature|sign it/.test(text)) { return 'A signature only you can give'; }
    if (/waiting for the ai/.test(text)) { return 'Waiting for the AI'; }
    if (/ai could not help|ai did not answer|did not answer in time/.test(text)) {
      return 'The AI could not answer these';
    }
    if (/not one of its choices|none of its choices|own suggestions/.test(text)) {
      return "The form's choices do not fit what Visaly knows";
    }
    if (/page did not take|form shows an error/.test(text)) {
      return "The form would not take Visaly's answer";
    }
    return 'Only you know these answers';
  };
  // Bit 18: consent/declaration ticks are candidate-only. Visaly ticks one
  // only under the candidate's own accept-privacy setting; a tick it did
  // not make and the candidate did not make (a pre-ticked box) is flagged.
  var candidateTicked = new WeakSet();
  document.addEventListener('click', function (e) {
    if (e.isTrusted && e.target) { candidateTicked.add(e.target); }
  }, true);
  var declarationsNow = function () {
    var out = [];
    deepAll('input[type=checkbox]').forEach(function (el) {
      var label = elLabel(el);
      var kind = declarationKind(label);
      if (!label || !kind) { return; }
      out.push({label: label, kind: kind, ticked: !!el.checked,
        // truthful attribution: a narrow privacy tick Visaly made under
        // the candidate's setting is named so; any other tick Visaly made
        // is Visaly's, never dressed as the candidate's setting
        ticked_by: !el.checked ? '' : candidateTicked.has(el) ? 'candidate'
          : (visalyTicked.has(el) || intended.has(el))
            ? (kind === 'privacy_notice' ? 'candidate-setting' : 'visaly')
            : '',
        required: !!el.required || el.getAttribute('aria-required') === 'true'});
    });
    return out.slice(0, 20);
  };
  var report = function (filled, attached, left, reasons, opts) {
    opts = opts || {};
    var names = left.filter(function (n, i) { return left.indexOf(n) === i; });
    var waiting = opts.waiting && aiBusy;
    // Hard rule (Bit 10, enforcing Bits 2/7 in wording): never "filled" while
    // a required box is parked/unaccounted/uninspectable, a step is stale,
    // the review page disagrees, or the CV would not attach.
    var declarations = declarationsNow();
    var declarationBlock = declarations.some(function (d) {
      return (d.ticked && (!d.ticked_by || d.ticked_by === 'visaly')) ||
        (!d.ticked && d.required && d.kind !== 'privacy_notice') ||
        (!d.ticked && d.required && d.kind === 'privacy_notice');
    });
    var blocked = names.length > 0 || !!opts.needsCv || declarationBlock ||
      !!(lastLedger && lastLedger.filled_ok === false) ||
      !!(stepGraph.stale && stepGraph.stale.length) ||
      !!(stepGraph.review && stepGraph.review.mismatched.length);
    var stats = [];
    if (filled) { stats.push(filled + (opts.more ? ' more' : '') + (filled === 1 ? ' field' : ' fields') + ' filled'); }
    (attached || []).forEach(function (a) { stats.push((a === 'CV' ? 'CV' : 'Cover letter') + ' attached'); });
    var title = waiting ? 'Waiting for the AI to answer ' + (opts.waiting === 1 ? '1 question' : opts.waiting + ' questions')
      : names.length ? (names.length === 1 ? '1 question needs you' : names.length + ' questions need you')
      : blocked ? 'Left for you to finish'
      : opts.more ? 'Visaly filled in ' + filled + ' more ' + (filled === 1 ? 'field' : 'fields')
      : 'Filled \u2014 check before you submit';
    var lines = [title];
    if (opts.needsCv) { lines.push('Attach your CV yourself: Visaly could not attach it here.'); }
    if (opts.slow) {
      lines.push('This site was slow to draw its form, so filling took longer ' +
        'than usual. Nothing is wrong with your answers.');
    }
    if (lastLedger && lastLedger.counts) {
      var c = lastLedger.counts, bits = [];
      if (c.filled) { bits.push(c.filled + ' filled'); }
      if (lastLedger.parked && lastLedger.parked.length) {
        bits.push(lastLedger.parked.length + ' left for you');
      }
      if (c.uninspectable) { bits.push(c.uninspectable + ' Visaly could not look inside'); }
      if (c.honeypot) { bits.push(c.honeypot + ' trap box(es) ignored'); }
      if (bits.length) { lines.push('Checked every box on the form: ' + bits.join(', ') + '.'); }
    }
    var progress = progressLine();
    if (progress) { lines.push(progress + '.'); }
    var guesses = Object.keys(bestGuess).map(function (k) { return bestGuess[k]; });
    if (guesses.length) {
      lines.push('AI best guess \u2014 check ' + (guesses.length === 1 ? 'this' : 'these') +
        ' carefully: ' + guesses.slice(0, 5).join(', ') + '.');
    }
    declarations.forEach(function (d) {
      if (d.ticked && d.ticked_by === 'visaly') {
        lines.push('Check this declaration: \u201c' + d.label.slice(0, 120) +
          '\u201d was ticked by Visaly, which should not have happened. ' +
          'Untick it if it is not true.');
      } else if (d.ticked && !d.ticked_by) {
        lines.push('Check this declaration: \u201c' + d.label.slice(0, 120) +
          '\u201d appears ticked, but Visaly never ticks declarations and has ' +
          'no record of you ticking it.');
      } else if (!d.ticked && d.required) {
        lines.push('Only you can tick this, if it is true: \u201c' +
          d.label.slice(0, 120) + '\u201d.');
      }
    });
    if (stepGraph.review && stepGraph.review.mismatched.length) {
      lines.push('The review page disagrees with what Visaly filled: ' +
        stepGraph.review.mismatched.slice(0, 5).join(', ') + '. Check those before you submit.');
    }
    if (waiting) { lines.push('Visaly fills them in by itself when the AI is free: keep this window open, or fill them yourself now.'); }
    var grouped = names.map(function (n) {
      return {name: n, why: reasons && reasons[n], group: groupOf(reasons && reasons[n])};
    }).sort(function (a, b) { return a.group < b.group ? -1 : a.group > b.group ? 1 : 0; });
    grouped.forEach(function (item) {
      item.groupCount = grouped.filter(function (x) { return x.group === item.group; }).length;
    });
    if (accountWeak) { lines.push(accountWeak); }
    var guideItems = ((lastLedger && lastLedger.parked) || [])
      .filter(function (item) { return item.assistable; });
    note(lines, waiting ? 'wait' : blocked ? 'warn' : 'ok', {
      stats: stats,
      wait: waiting ? {doing: aiBusy.doing, left: aiBusy.left} : null,
      left: grouped.slice(0, 5),
      extra: Math.max(0, names.length - 5),
      ai: aiNow(),
      rest: data.app && names.length && !waiting ? fillRest : null,
      actions: guideItems.length && !waiting ? [{
        label: guideItems.length === 1 ? 'Show me the box Visaly cannot read'
          : 'Show me the ' + guideItems.length + ' boxes Visaly cannot read',
        primary: true, id: 'guide-start',
        fn: function () { guideMode(names, reasons); }}] : null,
      next: nextWords(blocked)
    });
  };

  // Survival reporting (Bit 62): a later step filled by the watcher (the
  // candidate pressed Next; no fresh fill command) is reported to Visaly
  // on this computer through /survival, so the session and the trust
  // check match the page. Label level only -- never an answer's words,
  // never a declaration/signature/assessment as filled. Deduped: the
  // same outcome is sent once. If Visaly is unreachable the outcome is
  // queued (merged, latest wins per label) and retried with backoff on
  // later watcher ticks, bounded; filling itself never waits on it.
  var survivalSent = '', survivalPending = null, survivalTries = 0;
  var survivalNextTry = 0, survivalSending = false;
  var filledLabelsOf = function (out, left, reasons) {
    return ((out && out.seen) || []).filter(function (x) {
      return !x.left && (left || []).indexOf(x.label) < 0 &&
        !(reasons || {})[x.label] && !declarationKind(x.label) &&
        !neverField(x.label, x);
    }).map(function (x) { return x.label; })
      .filter(function (n, i, all) { return all.indexOf(n) === i; });
  };
  var flushSurvival = async function () {
    if (!survivalPending || survivalSending || Date.now() < survivalNextTry) { return; }
    survivalSending = true;
    var sending = survivalPending;
    try {
      var reply = await ask('/survival', {app: data.app, result: sending}, 5);
      if (reply && reply.ok) {
        if (survivalPending === sending) { survivalPending = null; }
        survivalTries = 0; survivalNextTry = 0;
        trace('survival-report', sending.filled_labels.length + ' filled ' +
          sending.left.length + ' left');
      } else {
        survivalTries += 1;
        if (survivalTries >= 30) {  // bounded: plain degrade, never a loop
          survivalPending = null; survivalTries = 0;
          trace('survival-report', 'gave up after 30 tries');
        } else {
          survivalNextTry = Date.now() +
            Math.min(60000, 5000 * Math.pow(2, Math.min(survivalTries, 4)));
        }
      }
    } catch (error) { /* ask() already resolves null; filling goes on */ }
    survivalSending = false;
  };
  var tellSurvival = function (part) {
    if (!data.app || !part) { return; }
    var filled = (part.filled_labels || []).filter(function (n) {
      return n && !declarationKind(n) && !neverField(n);
    });
    var left = (part.left || []).filter(function (n) {
      return n && filled.indexOf(n) < 0;
    });
    var declarations = declarationsNow();
    var result = {ok: true, survival: true, filled_labels: filled,
      left: left, reasons: part.reasons || {}, host: location.hostname,
      steps: stepGraph};
    if ((part.attached || []).length) { result.attached = part.attached; }
    if (part.needs_cv !== undefined && part.needs_cv !== null) {
      result.needs_cv = !!part.needs_cv;
    }
    if (declarations.length) { result.declarations = declarations; }
    if (part.ledger) { result.ledger = part.ledger; }
    if (part.inventories) { result.inventories = part.inventories; }
    if (part.validation) { result.validation = part.validation; }
    if (part.guided) { result.guided = part.guided; }
    if (part.account_confirmed) { result.account_confirmed = true; }
    var key = JSON.stringify([filled.slice().sort(), left.slice().sort(),
      result.attached || [], result.needs_cv === undefined ? '' : result.needs_cv,
      declarations.map(function (d) { return d.label + ':' + d.ticked; }),
      (stepGraph.stale || []), (stepGraph.review || {}).mismatched || [],
      (part.guided || []).map(function (g) { return g.label + ':' + g.ok; })]);
    if (key === survivalSent && !survivalPending) { return; }  // same tick again
    survivalSent = key;
    if (survivalPending) {  // merge into the queued outcome, never lose a label
      var old = survivalPending;
      result.filled_labels = old.filled_labels.concat(filled)
        .filter(function (n, i, all) { return all.indexOf(n) === i; });
      result.left = old.left.concat(left).filter(function (n, i, all) {
        return all.indexOf(n) === i && result.filled_labels.indexOf(n) < 0;
      });
      result.reasons = Object.assign({}, old.reasons, result.reasons);
      result.attached = (old.attached || []).concat(result.attached || [])
        .filter(function (n, i, all) { return all.indexOf(n) === i; });
      if (!result.attached.length) { delete result.attached; }
      if (old.needs_cv && result.attached && result.attached.indexOf('CV') < 0) {
        result.needs_cv = true;
      }
      if (!result.declarations && old.declarations) {
        result.declarations = old.declarations;
      }
      if (!result.ledger && old.ledger) { result.ledger = old.ledger; }
      if (!result.guided && old.guided) { result.guided = old.guided; }
    }
    survivalPending = result;
    flushSurvival();
  };
  var restBusy = false;
  var fillRest = async function () {
    if (restBusy) { return; }
    restBusy = true;
    try {
      note(['Asking the AI to fill the rest\u2026'], 'ok');
      var list = marks(inspect());
      list.forEach(function (f) {
        var had = answers[key(f.label)];
        if (had && empty(f) && !f.tried) { f.tried = had; }
      });
      trace('fill-rest', list.filter(function (f) { return empty(f); }).length + ' empty');
      await more(list, true);
      var out = {filled: 0, left: [], reasons: {}};
      await refill(list.filter(function (f) { return empty(f); }), out);
      trace('fill-rest-done', out.filled + ' left ' + out.left.length);
      tellSurvival({filled_labels: filledLabelsOf(out, out.left, out.reasons),
        left: out.left, reasons: out.reasons, attached: out.attached,
        ledger: out.ledger, inventories: out.inventories});
      report(out.filled, [], out.left, out.reasons, {more: true});
    } catch (e) {
      trace('fill-rest-failed', String(e).slice(0, 200));
      note(['The AI could not fill the rest',
        'Fill the outlined boxes yourself, or press the button again.'], 'warn');
    } finally { restBusy = false; }
  };
  var filledEls = [];  // [element, value] to check once the page has had its say
  // An upload the page may drop again when it redraws (seen on Workday's "Autofill with
  // Resume"): attached once more, then dropped onto the page's drop zone, until it holds.
  var uploads = [];
  var asFiles = function (doc) {
    var raw = atob(doc.b64), bytes = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i += 1) { bytes[i] = raw.charCodeAt(i); }
    var box = new DataTransfer();
    box.items.add(new File([bytes], doc.name, {type: doc.type}));
    return box;
  };
  var attach = function (el, doc, drop) {
    var box = asFiles(doc);
    el.files = box.files;
    changed(el);
    if (!drop) { return; }
    var zone = el.closest('[data-automation-id*="drop" i], [class*="drop" i], [ondrop]') || el.parentElement;
    if (!zone) { return; }
    ['dragenter', 'dragover', 'drop'].forEach(function (type) {
      zone.dispatchEvent(new DragEvent(type, {bubbles: true, cancelable: true, dataTransfer: asFiles(doc)}));
    });
  };
  var stem = function (name) { return String(name).replace(/\.[a-z0-9]+$/i, '').slice(0, 40); };
  // the page's own upload of a file Visaly attached went wrong (Greenhouse: "Cannot read
  // properties of undefined (reading 'uploadFile')" when its upload slots were not ready yet)
  var UPLOAD_FAILED = /cannot read propert|upload(ing)? failed|failed to upload|could not upload|error uploading|try uploading again/i;
  var uploadFailed = function (el) {
    for (var box = el, up = 0; box && up < 12; box = box.parentElement, up += 1) {
      if (UPLOAD_FAILED.test(box.innerText || '')) { return true; }
      if (box.querySelectorAll('input[type=file]').length > 1) { return false; }  // another field's
    }
    return false;
  };
  // a page that prepares its uploads after it has loaded (Greenhouse asks its server for a
  // place to put each file, once the form has drawn and again when it redraws): a file
  // attached before the last of them has arrived fails. Other pages take files at once.
  var uploadsReady = async function () {
    await learnedWait();  // a site where uploads were learned to need a moment
    var asked = function () {
      return performance.getEntriesByType('resource').filter(function (r) { return /presigned_fields/.test(r.name); });
    };
    if (!/greenhouse\.io$/.test(location.hostname) && !asked().length) { return; }
    var until = Date.now() + 15000;
    while (Date.now() < until) {
      var seen = asked(), last = seen[seen.length - 1];
      if (document.readyState === 'complete' && last && last.responseEnd > 0 &&
          performance.now() - last.responseEnd > 900) { return; }
      await wait(60);
    }
  };
  var lost = [];  // files the page would not take, however often attached
  // all the words the page shows, also inside its web components (SmartRecruiters lists an
  // attached file in its spl-dropzone's own shadow root, and empties the file box)
  var deepText = function () {
    var out = [document.body.innerText || ''];
    deepAll('*').forEach(function (n) { if (n.shadowRoot) { out.push(n.shadowRoot.textContent || ''); } });
    return out.join(' ');
  };
  // the upload a file belongs in, found again when the page has drawn it anew: never a
  // picture box or an upload that reads the CV to fill the form
  var uploadFor = function (doc) {
    var all = deepAll('input[type=file]').filter(function (el) { return !pictures(el) && !READER.test(marked(el)); });
    var want = doc.kind === 'cv' ? /\b(resume|cv|lebenslauf|curriculum)\b/ : /\bcover\b/;
    var named = all.filter(function (el) { return want.test(key([el.id, el.name, around(el), marked(el)].join(' '))); });
    return named[0] || (all.length === 1 ? all[0] : null);
  };
  // a file the page would not take: the candidate attaches it, and is told so (never "attached")
  var giveUp = function (u) {
    u.tries = 4;
    lost.push(u.doc.kind === 'cv' ? 'CV' : 'cover letter');
    tellSurvival({filled_labels: [], left: [], reasons: {},
      needs_cv: u.doc.kind === 'cv'});
    note([lost.length > 1 ? 'Attach your CV and cover letter yourself' : 'Attach your ' + lost[0] + ' yourself',
      'The page did not take the file Visaly attached. Press Attach beside it and choose the file Visaly made: ' +
        'it is in the application\u2019s folder, open from the Application desk.'], 'warn',
      {next: 'Then check everything and press Submit yourself.'});
  };
  var holdUploads = function () {
    var text = deepText();
    uploads.forEach(function (u) {
      if (u.tries >= 4 || Date.now() - u.at < 2000 * (u.tries + 1)) { return; }
      var el = byId(u.id);
      if (el && uploadFailed(el)) {  // attach it again: the page is ready by now
        if (u.tries >= 3) { giveUp(u); return; }  // it would not take it
        u.tries += 1;
        u.at = Date.now();
        attach(el, u.doc, false);
        return;
      }
      if (el && el.files && el.files.length) { return; }   // it holds
      if (text.indexOf(stem(u.doc.name)) >= 0) { u.tries = 4; return; }  // the page shows it
      if (u.tries >= 3) { giveUp(u); return; }  // attached three times, and the page shows nothing
      u.tries += 1;
      u.at = Date.now();
      var now = (el && el.isConnected ? el : null) || uploadFor(u.doc);
      if (now) { attach(now, u.doc, u.tries > 1); }
    });
  };
  // a question's name as the candidate is told it is left
  var leftName = function (f) {
    var name = String(f.label || f.type).replace(/^\*|\*\s*$/g, '').trim().slice(0, 70);
    return /^[0-9a-f_-]{16,}$/i.test(name) ? 'a field without a name' : name;
  };
  // a question Visaly fills after all (the AI answered it): no longer outlined or left
  var unmark = function (el) {
    if (el && el.getAttribute('data-visaly-left')) {
      el.removeAttribute('data-visaly-left');
      el.style.outline = '';
    }
    if (el && globalThis.__visalyLeftInfo) {
      globalThis.__visalyLeftInfo.delete(el);
    }
  };
  // The left fields the agent may report, in an isolated WeakMap registry
  // only Visaly's own code can write: a page planting data-visaly-left on
  // hidden inputs cannot poison the answer bank (round-2 C2). The DOM
  // attributes stay for the note card's go-to links only.
  var registerLeft = function (el, info) {
    if (!globalThis.__visalyLeftInfo) {
      globalThis.__visalyLeftInfo = new WeakMap();
      globalThis.__visalyLeftEls = [];
    }
    if (!globalThis.__visalyLeftInfo.has(el)) {
      globalThis.__visalyLeftEls.push(new WeakRef(el));
    }
    globalThis.__visalyLeftInfo.set(el, info);
  };
  var initialOf = function (el) {
    if (el.tagName === 'SELECT') {
      return el.selectedIndex > 0 ? el.options[el.selectedIndex].text : '';
    }
    if (el.type === 'radio' || el.type === 'checkbox') {
      return el.checked ? String((el.labels && el.labels[0] &&
        el.labels[0].innerText) || el.value || '') : '';
    }
    return String(el.value || '');
  };
  var fillAll = async function (list, first) {
    // Quick fields first (Bit 5): plain boxes and choices fill at once, lists
    // that open next, written answers after, files last (a CV the page reads
    // itself can then not overwrite answers already written; mendProfile
    // still puts back anything it changes). Order inside each kind is the
    // form's own, so conditional questions keep their sequence.
    var rank = function (f) {
      if (f.type === 'file') { return 3; }
      if (f.type === 'textarea' || f.rich) { return 2; }
      if (f.type === 'listbox') { return 1; }
      return 0;
    };
    list = list.map(function (f, i) { return [rank(f), i, f]; })
      .sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; })
      .map(function (x) { return x[2]; });
    var done = {filled: 0, attached: [], left: [], seen: [], missed: [], reasons: {}, autofillUnknown: []};
    var papers = list.filter(function (f) { return f.type === 'file' && !pictures(byId(f.id)) && !READER.test(marked(byId(f.id))); });
    var pageText = (document.body.innerText || '').slice(0, 20000);
    // A question Visaly had no answer for: what the candidate types or chooses there (a
    // box, a list, a radio choice, a list that opens) is kept for later forms once the
    // application is sent. Required ones are also outlined and told to the candidate.
    // a question left empty: with no answer, or with one the form could not take (tried)
    var missing = function (f) {
      var want = answers[key(f.label)];
      if (want) { f.tried = want; } else { delete f.tried; }
      if (done.missed.indexOf(f) < 0) { done.missed.push(f); }
    };
    var keepAsked = function (f, el) {
      missing(f);
      if (f.type === 'file' || f.type === 'password' || f.type === 'checkbox') { return; }
      var label = String(f.label || '').replace(/^\*|\*\s*$/g, '').trim().slice(0, 300);
      if (!label || f.named) { return; }
      var marked = f.type === 'radio'
        ? (f.options || []).map(function (o, i) { return byId(f.id + ':' + i); }) : [el];
      marked.forEach(function (one) {
        if (!one) { return; }
        one.setAttribute('data-visaly-left', label);
        one.setAttribute('data-visaly-kind', f.many ? 'ticks' : f.type);
        if ((f.options || []).length) { one.setAttribute('data-visaly-options', JSON.stringify(f.options.slice(0, 40))); }
        if (f.type === 'listbox') { one.setAttribute('data-visaly-was', words(one)); }
        registerLeft(one, {label: label, kind: f.many ? 'ticks' : f.type,
          options: (f.options || []).slice(0, 40),
          initial: initialOf(one),
          was: f.type === 'listbox' ? words(one) : null});
      });
    };
    var leave = function (f, el, why) {
      done.left.push(leftName(f));
      done.reasons[leftName(f)] = reasonFor(f, why);
      if (el) { el.style.outline = '2px solid #f59e0b'; el.style.outlineOffset = '2px'; }
      keepAsked(f, el);
    };
    var gone = 0;  // boxes the page replaced since they were read: looked for again later
    var retry = [];  // a list or suggestions where no choice fitted the answer as written
    for (var n = 0; n < list.length; n += 1) {
      var f = list[n], k = key(f.label), want = answers[k], el = byId(f.id);
      if (f.type === 'password' || handled[mark(f)]) { continue; }
      // a page that drew its boxes again since they were read (SmartRecruiters' questions
      // step): the box is gone, so the question is not counted as dealt with; the next look
      // finds it anew and fills it
      var there = f.type === 'radio' ? byId(f.id + ':0') : f.type === 'dateparts' ? true : f.id < 0 || el;
      if (!there) { gone += 1; continue; }
      handled[mark(f)] = true;
      handledEls[mark(f)] = f.type === 'radio' ? byId(f.id + ':0') : el;
      [el].concat(f.type === 'radio'
        ? (f.options || []).map(function (o, i) { return byId(f.id + ':' + i); })
        : f.type === 'dateparts'
          ? Object.keys(f.parts || {}).map(function (part) { return byId(f.parts[part]); })
          : []).forEach(function (one) {
        if (one) { fieldByEl.set(one, {label: f.label, mark: mark(f), type: f.type, many: !!f.many}); }
      });
      // the country-code menu of a phone box: the number, written with its +code, sets it
      // (choosing a country there wipes the number already typed)
      if (CALLING.test(String(f.label || '')) && f.type !== 'tel' &&
          list.some(function (o) { return o.type === 'tel'; })) { continue; }
      if (f.label && f.type !== 'file') {  // for Visaly's record of the questions forms ask
        done.seen.push({label: String(f.label).slice(0, 300), type: f.many ? 'ticks' : f.type,
          options: (f.options || []).slice(0, 40), required: !!f.required});
      }
      if (otherPerson(f, el, done)) { continue; }  // a referee's details: never the candidate's
      if (neverField(f.label, f)) { leave(f, el, 'never'); continue; }  // C1/H2
      if (declarationKind(f.label) === 'declaration' ||
          declarationKind(f.label) === 'talent_pool') {
        // only the candidate ticks/agrees to this; an answer from the
        // bank, a rule or the AI is never applied to it
        if (f.required) { leave(f, f.type === 'radio' ? null : el, 'declaration'); }
        else { keepAsked(f, f.type === 'radio' ? null : el); }
        continue;
      }
      try {
        if (f.type === 'file') {
          var near = key([el && el.id, el && el.name, el && el.getAttribute('data-ui'), around(el), marked(el)].join(' '));
          var kind = READER.test(marked(el)) ? null
            : k.indexOf('cover') >= 0 ? 'letter'
            : /\b(resume|cv|lebenslauf|curriculum)\b/.test(k) ? 'cv'
            : /\bcover\b/.test(near) ? 'letter'
            : /\b(resume|cv|lebenslauf|curriculum)\b/.test(near) ? 'cv'
            : pictures(el) ? null
            : (papers.length === 1 && /resume|\bcv\b|lebenslauf/i.test(pageText)) ? 'cv' : null;
          var doc = kind && files[kind];
          trace('upload', 'kind ' + (kind || 'none'));
          if (!doc || !el || (el.files && el.files.length)) { continue; }
          await uploadsReady();
          attach(el, doc, false);
          uploads.push({mark: mark(f), id: f.id, doc: doc, tries: 0, at: Date.now()});
          done.attached.push(kind === 'cv' ? 'CV' : 'cover letter');
          continue;
        }
        if (f.named && !f.required) { continue; }
        if (f.value && el && wrong[k] && key(f.value).length >= 12 && (wrong[k].indexOf(key(f.value)) === 0 || key(f.value).indexOf(wrong[k]) === 0)) {  // written by Visaly, wrongly
          put(el, ''); unmark(el); f.value = ''; aiSaid[k] = 'unknown';
        }
        // Words already in a box, by source and timing:
        // - the candidate's own paste/typing (trusted events, candidateWords)
        //   or a value that appeared after Visaly first saw the box (browser
        //   autofill) keeps its words, flagged for the trust check (Bit 24);
        // - a value the page itself pre-filled before Visaly first handled
        //   the box is stale portal data, not the candidate's: a differing
        //   planned answer corrects it (kit-native: wrong Email/Current
        //   employer pre-fills were kept, 4/6). Written answers (textarea/
        //   rich) keep the old protection: a saved draft is the candidate's.
        var candidateOwn = candidateWords[mark(f)] !== undefined ||
          (el && touched.has(el)) ||
          (f.type === 'radio' && (f.options || []).some(function (_, i) {
            var one = byId(f.id + ':' + i); return one && touched.has(one);
          }));
        var correctable = ['text', 'email', 'tel', 'url', 'number', 'date',
          'select', 'radio', 'listbox', 'checkbox', 'range'].indexOf(f.type) >= 0;
        if (f.value && (!want || key(f.value) === key(want) ||
            candidateOwn || !correctable)) {
          if (want && key(f.value) !== key(want) &&
              done.autofillUnknown.indexOf(leftName(f)) < 0) {
            done.autofillUnknown.push(leftName(f));
          }
          continue;
        }
        if (!want) {
          if (f.required) { leave(f, f.type === 'radio' ? null : el); } else { keepAsked(f, el); }
          continue;
        }
        if (f.type === 'radio' && f.many) {  // tick boxes: every choice named
          var named = String(want).split(/[,;\n]/).map(function (x) { return x.trim(); })
            .filter(Boolean);
          var wantedAt = named.map(function (one) { return bestOption(f.options, one, f.label); });
          if (wantedAt.some(function (at) { return at < 0; })) {
            if (f.required) { leave(f, null, 'nomatch'); } else { keepAsked(f, null); }
            continue;
          }
          var allOn = true;
          for (var oi = 0; oi < f.options.length; oi += 1) {
            var boxEl = byId(f.id + ':' + oi);
            if (!boxEl) { continue; }
            if (wantedAt.indexOf(oi) >= 0) { allOn = (await tick(boxEl)) && allOn; }
            else if (isOn(boxEl)) { boxEl.click(); }
            unmark(boxEl);
          }
          if (!allOn) { leave(f, null, 'page'); continue; }
          done.filled += 1;
          continue;
        }
        if (f.type === 'radio') {
          var at = bestOption(f.options, want, f.label);
          if (at < 0) { if (f.required) { leave(f, null, 'nomatch'); } else { keepAsked(f, null); } continue; }
          el = byId(f.id + ':' + at);
          if (f.many) {  // tick boxes: only the chosen one ticked
            f.options.forEach(function (_, i) { var other = byId(f.id + ':' + i); if (i !== at && isOn(other)) { other.click(); } });
          }
          if (!(await tick(el))) { leave(f, null, 'page'); continue; }
          f.options.forEach(function (_, i) { unmark(byId(f.id + ':' + i)); });
          done.filled += 1;
          continue;
        }
        if (f.type === 'dateparts') {  // a date as day, month and year lists
          var when = dateOf(want), allSet = !!when;
          ['day', 'month', 'year'].forEach(function (part) {
            var sel = f.parts[part] !== undefined && byId(f.parts[part]);
            if (!sel || !when) { return; }
            if (sel.tagName === 'INPUT') {  // segmented boxes: DD / MM / YYYY
              var text = part === 'year' ? String(when[part])
                : ('0' + when[part]).slice(-2);
              put(sel, text);
              filledEls.push([sel, text]);
              if (!sel.value) { allSet = false; }
              return;
            }
            var o = partOption(sel, part, when[part]);
            if (o) { put(sel, o.value); filledEls.push([sel, o.value]); } else { allSet = false; }
          });
          if (!allSet) { leave(f, null, 'nomatch'); continue; }
          done.filled += 1;
          continue;
        }
        if (!el) { continue; }
        if (f.type === 'checkbox') {
          var says = want.toLowerCase();
          if (['yes', 'true', 'checked', 'on'].indexOf(says) >= 0) {
            if (!(await tick(el))) { leave(f, el, 'page'); continue; }
            unmark(el);
            done.filled += 1;
          } else if (['no', 'false', 'unchecked', 'off'].indexOf(says) >= 0) {
            if (isOn(el)) { el.click(); await until(function () { return !isOn(el); }, 120); }
            if (isOn(el)) { leave(f, el, 'page'); continue; }
            unmark(el);
            done.filled += 1;
          }
          continue;
        }
        if (f.type === 'select') {
          var optionTexts = [].slice.call(el.options).map(function (o) { return o.text; });
          if (el.multiple) {  // every choice named, none of the others
            var picks = String(want).split(/[,;\n]/).map(function (x) { return x.trim(); })
              .filter(Boolean)
              .map(function (one) { return el.options[bestOption(optionTexts, one, f.label)]; });
            if (!picks.length || picks.some(function (o) { return !o || o.disabled; })) {
              leave(f, el, 'nomatch'); continue;
            }
            [].slice.call(el.options).forEach(function (o) {
              o.selected = picks.indexOf(o) >= 0;
            });
            changed(el);
            unmark(el);
            done.filled += 1;
            continue;
          }
          var option = el.options[bestOption(optionTexts, want, f.label)];
          if (!option || option.disabled) { leave(f, el, 'nomatch'); continue; }
          put(el, option.value);
          unmark(el);
          filledEls.push([el, option.value]);
          done.filled += 1;
          continue;
        }
        if (f.type === 'listbox') {  // a list that opens: open it (typing to narrow it) and pick
          var fits = fitsFor(f.label, want);
          if (fits(shownValue(el))) { done.filled += 1; continue; }
          var parts = String(want).split(/[,;\n]/).map(function (x) { return x.trim(); })
            .filter(Boolean);
          var multi = el.getAttribute('aria-multiselectable') === 'true' ||
            !!(el.closest('[class*=control], [class*=container]') &&
               el.closest('[class*=control], [class*=container]').parentElement &&
               el.closest('[class*=control], [class*=container]').parentElement
                 .querySelector('[class*=multi-value], [class*=multiValue], [class*=Chip]'));
          if (!multi && parts.length > 1 && el.tagName === 'INPUT') {
            // the list itself says whether it takes many: open it and look
            openTyping(el);
            await until(function () { return optionsOf(el).length; }, 200);
            var listId = el.getAttribute('aria-controls') || el.getAttribute('aria-owns');
            var listBox = listId && byIdDeep(listId);
            multi = !!(listBox && listBox.getAttribute('aria-multiselectable') === 'true');
            if (!multi) {
              el.dispatchEvent(new KeyboardEvent('keydown',
                {key: 'Escape', keyCode: 27, bubbles: true}));
              await until(function () {
                return el.getAttribute('aria-expanded') !== 'true';
              }, 80);
            }
          }
          if (multi && parts.length > 1) {
            var every = true;
            for (var pi = 0; pi < parts.length; pi += 1) {
              if (key(shownValue(el)).indexOf(key(parts[pi])) >= 0) { continue; }
              every = await choose(el, searchesFor(f.label, parts[pi]),
                fitsFor(f.label, parts[pi]), false) && every;
            }
            el.dispatchEvent(new KeyboardEvent('keydown',
              {key: 'Escape', keyCode: 27, bubbles: true}));
            el.blur();
            if (every) { unmark(el); done.filled += 1; continue; }
            retry.push({f: f, el: el, want: want, kind: 'listbox'});
            continue;
          }
          if (await choose(el, searchesFor(f.label, want), fits, EDU_OTHER.test(k))) {
            unmark(el);
            done.filled += 1;
            continue;
          }
          retry.push({f: f, el: el, want: want, kind: 'listbox'});
          continue;
        }
        if (f.rich) {  // a rich text editor
          write(el, want);
          unmark(el);
          done.filled += 1;
          continue;
        }
        if (f.type === 'range') {  // a slider: the number, within its own bounds
          var num = oneNumber(want);
          if (!num) { leave(f, el, 'nomatch'); continue; }
          var lo = parseFloat(el.min), hi = parseFloat(el.max), atNum = parseFloat(num);
          if (!isNaN(lo)) { atNum = Math.max(lo, atNum); }
          if (!isNaN(hi)) { atNum = Math.min(hi, atNum); }
          put(el, String(atNum));
          if (parseFloat(el.value) !== atNum) { leave(f, el, 'page'); continue; }
          unmark(el);
          done.filled += 1;
          continue;
        }
        if (['text', 'email', 'tel', 'url', 'number', 'date', 'textarea'].indexOf(f.type) >= 0) {
          if (el.readOnly && f.datepicker) {
            if (await pickDate(el, want)) { unmark(el); done.filled += 1; }
            else { leave(f, el, 'page'); }
            continue;
          }
          if (f.type === 'tel') { want = await callingCode(el, want); }
          if (f.type === 'text') {  // a date box with a shape of its own
            want = shaped(want, [el.getAttribute('placeholder'), f.hint, f.label].join(' '));
          }
          want = fit(el, want);
          // a box for a number only (a salary) gets one number, never a sentence's figures run
          // together ("£42,000 to £48,000" read as 4,200,048,000)
          var sentence = (String(want).match(/\d[\d,.]*/g) || []).length > 1 || /[a-z]{3,}/i.test(want);
          var numberBox = el.tagName === 'INPUT' && (el.type === 'number' || /^(numeric|decimal)$/.test(el.inputMode || '') ||
            /^\[?\\?d|\[0-9/.test(el.getAttribute('pattern') || ''));
          if (sentence && numberBox && oneNumber(want)) { want = oneNumber(want); }
          var suggests = f.type === 'text' && suggestBox(el);
          if (suggests) {
            if (await pickSuggestion(el, want, suggests)) { unmark(el); done.filled += 1; }
            else { retry.push({f: f, el: el, want: want, kind: 'suggest', list: suggests}); }
            continue;
          }
          if (el.value !== want) { put(el, want); }
          if (sentence && el.value !== want && oneNumber(want) && el.value.replace(/\D/g, '') === String(want).replace(/\D/g, '')) {
            want = oneNumber(want);  // the page kept only the digits: it takes a number only
            put(el, want);
          }
          unmark(el);
          filledEls.push([el, want]);
          done.filled += 1;
        }
      } catch (error) { leave(f, f.type === 'radio' ? null : el, 'page'); }
    }
    // No choice was written the way the answer is: the AI picks the one that says the same,
    // from the choices the page showed ("Manchester" -> "Manchester, England, United Kingdom")
    var picks = {};
    var withChoices = retry.filter(function (r) { return (r.el.__visalySeen || []).length; });
    if (withChoices.length && data.app) {
      note(['Matching ' + withChoices.length + (withChoices.length === 1 ? ' answer' : ' answers') +
        ' to the form\u2019s own choices with the AI\u2026'], 'ok');
      var chosen = await askAI('/choose/' + data.app, {fields: withChoices.map(function (r) {
        return {label: String(r.f.label || '').slice(0, 300), answer: r.want, options: r.el.__visalySeen, kind: r.kind};
      })}, 200);
      picks = (chosen && chosen.choices) || {};
    }
    for (var r = 0; r < retry.length; r += 1) {
      var item = retry[r], pick = picks[String(item.f.label || '').slice(0, 300)], took = false;
      try {
        if (pick && item.kind === 'listbox') {
          took = await choose(item.el, [pick], function (t) { return key(t) === key(pick); }, false);
        } else if (pick) {
          took = await pickSuggestion(item.el, item.want, item.list, pick) ||
            await pickSuggestion(item.el, pick, item.list, pick);
        }
      } catch (error) { took = false; }
      if (took) { unmark(item.el); done.filled += 1; continue; }
      if (item.kind === 'suggest' && !item.f.required && !keptPick(item.el)) {
        put(item.el, item.want); unmark(item.el); filledEls.push([item.el, item.want]); done.filled += 1;
      } else if (item.f.required || item.kind === 'suggest') {
        leave(item.f, item.el, item.kind === 'suggest' ? 'suggest' : 'nomatch');
      } else { keepAsked(item.f, item.el); }
    }
    // a page that redraws may wipe what was just written: put back what it wiped
    await quiet(first ? 170 : 110, 80, first ? 350 : 200);  // a redraw wiping values shows as a mutation
    var written = filledEls.splice(0);
    written.forEach(function (pair) {
      if (!pair[0].isConnected || pair[1] === '') { return; }
      var digits = function (s) { return String(s).replace(/\D/g, ''); };
      if (pair[0].value === '' || (pair[0].type === 'tel' && digits(pair[0].value).length < 7 &&
          digits(pair[1]).length >= 7)) { put(pair[0], pair[1]); }
    });
    // a box that refuses some characters ("This field cannot contain following characters: ;"):
    // written again without them
    written.forEach(function (pair) {
      var el = pair[0];
      if (!el.isConnected || typeof el.value !== 'string' || !el.value) { return; }
      var banned = bannedIn(el);
      if (!banned.length) { return; }
      var clean = el.value;
      banned.forEach(function (c) { clean = clean.split(c).join(c === ';' ? ',' : ''); });
      clean = clean.replace(/[ \t]{2,}/g, ' ');
      if (clean !== el.value) { put(el, clean); }
    });
    written.forEach(function (pair) {
      var el = pair[0], want = String(pair[1] == null ? '' : pair[1]);
      if (!el.isConnected || typeof el.value !== 'string' || !want || el.tagName === 'SELECT') { return; }
      var digits = function (t) { return String(t).replace(/\D/g, ''); };
      var holds = function () {
        var got = key(el.value), meantKey = key(want);
        var shorter = Math.min(got.length, meantKey.length), longer = Math.max(got.length, meantKey.length);
        return got === meantKey ||
          (digits(want).length >= 4 && digits(el.value) === digits(want)) ||
          (shorter >= 8 && shorter / longer >= 0.6 &&
            (got.indexOf(meantKey) >= 0 || meantKey.indexOf(got) >= 0));
      };
      if (!el.value || holds()) { return; }  // empty was handled above; formatting is fine
      put(el, want);  // the page rewrote it into something else: write the answer once more
      if (el.value && !holds()) {  // it will not hold: never counted as filled
        done.filled = Math.max(0, done.filled - 1);
        var label = el.getAttribute('aria-label') || el.name || 'a field';
        if (done.left.indexOf(label) < 0) {
          done.left.push(label);
          done.reasons[label] = reasonFor({label: label}, 'page');
        }
        el.style.outline = '2px solid #f59e0b';
        el.style.outlineOffset = '2px';
      }
    });
    written.forEach(function (pair) { meant(pair[0], pair[1]); });  // for the final check
    done.needsCv = papers.length > 0 && done.attached.indexOf('CV') < 0;
    if (first && !list.some(function (f) { return f.type === 'file'; }) && /upload (your )?(resume|cv)|choose cv|attach (your )?(resume|cv)/i.test(pageText)) {
      // the page asks for a CV but shows no file box yet (one made only when its button is pressed)
      trace('upload-none', 'the page asks for a CV, no file box found; ' + deepAll('input[type=file]').length + ' file boxes in all');
    }
    if (done.seen.length && data.app) {  // what this step asked, and what was left
      var leftNow = done.left.slice();
      done.seen.forEach(function (s) {
        s.left = leftNow.indexOf(String(s.label).replace(/^\*|\*\s*$/g, '').trim().slice(0, 70)) >= 0;
      });
      ask('/seen', {app: data.app, url: location.href, steps: stepGraph,
        autofill_unknown: done.autofillUnknown,
        fields: episode(done.seen, list, done)});
    }
    done.gone = gone;
    return done;
  };

  // Work history and education the site guessed from the CV (Workday reads it and often
  // puts a company or a degree in the wrong place): set to what the CV says, entry by entry,
  // unless the candidate has changed that field themselves.
  var touched = new WeakSet();
  ['input', 'change', 'keydown'].forEach(function (type) {
    document.addEventListener(type, function (e) { if (e.isTrusted && e.target) { touched.add(e.target); } }, true);
  });
  var PROFILE = [
    [/^(job )?title$|^position( title)?$|^job title$/, 'history', 'title'],
    [/^company( name)?$|^employer( name)?$|^organi[sz]ation$/, 'history', 'company'],
    [/^location$/, 'history', 'city'],
    [/^(role |job )?description$|^responsibilities$/, 'history', 'description'],
    [/^school( or university)?$|^university$|^institution$|^school name$/, 'education', 'school'],
    [/^field of study$|^major$|^discipline$/, 'education', 'field'],
    [/^degree$/, 'education', 'degree'],
    // years only inside the page's education block, never a job's dates
    [/^start (date )?year$|^from year$/, 'education', 'from', true],
    [/^end (date )?year$|^to year$|^graduation year$/, 'education', 'to', true]
  ];
  var inEducation = function (el) {
    for (var p = el; p && p !== document.body; p = p.parentElement) {
      var s = (p.id || '') + ' ' + (typeof p.className === 'string' ? p.className : '') + ' ' +
        (p.getAttribute('data-automation-id') || '');
      if (/education/i.test(s)) { return true; }
      if (/employment|experience|work.?history/i.test(s)) { return false; }
    }
    return false;
  };
  var mended = new WeakSet();
  var mendProfile = async function (list) {
    var groups = {};
    list.forEach(function (f) {
      var k = key(f.label);
      PROFILE.forEach(function (p) {
        if (p[0].test(k) && (!p[3] || inEducation(byId(f.id)))) { (groups[p[1] + ':' + p[2]] = groups[p[1] + ':' + p[2]] || []).push(f); }
      });
    });
    var titles = (groups['history:title'] || []).length;
    for (var g in groups) {
      var part = g.split(':'), entries = data[part[0]] || [], found = groups[g];
      // only where the page lists one block per entry: never a lone "Location" elsewhere
      if (!entries.length || found.length > entries.length) { continue; }
      if (part[0] === 'history' && part[1] !== 'title' && found.length !== titles) { continue; }
      for (var i = 0; i < found.length; i += 1) {
        var f = found[i], el = byId(f.id), want = entries[i][part[1]];
        if (!el || !want || touched.has(el) || mended.has(el)) { continue; }
        mended.add(el);
        try {
          if (f.type === 'select') {
            var o = [].slice.call(el.options).filter(function (x) { return degreeFits(x.text, want); })[0];
            if (o && el.value !== o.value) { put(el, o.value); }
          } else if (f.type === 'listbox') {
            var fits = fitsFor(f.label, want), now = shownValue(el);
            var other = EDU_OTHER.test(key(f.label));
            if (fits(now) || degreeFits(now, want) || (other && /^other\b/.test(key(now)))) { unmark(el); continue; }
            await choose(el, searchesFor(f.label, want), function (t) {
              return fits(t) || degreeFits(t, want);
            }, other);
          } else if (['text', 'textarea', 'number'].indexOf(f.type) >= 0 && el.value !== want) {
            put(el, fit(el, want));
          }
        } catch (error) { /* left as the site had it */ }
        if (!empty(f)) { unmark(el); }  // mended: no longer left for the candidate
      }
    }
  };
  // FIELD TYPE "typeahead" (field-types.yaml): a text box that only counts a suggestion picked
  // from the list it shows as you type (Lever's "Current location", place and school boxes).
  // Seen as a list of results beside the box, or the box saying it completes (aria-autocomplete).
  var SUGGESTIONS = '[class*=dropdown-results], [class*=autocomplete-results], [class*=suggestions], ' +
    '[class*=pac-container], [role=listbox]';
  var suggestBox = function (el) {
    if (el.tagName !== 'INPUT' || ['text', 'search', ''].indexOf(el.type) < 0) { return null; }
    var auto = el.getAttribute('aria-autocomplete');
    for (var n = el.parentElement, i = 0; n && i < 3; n = n.parentElement, i += 1) {
      if (n.querySelectorAll('input:not([type=hidden]), select, textarea').length > 1) { break; }
      var list = n.querySelector(SUGGESTIONS);
      if (list) { return list; }
    }
    var owned = el.getAttribute('aria-controls') || el.getAttribute('aria-owns');
    if (owned && byIdDeep(owned)) { return byIdDeep(owned); }
    return auto === 'list' || auto === 'both' ? document.body : null;
  };
  // the hidden box beside it that keeps the picked suggestion (Lever: selectedLocation)
  var keptPick = function (el) {
    var box = el.parentElement;
    return box ? box.querySelector('input[type=hidden][name^=selected i], input[type=hidden][name*=place i], ' +
      'input[type=hidden][name*=location i]') : null;
  };
  var suggestionsIn = function (list) {
    var items = outer(deepAll('[role=option], li, [class*=result] > div, [class*=item]', list))
      .filter(function (x) { return shown(x) && words(x) && x.children.length < 6; });
    return items.length ? items : [].slice.call(list.children).filter(function (x) { return shown(x) && words(x); });
  };
  // type the answer, wait for the list, pick the suggestion that fits, and check it held
  var pickSuggestion = async function (el, want, list, exact) {
    var tries = [want, String(want).split(',')[0]];
    for (var t = 0; t < tries.length; t += 1) {
      put(el, '');
      el.focus();
      typeInto(el, tries[t]);
      // some lists search on the key being let go, not on the input event
      var last = String(tries[t]).slice(-1);
      el.dispatchEvent(new KeyboardEvent('keydown', {bubbles: true, key: last}));
      el.dispatchEvent(new KeyboardEvent('keyup', {bubbles: true, key: last}));
      var items = [];
      await until(function () {
        items = suggestionsIn(list);
        return items.length;
      }, 4800, 40);
      if (!items.length) { continue; }
      seenIn(el, items);
      var first = key(tries[t]).split(' ')[0];
      var best = exact ? items.filter(function (x) { return key(words(x)) === key(exact); })[0]
        : items.filter(function (x) { return key(words(x)).indexOf(key(tries[t])) === 0; })[0] ||
          items.filter(function (x) { return key(words(x)).indexOf(first) >= 0; })[0];
      if (!best) { continue; }
      best.dispatchEvent(new MouseEvent('mousedown', {bubbles: true}));
      best.click();
      // the pick holds when the list has closed on a value, or the hidden box keeps it
      var kept = keptPick(el);
      var held = await until(function () {
        kept = keptPick(el);
        if (kept && kept.value) { return true; }
        return (kept ? kept.value : el.value) && !suggestionsIn(list).length;
      }, 400, 30);
      if (held) { return true; }
    }
    return false;
  };
  // a degree choice that matches the CV: the level for a list (Bachelor's), the words otherwise
  var degreeFits = function (option, want) {
    var o = key(option), w = key(want);
    if (!o || !w) { return false; }
    if (o === w) { return true; }
    var level = function (s) {
      return /\b(phd|doctor)/.test(s) ? 'doctor' : /\b(mba|msc|ma|master|mphil)/.test(s) ? 'master'
        : /\b(bba|bsc|ba|bs|bachelor|bcom|beng)/.test(s) ? 'bachelor'
        : /\b(certificate|fellowship|course|diploma)/.test(s) ? 'certificate' : '';
    };
    return !!level(w) && level(o) === level(w);
  };

  // Questions the AI could not be asked yet (it was busy with another Visaly task, or slow):
  // asked again in the background until answered.
  var waiting = [];
  // Fill again the questions that now have an answer, and fold the outcome into `out`.
  // A box the page refused once Visaly wrote in it (its own error under it): the AI is given
  // the question, the answer the page refused and the page's words, and writes one that
  // meets them. Once per box; the first answer is put back when the AI gives none.
  var corrected = {};
  var limitIn = function (error) {
    var m = String(error || '').match(/(?:longer than|more than|exceed|maximum(?: of)?|max\.?|up to|at most|limit(?:ed)? to)\s*(\d[\d,.]*)\s*(?:characters|chars|letters)|(\d[\d,.]*)\s*(?:characters|chars)\s*(?:max(?:imum)?|or (?:less|fewer))/i);
    if (!m) { return 0; }
    var n = parseInt(String(m[1] || m[2]).replace(/[,.]/g, ''), 10) || 0;
    return n ? n - Math.max(20, Math.floor(n / 50)) : 0;
  };
  var shorten = function (text, most) {
    var parts = String(text).split(/\n\s*\n/);
    var keep = /relocat|sponsor|visa|work permit|right to work|yours (faithfully|sincerely)|kind regards|best regards|thank you/i;
    var joined = function () { return parts.join('\n\n'); };
    while (joined().length > most && parts.length > 3) {
      var at = -1;
      for (var i = 1; i < parts.length - 2; i += 1) {
        if (!keep.test(parts[i]) && (at < 0 || parts[i].length > parts[at].length)) { at = i; }
      }
      if (at < 0) { break; }
      parts.splice(at, 1);
    }
    var out = joined();
    if (out.length <= most) { return out; }
    var cut = out.slice(0, most), end = cut.lastIndexOf('. ');
    return end > most / 2 ? cut.slice(0, end + 1) : cut;
  };
  var mendRefused = async function (list, out) {
    if (!data.app) { return; }
    // many pages check a box only when it is left (blur): each written box is left once
    list.forEach(function (f) {
      var el = ['text', 'textarea', 'email', 'tel', 'number', 'url'].indexOf(f.type) >= 0 && byId(f.id);
      if (el && el.isConnected && el.value) {
        el.dispatchEvent(new FocusEvent('blur', {bubbles: false}));
        el.dispatchEvent(new FocusEvent('focusout', {bubbles: true, composed: true}));
      }
    });
    // errors appear as the page checks each box; wait for one, or for quiet
    await until(function () {
      return list.some(function (f) {
        var el = byId(f.id);
        return el && el.isConnected && el.value && errorOf(el, f.label);
      });
    }, 500, 40);
    var refused = list.filter(function (f) {
      if (['text', 'textarea', 'email', 'tel', 'number', 'url'].indexOf(f.type) < 0 || corrected[mark(f)] || f.other) { return false; }
      var el = byId(f.id);
      if (!el || !el.isConnected || !el.value || !answers[key(f.label)]) { return false; }
      f.error = errorOf(el, f.label);
      return !!f.error;
    });
    if (!refused.length) { return; }
    note(['The form refused ' + (refused.length === 1 ? '1 answer' : refused.length + ' answers') +
      '. Asking the AI to correct ' + (refused.length === 1 ? 'it' : 'them') + '\u2026'], 'ok');
    var was = refused.map(function (f) {
      var el = byId(f.id), value = el.value;
      corrected[mark(f)] = true;
      f.tried = value;
      put(el, ''); f.value = '';
      return value;
    });
    var errors = refused.map(function (f) { return f.error; });
    var reply = await more(refused);
    await refill(refused, out);
    await quiet(60, 70, 300);
    refused.forEach(function (f, i) {
      var el = byId(f.id);
      delete f.error;
      if (!el || !el.isConnected) { return; }
      if (!el.value) { put(el, was[i]); }
      // still too long for the limit the page gave (no AI, or its answer did not fit):
      // whole paragraphs out of the middle, never the greeting, the visa or the sign-off
      var most = limitIn(errorOf(el, f.label) || errors[i]);
      if (most && el.value.length > most) { put(el, shorten(el.value, most)); }
      meant(el, el.value);  // what Visaly settled on is what the final check expects
    });
    return reply;
  };
  var refill = async function (list, out) {
    var names = {};
    list.forEach(function (f) { delete handled[mark(f)]; names[leftName(f)] = true; });
    var again = await fillAll(list, true);
    out.left = out.left.filter(function (n) { return !names[n]; }).concat(again.left);
    out.reasons = Object.assign({}, out.reasons || {}, again.reasons);
    Object.keys(names).forEach(function (n) {
      if (again.left.indexOf(n) < 0) { delete out.reasons[n]; }
    });
    out.filled += again.filled;
    out.seen = (out.seen || []).concat(again.seen || []);
    out.attached = (out.attached || []).concat(again.attached || []);
    if (again.ledger) { out.ledger = again.ledger; }
    if (again.inventories) { out.inventories = again.inventories; }
    return again;
  };
  // One step of the form: everything Visaly knows first (saved answers, the CV, the rules),
  // then one request for what is still empty, then once more, with the form's real choices,
  // for an answer the form could not take.
  // Required boxes the reader could not make out (drawn in a way it does not know): never a
  // silent gap behind "the form is filled in". Outlined, and listed for the candidate.
  var unread = function (out) {
    deepAll('input, select, textarea').forEach(function (el) {
      if (el.getAttribute('data-visaly-trap') || trap(el)) { return; }  // a honeypot is no question
      var type = (el.type || '').toLowerCase();
      if (el.getAttribute('data-rc') || el.getAttribute('data-visaly-unread') || el.value ||
          ['hidden', 'submit', 'button', 'reset', 'image', 'file', 'password', 'checkbox', 'radio'].indexOf(type) >= 0 ||
          !(el.required || el.getAttribute('aria-required') === 'true') || !shown(el) || el.disabled) { return; }
      var name = String((el.labels && el.labels[0] && words(el.labels[0])) || el.getAttribute('aria-label') ||
        el.getAttribute('placeholder') || el.name || 'a required box').replace(/\s*\*\s*$/, '').trim().slice(0, 70);
      el.setAttribute('data-visaly-unread', '1');
      el.style.outline = '2px solid #f59e0b';
      el.style.outlineOffset = '2px';
      out.left.push(name);
      out.reasons[name] = reasonFor({label: name}, 'unread');
    });
  };
  var step = async function (list, first) {
    trace('step', list.length + (first ? ' first' : ''));
    var out = await fillAll(list, first);
    trace('filled', out.filled + ' missed ' + out.missed.length + ' gone ' + (out.gone || 0));
    out.missed.slice(0, 14).forEach(function (f) {
      var el = f.id >= 0 && byId(f.id), host = el && el.getRootNode && el.getRootNode().host;
      trace('miss', [f.type, String(f.label || '').slice(0, 48), answers[key(f.label)] ? 'has-answer' : 'no-answer',
        f.tried ? 'tried' : '', (f.options || []).length + ' opts',
        el ? el.tagName + '/' + (el.type || '') + '/' + (el.getAttribute('role') || '') + '/len' + String(el.value || '').length +
          '/' + (shown(el) ? 'shown' : 'hidden') + '/' + (el.disabled ? 'disabled' : '') + '/' + (el.readOnly ? 'ro' : '') : 'no-el',
        host ? 'in ' + host.tagName : ''].join('|'));
    });
    unread(out);
    await operate(out);  // a box unread() found, when its question has an answer
    trace('operated');
    await mendProfile(list);
    var open = out.missed.filter(empty);
    trace('open', open.length);
    if (!open.length || !data.app) {
      // every box took an answer: a page that refuses one only says so now (its own error
      // under the box, "cannot be longer than 4000 characters"), so it is put right here too
      trace('mend-refused');
      await mendRefused(list, out);
      await finalCheck(list, out);
      trace('done', out.filled + ' left ' + out.left.length);
      return out;
    }
    note(['Visaly filled in ' + out.filled + (out.filled === 1 ? ' field' : ' fields') + '.',
      'Finding answers for ' + open.length + ' more ' + (open.length === 1 ? 'question' : 'questions') + '\u2026'], 'ok');
    // short questions first, and the ones that need a written answer after them: a slow
    // essay never holds up a yes or no, and one that fails does not take the others with it
    var long = function (f) { return f.type === 'textarea' || !!f.rich; };
    var groups = [open.filter(function (f) { return !long(f); }), open.filter(long)];
    var busyNow = false;
    for (var g = 0; g < groups.length; g += 1) {
      var group = groups[g];
      if (!group.length) { continue; }
      var reply = await more(group);
      trace('refill', group.length);
      var again = await refill(group, out);
      trace('refilled', again.missed.length);
      var misfits = again.missed.filter(function (f) { return f.tried && empty(f); });
      if (misfits.length && reply && !reply.busy) {
        await more(misfits);
        again = await refill(misfits, out);
      }
      if (!reply || reply.busy) {  // asked again later for what is still open
        waiting = waiting.concat(again.missed.filter(function (f) { return !f.tried; }));
      }
      busyNow = busyNow || !!(reply && reply.busy);
    }
    trace('mend-refused');
    await mendRefused(list, out);
    out.waiting = busyNow ? waiting.length : 0;
    trace('final-check');
    await finalCheck(list, out);  // lists required boxes still empty, after putting back
    trace('done', out.filled + ' left ' + out.left.length);
    out.left.slice(0, 20).forEach(function (name) {  // each question left, the answer Visaly had and why
      var f = list.filter(function (x) { return leftName(x) === name; })[0];
      var had = f ? answers[key(f.label)] : '';
      trace('left', [name.slice(0, 80), had ? 'has-answer' : 'no answer',
        String((out.reasons || {})[name] || '').slice(0, 120)].join(' | '));
    });
    return out;
  };
  // A required box that is still empty once Visaly is done (its answer was not kept, or a
  // date picker or menu took nothing): listed for the candidate, never behind "filled"
  var unkept = function (list, out) {
    var waits = waiting.map(mark);
    list.forEach(function (f) {
      var name = leftName(f);
      var needed = f.required || /\*\s*$|\(required\)|\brequired\b|\brequis\b|pflichtfeld|verplicht|obligatori/i.test(String(f.label));
      if (f.other || !needed || ['file', 'password', 'checkbox'].indexOf(f.type) >= 0 || !key(f.label) ||
          out.left.indexOf(name) >= 0 || waits.indexOf(mark(f)) >= 0 || !empty(f)) { return; }
      var el = byId(f.type === 'radio' ? f.id + ':0' : f.id);
      if (!el || !shown(el)) { return; }
      el.style.outline = '2px solid #f59e0b';
      el.style.outlineOffset = '2px';
      out.left.push(name);
      out.reasons[name] = reasonFor(f, answers[key(f.label)] ? 'page' : '');
    });
  };

  // ---- What forms teach Visaly (formlearn.py) --------------------------------------------
  // The step-by-step record: for each question its source and outcome, never its answer.
  // Where each answer came from: 'saved' (prepared with the application) or 'asked' (answered
  // while the form was open); Visaly's own writes are told apart from the candidate's.
  var origin = {};
  Object.keys(answers).forEach(function (k) { origin[k] = 'saved'; });
  var learnFirst = learn;
  learn = function (given) {
    Object.keys(given || {}).forEach(function (l) {
      if (String(given[l] == null ? '' : given[l]).trim()) { origin[key(l)] = 'asked'; }
    });
    learnFirst(given);
  };
  var putFirst = put, writeFirst = write;
  put = function (el, value) { writing = true; try { putFirst(el, value); } finally { writing = false; } };
  write = function (el, text) { writing = true; try { writeFirst(el, text); } finally { writing = false; } };
  var REASONS = [[/not one of its choices|none of its choices/, 'nomatch'], [/did not take/, 'page'],
    [/suggestions/, 'suggest'], [/could not read/, 'unread'], [/only you know/, 'unknown'],
    [/waiting for the AI/, 'busy'], [/not sure of this one/, 'low_confidence'],
    [/AI could not help|did not answer in time/, 'ai_failed'],
    [/no saved answer/, 'no_answer']];
  var reasonCode = function (text) {
    var hit = REASONS.filter(function (r) { return r[0].test(String(text || '')); })[0];
    return hit ? hit[1] : (text ? 'other' : 'no_answer');
  };
  // a box Visaly filled that the candidate then changes: told once, as "changed"
  var watched = new WeakSet();
  var watchChange = function (el, label, type) {
    if (!el || watched.has(el)) { return; }
    watched.add(el);
    var told = function (e) {
      if (!e.isTrusted || writing) { return; }
      el.removeEventListener('change', told, true);
      ask('/seen', {app: data.app, url: location.href,
        fields: [{label: label, type: type, outcome: 'changed', source: 'candidate'}]});
    };
    el.addEventListener('change', told, true);
  };
  var episode = function (seenNow, list, done) {
    return seenNow.map(function (s) {
      var k = key(s.label), out = Object.assign({}, s);
      var f = list.filter(function (x) { return String(x.label || '').slice(0, 300) === s.label; })[0];
      var name = String(s.label).replace(/^\*|\*\s*$/g, '').trim().slice(0, 70);
      var refused = Object.keys(corrected).some(function (m) { return m.split(':')[1] === k; });
      if (s.left) {
        out.outcome = 'left'; out.source = 'none'; out.reason = reasonCode(done.reasons[name]);
      } else if (answers[k]) {
        out.outcome = refused ? 'refused' : 'filled'; out.source = origin[k] || 'saved';
        if (refused) { out.reason = 'page_error'; }
        if (f && f.type !== 'radio' && f.type !== 'dateparts') { watchChange(byId(f.id), s.label, s.type); }
      } else {
        out.outcome = f && f.value ? 'kept' : 'skip';  // an optional question nobody answered
        out.source = 'none';
      }
      return out;
    });
  };
  // A site where the CV did not go in on earlier forms (trait upload_wait): a little longer
  // before the first file goes in.
  var uploadWaited = false;
  var learnedWait = async function () {
    // Justified fixed wait: this site was learned to drop files attached in
    // its first seconds and gives no signal when it is ready, so the wait is
    // the lesson. Once per form, only where it was learned.
    if (data.upload_wait && !uploadWaited) { uploadWaited = true; await wait(4000); }
  };
  // The operator: a required box the reader could not read (unread above) whose question has
  // an answer. A recipe kept for its kit is tried first; else the AI gets a numbered snapshot
  // of the nodes around it (no values, no scripts) and answers with at most six steps of a
  // fixed language, checked by Visaly. Each step needs its node there and drawn; the box is
  // read back at the end. Anything that does not hold leaves the box to the candidate.
  // Never a password, code, robot check or file.
  var OP_NEVER = /password|passphrase|passwort|mot de passe|passcode|pass code|\bpin\b|\botp\b|\bmfa\b|one.time|verification code|security code|authentication code|recovery code|backup code|sms code|email code|security (answer|question)|captcha|robot|human|\bbot\b|sign.?in|log.?in|upload|attach|\bfile\b|resume|\bcv\b|consent|declaration|declare|certify|acknowledge|\bagree\b|terms|talent pool|background check|payment|card number|\bcvv\b|bank|sort code|iban|assessment|\btests?\b|coding|work sample|case study|date of birth|\bdob\b/i;
  // Aligned with formlearn.NEVER_PRESS: a learned/imported recipe can
  // never press Next/Review/Continue or anything that sends/agrees.
  var OP_PRESS_NEVER = /\b(next|review|continue|proceed|finish|complete|confirm|agree|consent|declare|certify|acknowledge|accept|submit|send|apply|pay|payment|sign|weiter|suivant|volgende|siguiente|bewerben|postuler|absenden|senden|envoyer|enviar)\b|check (your )?(answers|application)|save and continue|password|passphrase|passwort|mot de passe|\botp\b|\bmfa\b|verification code|security code|recovery code|backup code|sms code|email code|security (answer|question)|captcha|terms|talent pool|background check|assessment|\btests?\b|coding|work sample|case study/i;
  var opName = function (el) {  // as unread() names it
    return String((el.labels && el.labels[0] && words(el.labels[0])) || el.getAttribute('aria-label') ||
      el.getAttribute('placeholder') || el.name || 'a required box').replace(/\s*\*\s*$/, '').trim().slice(0, 70);
  };
  var opShown = function (el) {
    if (!el.getBoundingClientRect) { return false; }
    var box = el.getBoundingClientRect(), style = getComputedStyle(el);
    return box.width > 0 && box.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
  };
  var opNodes = function (el) {
    var root = el;
    for (var i = 0; i < 5 && root.parentElement && root.parentElement !== document.body; i += 1) {
      var up = root.parentElement;
      var others = [].slice.call(up.querySelectorAll('input:not([type=hidden]), select, textarea'))
        .filter(function (x) { return x !== el; });
      if (others.length || up.querySelectorAll('*').length > 60) { break; }
      root = up;
    }
    var all = [root].concat([].slice.call(root.querySelectorAll('*'))).filter(function (n) {
      return !n.ownerSVGElement && !/^(script|style|noscript|template|iframe|object|embed)$/i.test(n.tagName);
    }).slice(0, 40);
    return all.indexOf(el) >= 0 ? all : null;
  };
  var opPrefix = function (c) {
    return String(c || '').toLowerCase().replace(/[0-9].*$/, '').replace(/[^a-z_-]/g, '').replace(/[-_]+$/, '').slice(0, 20);
  };
  var opSnap = function (nodes, el) {
    return nodes.map(function (n) {
      var tag = n.tagName.toLowerCase().replace(/[^a-z0-9-]/g, '').slice(0, 30), aria = {};
      [].slice.call(n.attributes).forEach(function (a) {
        if (/^aria-[a-z]{2,20}$/.test(a.name) && a.name !== 'aria-valuenow' && a.name !== 'aria-valuetext') {
          aria[a.name] = String(a.value).replace(/\s+/g, ' ').trim().slice(0, 60);
        }
      });
      var own = [].slice.call(n.childNodes).filter(function (c) { return c.nodeType === 3; })
        .map(function (c) { return c.textContent; }).join(' ').replace(/\s+/g, ' ').trim();
      var boxy = /^(input|textarea|select)$/.test(tag);
      return {tag: tag, role: String(n.getAttribute('role') || '').toLowerCase().replace(/[^a-z]/g, '').slice(0, 20),
        type: (boxy || tag === 'button') ? String(n.type || '').toLowerCase().replace(/[^a-z]/g, '').slice(0, 20) : '',
        aria: aria, text: boxy ? '' : own.slice(0, 60),
        title: String(n.getAttribute('title') || '').replace(/\s+/g, ' ').trim().slice(0, 60),
        cls: String(typeof n.className === 'string' ? n.className : '').split(/\s+/).filter(Boolean).slice(0, 3)
          .map(function (c) { return c.slice(0, 30); }),
        parent: nodes.indexOf(n.parentElement), hidden: !opShown(n), target: n === el,
        readonly: !!(n.readOnly || n.disabled)};
    });
  };
  // the control's kit: its structure, never its words (formlearn.kit_of works it out the same way)
  var opKit = function (snap) {
    var depth = function (i) { var d = 0; while (snap[i].parent >= 0 && d < 40) { i = snap[i].parent; d += 1; } return d; };
    var sig = snap.map(function (n, i) {
      return [n.tag, n.role, n.type, opPrefix(n.cls[0]), depth(i)].join(':');
    }).join(';');
    var fnv = function (seed) {
      var h = seed >>> 0;
      for (var i = 0; i < sig.length; i += 1) { h = Math.imul(h ^ sig.charCodeAt(i), 16777619) >>> 0; }
      return ('0000000' + h.toString(16)).slice(-8);
    };
    return fnv(0x811c9dc5) + fnv(0x9747b28c);
  };
  var opPress = function (n) {
    // H8 + round-2 C7: revalidate every recipe step on the live page —
    // label, title, aria, type and role — before pressing. A consent
    // toggle and a submit/next/review control are never pressed.
    var said = [words(n), n.getAttribute('aria-label') || '',
      n.getAttribute('title') || '', elLabel(n)].join(' ');
    if (sends(n) || submitLike(n) || OP_PRESS_NEVER.test(said) ||
        declarationKind(said) ||
        /^(submit|image|reset|password|file)$/i.test(n.type || '') ||
        (n.tagName === 'A' && n.getAttribute('href') && n.getAttribute('href') !== '#')) {
      return false;
    }
    n.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));
    n.dispatchEvent(new MouseEvent('mousedown', {bubbles: true, cancelable: true, button: 0}));
    n.dispatchEvent(new MouseEvent('mouseup', {bubbles: true, cancelable: true, button: 0}));
    n.click();
    return true;
  };
  var opHolds = function (n, want) {
    var w = key(want), said = key(/^(INPUT|TEXTAREA|SELECT)$/.test(n.tagName) ? n.value : words(n));
    return !!w && (said === w || said.indexOf(w) >= 0);
  };
  var opRun = async function (steps, nodes, el, want) {
    for (var s = 0; s < steps.length; s += 1) {
      var st = steps[s] || {}, n = nodes[st.index];
      if (!n || !n.isConnected) { return false; }
      if (st.do === 'wait_for') {
        await until(function () { return opShown(n); }, 3000, 40);
        if (!opShown(n)) { return false; }
        continue;
      }
      if (st.do === 'verify_value') { if (!opHolds(n, want)) { return false; } continue; }
      if (!opShown(n)) { return false; }  // each step's node is there and drawn
      if (st.do === 'click' || st.do === 'toggle') {
        if (!opPress(n)) { return false; }
      } else if (st.do === 'type' && st.text === 'ANSWER') {
        if (n.readOnly || n.disabled || /^(password|file|hidden)$/i.test(n.type || '') ||
            OP_NEVER.test(String(n.getAttribute('aria-label') || '') + ' ' +
              String(n.getAttribute('placeholder') || '') + ' ' + String(n.name || ''))) {
          return false;
        }
        if (n.tagName === 'INPUT' || n.tagName === 'TEXTAREA') { put(n, want); }
        else if (n.isContentEditable) { write(n, want); } else { return false; }
      } else if (st.do === 'select_option') {
        var text = st.option === 'ANSWER' ? want : st.option;
        if (OP_PRESS_NEVER.test(String(text)) || declarationKind(String(text))) {
          return false;
        }
        var picks = [n].concat([].slice.call(n.querySelectorAll('*'))).filter(function (x) {
          return opShown(x) && key(words(x)) === key(text);
        });
        if (!picks.length || !opPress(picks[picks.length - 1])) { return false; }  // the innermost
      } else { return false; }
      await quiet(40, 60, 250);  // the step's own redraw, or the old cap
    }
    await until(function () { return opHolds(el, want); }, 300, 30);
    return opHolds(el, want);
  };
  // Self-healing selectors (Bit 23): a redesign changes a recipe's kit, so
  // the exact recipe stops matching. Re-find the control by label, kind and
  // neighbourhood, remap the recipe's steps onto the new nodes, run only on
  // a confident unambiguous match, and let the read-back in opRun verify.
  // Sensitive/payment/signature/declaration boxes never heal; a tie or a
  // weak match parks with plain words. Mirrors src/ja/heal.py.
  var HEAL_NEVER = /password|passphrase|passwort|mot de passe|passcode|\bpin\b|\botp\b|\bmfa\b|verification code|security code|authentication code|recovery code|backup code|sms code|email code|security (answer|question)|captcha|robot|sign.?in|log.?in|signature|sign here|payment|card number|credit card|\bcvv\b|bank|sort code|iban|tax|national insurance|declaration|declare|consent|\bagree\b|certify|acknowledge|talent pool|background check|assessment|\btests?\b|coding|work sample|case study|date of birth|\bdob\b|upload|attach|\bfile\b|resume|\bcv\b/i;
  var healTokens = function (s) {
    var out = {}; key(s).split(' ').forEach(function (w) { if (w.length > 1) { out[w] = 1; } });
    return out;
  };
  var healLabel = function (a, b) {
    a = key(a); b = key(b);
    if (!a || !b) { return 0; }
    if (a === b) { return 1; }
    var ta = healTokens(a), tb = healTokens(b), both = 0, all = {};
    Object.keys(ta).forEach(function (w) { all[w] = 1; if (tb[w]) { both += 1; } });
    Object.keys(tb).forEach(function (w) { all[w] = 1; });
    var score = both / Math.max(1, Object.keys(all).length);
    if (a.indexOf(b) >= 0 || b.indexOf(a) >= 0) { score = Math.max(score, 0.8); }
    return score;
  };
  var healScore = function (identity, mine) {
    if (!identity || (identity.kind && identity.kind !== mine.kind)) { return 0; }
    var label = healLabel(identity.label, mine.label);
    if (label < 0.5) { return label * 0.5; }
    var total = 0.55 * label + 0.15 + 0.06;
    var want = (identity.neighbours || []).map(key), got = mine.neighbours.map(key);
    if (want.length) {
      var hit = want.filter(function (w) { return got.indexOf(w) >= 0; }).length;
      total += 0.12 * hit / Math.max(want.length, got.length, 1);
    } else { total += 0.06; }
    return total;
  };
  var healRemap = function (steps, oldNodes, snap) {
    if (!steps || !oldNodes) { return null; }
    var out = [];
    for (var s = 0; s < steps.length; s += 1) {
      var old = oldNodes[steps[s].index];
      if (!old) { return null; }
      var scored = snap.map(function (n, i) {
        if (n.tag !== old.tag) { return [0, i]; }
        var points = 0;
        if (old.role && n.role === old.role) { points += 0.25; }
        if (old.type && n.type === old.type) { points += 0.2; }
        if (old.target && n.target) { points += 0.35; }
        if (old.text && key(n.text) === key(old.text)) { points += 0.35; }
        var oc = (old.cls || []).map(opPrefix), nc = (n.cls || []).map(opPrefix);
        if (oc.some(function (c) { return c && nc.indexOf(c) >= 0; })) { points += 0.15; }
        return [points, i];
      }).sort(function (a, b) { return b[0] - a[0]; });
      if (!scored.length || scored[0][0] < 0.35) { return null; }
      if (scored.length > 1 && scored[0][0] - scored[1][0] < 0.1 &&
          !(old.target && snap[scored[0][1]].target)) { return null; }
      var step = {}; Object.keys(steps[s]).forEach(function (k) { step[k] = steps[s][k]; });
      step.index = scored[0][1]; out.push(step);
    }
    return out.length ? out : null;
  };
  var healFind = function (kit, name, kind, snap) {
    if (HEAL_NEVER.test(name)) {
      return {words: 'this box is one Visaly never works out by itself: fill it in yourself'};
    }
    var mine = {label: name, kind: kind,
      neighbours: snap.filter(function (n) { return n.text; }).map(function (n) { return n.text; })};
    var scored = Object.keys(data.recipes || {}).filter(function (k) { return k !== kit; })
      .map(function (k) { return [healScore((data.recipes[k] || {}).identity, mine), k]; })
      .filter(function (x) { return x[0] > 0; })
      .sort(function (a, b) { return b[0] - a[0]; });
    if (!scored.length) { return null; }
    var best = scored[0], margin = best[0] - (scored.length > 1 ? scored[1][0] : 0);
    if (best[0] < 0.78) {
      return {words: 'the site has changed and Visaly could not be sure it found ' +
        'the same box: fill it in yourself'};
    }
    if (margin < 0.08) {
      return {words: 'the site has changed and two boxes now look alike, so Visaly ' +
        'could not be sure which one this is: fill it in yourself'};
    }
    var recipe = data.recipes[best[1]];
    var steps = healRemap(recipe.steps, recipe.nodes, snap);
    if (!steps) {
      return {words: 'the site has changed and Visaly could not be sure it found ' +
        'the same box: fill it in yourself'};
    }
    return {oldKit: best[1], steps: steps, identity: mine};
  };
  var operate = async function (out) {
    if (!data.app) { return; }
    var boxes = deepAll('[data-visaly-unread="1"]').filter(function (el) {
      return !el.getAttribute('data-visaly-op');
    }).slice(0, 3);
    var told = [];
    for (var b = 0; b < boxes.length; b += 1) {
      var el = boxes[b];
      el.setAttribute('data-visaly-op', '1');
      var name = opName(el), nodes = opNodes(el);
      if (OP_NEVER.test(name) || /^(password|file|hidden)$/i.test(el.type || '') || !nodes) { continue; }
      var snap = opSnap(nodes, el), kit = opKit(snap);
      var kind = el.readOnly || el.tagName === 'SELECT' || snap.some(function (n) {
        return n.role === 'option' || n.role === 'radio';
      }) ? 'choice' : 'text';
      var want = answers[key(name)];
      if (!want) {  // asked as any other question: the answer bank, the standing answers, the AI
        var choices = snap.filter(function (n) { return n.text && !n.target && key(n.text) !== key(name); })
          .map(function (n) { return n.text; }).slice(0, 40);
        var said = await askAI('/answer/' + data.app, {fields: [{label: name, type: kind === 'choice' ? 'select' : 'text',
          options: kind === 'choice' ? choices : [], required: true}]}, 200);
        learn(said && said.answers);
        want = answers[key(name)];
      }
      var record = {label: name, type: kind === 'choice' ? 'select' : 'text', kit: kit, required: true, attempts: 0};
      var done = false, how = 'none', healWords = '';
      if (want) {
        var recipe = (data.recipes || {})[kit];
        if (recipe && recipe.steps) {
          record.attempts += 1;
          done = await opRun(recipe.steps, nodes, el, want);
          how = 'learned';
          await ask('/operated/' + data.app, {kit: kit, ok: done, used: 'recipe', host: location.hostname});
        }
        if (!done) {  // Bit 23: heal a redesigned kit before asking the AI
          var healed = healFind(kit, name, kind, snap);
          if (healed && healed.steps) {
            record.attempts += 1;
            done = await opRun(healed.steps, nodes, el, want);
            how = 'learned';
            await ask('/operated/' + data.app, {kit: kit, old_kit: healed.oldKit, ok: done,
              used: 'healed', steps: healed.steps, identity: healed.identity,
              nodes: snap, kind: kind, host: location.hostname});
            if (!done) {
              healWords = 'the site has changed and Visaly could not be sure it ' +
                'found the same box: fill it in yourself';
            }
          } else if (healed && healed.words) { healWords = healed.words; }
        }
        if (!done) {
          note(['Working out a box Visaly cannot read, with the AI…'], 'ok');
          var plan = await askAI('/operate/' + data.app, {label: name, kind: kind, answer: want, nodes: snap,
            kit: kit, host: location.hostname}, 200);
          if (plan && plan.steps && plan.steps.length) {
            record.attempts += 1;
            done = await opRun(plan.steps, nodes, el, want);
            how = 'model';
            await ask('/operated/' + data.app, {kit: kit, ok: done, used: 'ai', host: location.hostname});
          }
        }
      }
      if (done) {
        el.style.outline = '';
        out.left = out.left.filter(function (n) { return n !== name; });
        delete out.reasons[name];
        out.filled += 1;
      }
      record.source = done ? how : 'none';
      record.outcome = done ? 'filled' : 'left';
      record.left = !done;
      record.reason = done ? '' : healWords ? 'heal_parked' : want ? 'operator_failed' : 'unread';
      if (!done && healWords) { out.reasons[name] = healWords; }
      told.push(record);
    }
    if (told.length) { ask('/seen', {app: data.app, url: location.href, fields: told}); }
  };
  // A box the card names, found again for a click on its name
  var goTo = function (name, attr) {
    return deepAll('[' + attr + ']').filter(function (x) { return x.getAttribute(attr) === name; })[0] || null;
  };
  // Questions about someone else (a referee, an emergency contact, a manager to contact):
  // the candidate's own name, email, phone or address never goes there, whatever the label.
  var OTHER_WHY = 'about another person: only you can give their details';
  var CONTACT = /\b(name|first name|last name|surname|full name|e ?mail|phone|mobile|telephone|tel|address|street|city|town|post ?code|zip( code)?|linkedin)\b/;
  var OTHER_LABEL = /\breferee|\breference s?\b.{0,20}\b(name|e ?mail|phone|mobile|telephone|address|contact)|\bemergency\b|\bnext of kin\b|\bguardian|\bspouse\b|\breferr(er|ing|ed you)\b|\b(manager|supervisor)( s)?\b.{0,20}\b(name|e ?mail|phone|mobile|telephone|address|contact)/;
  var OTHER_SECTION = /\breferee|^references?\b|\b(professional|personal|character|employment|work) references?\b|\breference (\d|one|two|three|details|contact|information)\b|\bemergency contact|\bnext of kin\b|\b(manager|supervisor)( s)? (details|contact|information)\b|\bcontact (details )?(of|for) (your )?(manager|supervisor|referee)/;
  var aboutOther = function (f) {
    if (f.other !== undefined) { return f.other; }
    var k = key(f.label);
    f.other = !!k && CONTACT.test(k) && (OTHER_LABEL.test(k) || OTHER_SECTION.test(key(context(f).section || '')));
    return f.other;
  };
  // left empty and listed, never filled from the candidate's own answers, never asked of the
  // AI, and what the candidate types there is never kept as their own answer
  var otherPerson = function (f, el, done) {
    if (['file', 'checkbox', 'radio', 'password', 'dateparts'].indexOf(f.type) >= 0 || !aboutOther(f)) { return false; }
    if (f.value) { return true; }  // given already (by the candidate): left as it is
    var section = context(f).section || '';
    var name = leftName(f) + (section && !OTHER_LABEL.test(key(f.label)) ? ' (' + section.slice(0, 40) + ')' : '');
    done.left.push(name);
    done.reasons[name] = OTHER_WHY;
    if (el) {
      el.style.outline = '2px solid #f59e0b';
      el.style.outlineOffset = '2px';
      el.setAttribute('data-visaly-goto', name);
    }
    return true;
  };
  // What Visaly's reply said beyond the answers: which ones the AI wrote (marked on the page
  // for the candidate to check) and why a question is left to the candidate.
  var aiWrote = {}, aiWhy = {}, bestGuess = {};  // Bit 18: AI best guesses, warned about explicitly
  (data.ai || []).forEach(function (label) { aiWrote[key(label)] = true; });
  var heard = function (reply) {
    var from = (reply && reply.sources) || {};
    Object.keys((reply && reply.answers) || {}).forEach(function (label) {
      aiWrote[key(label)] = from[label] === 'model' || from[label] === 'best-guess';
      if (from[label] === 'best-guess') { bestGuess[key(label)] = label; }
    });
    Object.keys((reply && reply.why) || {}).forEach(function (label) { aiWhy[key(label)] = String(reply.why[label]); });
  };
  // The final check, once a step is filled: every box Visaly wrote is read again. A value the
  // page wiped or changed while it redrew is written once more; one the page still changes is
  // listed for the candidate, never counted as filled. Required boxes still empty and boxes
  // that show the page's own error are listed too: never "The form is filled in" over them.
  var intended = new Map();  // box -> what Visaly wrote there
  // boxes the candidate typed in themselves (their keys; Visaly's own writing presses none):
  // what they wrote is theirs, never written over or marked as the AI's
  var keyed = new WeakSet();
  document.addEventListener('keydown', function (e) { if (e.isTrusted && e.target) { keyed.add(e.target); } }, true);
  var meant = function (el, value) {
    if (el && value !== undefined && value !== null && String(value) !== '') { intended.set(el, String(value)); }
  };
  var CHANGED = 'the page changed Visaly’s answer: check it and put it right';
  var agrees = function (el, want) {
    var now = String(el.value == null ? '' : el.value);
    if (el.tagName === 'SELECT') {
      var on = el.selectedOptions && el.selectedOptions[0];
      return now === want || (!!on && key(on.text) === key(want));
    }
    var fold = function (s) { return String(s).toLowerCase().normalize('NFKD').replace(/[^\p{L}\p{N}]/gu, ''); };
    if (fold(now) === fold(want)) { return true; }
    var dn = now.replace(/\D/g, ''), dw = String(want).replace(/\D/g, '');
    if (el.type === 'tel' && dn.length >= 7 && dw.length >= 7 && dn.slice(-9) === dw.slice(-9)) { return true; }
    var a = dateOf(now), b = dateOf(want);
    if (a && b && a.year === b.year && a.month === b.month && a.day === b.day) { return true; }
    return now.trim() !== '' && !isNaN(Number(now)) && !isNaN(Number(want)) && Number(now) === Number(want);
  };
  var boxesOf = function (f) {
    if (f.type === 'dateparts') {
      return ['day', 'month', 'year'].map(function (p) { return f.parts[p] !== undefined && byId(f.parts[p]); }).filter(Boolean);
    }
    return [byId(f.type === 'radio' ? f.id + ':0' : f.id)].filter(Boolean);
  };
  var listFor = function (out, f, el, why, wasFilled) {
    var name = leftName(f);
    if (out.left.indexOf(name) >= 0) { return; }
    out.left.push(name);
    out.reasons[name] = why;
    if (wasFilled) { out.filled = Math.max(0, out.filled - 1); }
    if (el) {
      el.style.outline = '2px solid #f59e0b';
      el.style.outlineOffset = '2px';
      el.setAttribute('data-visaly-goto', name);
    }
  };
  // Completeness accounting (Bit 2): three inventories of the step as it now
  // stands, reconciled. Anything one inventory sees and another misses, a
  // closed component, a frame from another site, a signature pad: parked for
  // the candidate with a plain reason, never a silent skip behind "filled".
  var accountStep = function (list, out) {
    try {
      var filled = list.filter(function (f) { return !empty(f); })
        .map(function (f) { return f.label; });
      var leftReasons = {};
      out.left.forEach(function (n) { if (out.reasons && out.reasons[n]) { leftReasons[n] = out.reasons[n]; } });
      var got = ledgerCheck({filled: filled, reasons: leftReasons});
      out.ledger = got.summary;
      out.inventories = got.inventories;
      lastLedger = got.summary;
      got.parked.forEach(function (item) {
        if (!out.left.some(function (n) { return key(n) === key(item.label); })) {
          out.left.push(item.label);
          out.reasons[item.label] = item.reason;
        }
      });
      trace('ledger', JSON.stringify(got.summary.counts) +
        ' parked ' + got.parked.length);
    } catch (error) {
      // C3: accounting that fails blocks ready/submit, never passes silently
      trace('ledger-failed', String(error).slice(0, 80));
      lastLedger = {counts: {}, parked: [], required_unaccounted: [],
                    filled_ok: false, submit_ok: false, failed: true};
      out.ledger = lastLedger;
      var msg = 'Visaly could not check every box on this form';
      if (out.left.indexOf(msg) < 0) {
        out.left.push(msg);
        out.reasons[msg] = 'check every box yourself before you submit';
      }
    }
  };
  // Guided mode (Bit 13): the unreadable remainder, one box at a time.
  // The card names the exact box, an outline shows where it is (the element
  // itself, in this page — nothing is injected into another site's frame),
  // the candidate fills it once, and a fresh ledger verifies. Skip or
  // timeout leaves the box parked honestly. Signature and sensitive
  // (payment/bank/password) boxes are never guided into: the ledger marks
  // assistable, and only those are offered.
  var guidedResults = [];
  var guideFingerprint = function (item) {
    var rect = item.rect || {};
    var shape = [item.type || '', item.role || '', item.kit_hint || '',
      Math.floor((rect.width || 0) / 40) + 'x' + Math.floor((rect.height || 0) / 20)].join('|');
    var h1 = 0x811c9dc5, h2 = 0x01000193;
    for (var i = 0; i < shape.length; i += 1) {
      h1 = Math.imul(h1 ^ shape.charCodeAt(i), 0x01000193) >>> 0;
      h2 = Math.imul(h2 ^ (shape.charCodeAt(i) + i), 0x85ebca6b) >>> 0;
    }
    return ('0000000' + h1.toString(16)).slice(-8) + ('0000000' + h2.toString(16)).slice(-8);
  };
  var guideHighlight = function (item) {
    var old = document.getElementById('visaly-guide-ring');
    if (old) { old.remove(); }
    var el = item.id && document.querySelector(
      '[data-visaly-ledger="' + String(item.id).replace(/"/g, '') + '"]');
    if (!el) { return null; }
    var still = false;
    try { still = window.matchMedia('(prefers-reduced-motion: reduce)').matches; }
    catch (e) { still = false; }
    el.scrollIntoView({block: 'center', behavior: still ? 'auto' : 'smooth'});
    var ring = document.createElement('div');
    ring.id = 'visaly-guide-ring';
    ring.setAttribute('aria-hidden', 'true');
    var place = function () {
      var r = el.getBoundingClientRect();
      ring.setAttribute('style', 'all:initial;position:fixed;z-index:2147483646;' +
        'pointer-events:none;border:3px solid #0f766e;border-radius:10px;' +
        'box-shadow:0 0 0 4px rgba(15,118,110,.25);left:' + (r.left - 5) + 'px;top:' +
        (r.top - 5) + 'px;width:' + (r.width + 4) + 'px;height:' + (r.height + 4) + 'px;');
    };
    place();
    document.body.appendChild(ring);
    var follow = setInterval(place, 400);
    return {clear: function () { clearInterval(follow); ring.remove(); }};
  };
  var guideMode = async function (leftNames, reasons) {
    var queueItems = ((lastLedger && lastLedger.parked) || [])
      .filter(function (item) { return item.assistable; })
      .sort(function (a, b) { return (b.required ? 1 : 0) - (a.required ? 1 : 0); });
    var before = lastLedger;
    for (var i = 0; i < queueItems.length; i += 1) {
      var item = queueItems[i];
      var ring = guideHighlight(item);
      var named = item.label && item.label.indexOf('another site') < 0 &&
        item.label.indexOf('without a name') < 0 ? '"' + item.label + '"' : 'the highlighted box';
      var choice = await new Promise(function (resolve) {
        var timer = setTimeout(function () { resolve('skip'); }, 5 * 60 * 1000);
        var done = function (what) { clearTimeout(timer); resolve(what); };
        note([(queueItems.length > 1 ? 'Box ' + (i + 1) + ' of ' + queueItems.length + ': ' : '') +
              'Visaly cannot read ' + named + '.',
          'It is outlined on the page. Click it and fill it in yourself, then ' +
          'press \u201cI\u2019ve filled it\u201d and Visaly will check. Nothing is sent.'],
          'warn', {actions: [
            {label: 'I\u2019ve filled it', primary: true, id: 'guide-done',
             fn: function () { done('done'); }},
            {label: 'Skip this box', id: 'guide-skip',
             fn: function () { done('skip'); }},
            {label: 'Stop guiding', id: 'guide-stop',
             fn: function () { done('stop'); }}],
            next: 'Skipping leaves it on your list, honestly parked.'});
      });
      if (ring) { ring.clear(); }
      if (choice === 'stop') { break; }
      if (choice !== 'done') {
        guidedResults.push({label: item.label, ok: false, outcome: 'skipped',
                            fingerprint: guideFingerprint(item)});
        continue;
      }
      // verify from a fresh ledger: the target must no longer park
      // unaccounted; a different box changing is a mismatch, re-parked
      var got = ledgerCheck({filled: [], reasons: reasons || {}});
      var after = got.summary;
      var stillParked = (after.parked || []).some(function (p) {
        return key(p.label) === key(item.label) &&
          ['uninspectable', 'unread', 'disagreement'].indexOf(p.reason_code) >= 0;
      });
      var changed = (before.parked || []).some(function (p) {
        return !(after.parked || []).some(function (q) {
          return key(q.label) === key(p.label) && q.reason_code === p.reason_code;
        });
      });
      var ok = !stillParked;
      guidedResults.push({label: item.label, ok: ok,
        outcome: ok ? 'filled-by-candidate-assisted' : changed ? 'mismatch' : 'unchanged',
        fingerprint: guideFingerprint(item)});
      lastLedger = after;
      before = after;
      if (ok) {
        leftNames = leftNames.filter(function (n) { return key(n) !== key(item.label); });
        note(['Checked: that box is accounted for now.',
          i + 1 < queueItems.length ? 'On to the next box Visaly cannot read.'
            : 'That was the last box Visaly could not read.'], 'ok');
        await wait(700);
      } else {
        note([changed ? 'That box still looks empty to Visaly.'
                      : 'That box still looks empty to Visaly.',
          'A different box may have changed. It stays on your list: check the ' +
          'highlighted box, or leave it for yourself before you submit.'], 'warn');
        await wait(1000);
      }
    }
    report(0, [], leftNames, reasons || {}, {more: true});
    tellSurvival({filled_labels: [], left: leftNames, reasons: reasons || {},
      ledger: lastLedger, guided: guidedResults,
      account_confirmed: accountConfirmed});
  };
  var finalCheck = async function (list, out) {
    var off = function () {
      return list.filter(function (f) {
        return !f.other && boxesOf(f).some(function (el) {
          return el.isConnected && intended.has(el) && !keyed.has(el) && !agrees(el, intended.get(el));
        });
      });
    };
    var bad = off();
    if (bad.length) {  // written once more, then given a moment to settle
      bad.forEach(function (f) {
        boxesOf(f).forEach(function (el) {
          if (intended.has(el) && !agrees(el, intended.get(el))) { try { put(el, intended.get(el)); } catch (e) { /* gone */ } }
        });
      });
      await wait(700);  // settle: a page that keeps rewriting does so again within a beat
      bad = off();
    }
    bad.forEach(function (f) { listFor(out, f, boxesOf(f)[0], CHANGED, true); });
    unkept(list, out);  // required boxes still empty
    list.forEach(function (f) {  // boxes with an answer that show the page's own error
      if (f.other || ['file', 'password'].indexOf(f.type) >= 0 || !key(f.label) || empty(f)) { return; }
      var el = boxesOf(f)[0];
      if (!el || !el.isConnected || !shown(el)) { return; }
      var error = errorOf(el, f.label);
      if (error) { listFor(out, f, el, 'the form shows an error here: ' + error.slice(0, 140), intended.has(el)); }
    });
    markAI(list, out);
    accountStep(list, out);
  };
  // Boxes filled with an answer the AI wrote: a quiet blue dashed outline and a note on hover,
  // and their names on the card, for the candidate to check. Never the candidate's own answers.
  var AI_TITLE = 'Written by the AI: check it before you submit';
  var markAI = function (list, out) {
    list.forEach(function (f) {
      var k = key(f.label), want = answers[k];
      if (!aiWrote[k] || !want || f.other || f.type === 'dateparts' || out.left.indexOf(leftName(f)) >= 0 || empty(f)) { return; }
      var el = boxesOf(f)[0];
      if (!el || keyed.has(el)) { return; }
      var ok;
      if (f.type === 'radio') {
        ok = (f.options || []).some(function (o, i) { return isOn(byId(f.id + ':' + i)) && key(o) === key(want); });
        el = el.closest('fieldset, [role=radiogroup], [role=group]') || el;
      } else if (f.type === 'listbox') {
        ok = fitsFor(f.label, want)(shownValue(el));
      } else if (f.type === 'checkbox') {
        ok = !!el.checked;
      } else if (f.rich) {
        ok = key(words(el)) === key(want);
      } else {
        ok = agrees(el, intended.has(el) ? intended.get(el) : want);
      }
      if (!ok) { return; }
      el.style.outline = '2px dashed #3b82f6';
      el.style.outlineOffset = '2px';
      el.setAttribute('title', AI_TITLE);
      el.setAttribute('data-visaly-ai', leftName(f));
    });
  };
  var aiNow = function () {
    var names = deepAll('[data-visaly-ai]').filter(function (x) {
      return x.isConnected && x.getAttribute('data-visaly-left') === null;
    }).map(function (x) { return x.getAttribute('data-visaly-ai'); });
    return names.filter(function (n, i) { return n && names.indexOf(n) === i; });
  };

  note(['Visaly is filling in the form…'], 'ok');
  marks(fields);
  var fillFrom = Date.now();
  var result = await step(fields, true);
  // Conditional rounds (Bit 7): an answer can reveal questions on this same
  // step (sponsorship -> details). Look again and fill what appeared, until
  // the step stops changing, before the card says how it ended.
  for (var round = 0; round < 3; round += 1) {
    var nowFields = marks(inspect());
    var freshFields = nowFields.filter(function (f) {
      return key(f.label || f.type) && !handled[mark(f)] && f.type !== 'password';
    });
    if (!freshFields.length) { break; }
    var moreResult = await step(freshFields, false);
    result.filled += moreResult.filled;
    result.attached = result.attached.concat(moreResult.attached || []);
    result.left = result.left.filter(function (n) {
      return moreResult.left.indexOf(n) < 0;
    }).concat(moreResult.left);
    Object.assign(result.reasons || {}, moreResult.reasons || {});
    result.seen = (result.seen || []).concat(moreResult.seen || []);
    result.ledger = moreResult.ledger || result.ledger;
    result.inventories = moreResult.inventories || result.inventories;
    fields = nowFields;
  }
  recordStep(fields, result, Date.now() - fillFrom);
  var timing = {find_ms: fillFrom - started, fill_ms: Date.now() - fillFrom,
    total_ms: Date.now() - started,
    slow: fillFrom - started > 8000 || Date.now() - fillFrom > 20000};
  trace('timing', JSON.stringify(timing));
  var filled = result.filled, attached = result.attached, left = result.left;
  var needsCv = result.needsCv;

  // Later questions and survival (Bit 22): a follow-up that appears after an
  // answer, the next step the candidate moves to, an SPA route change, a
  // page that replaces its boxes or its body, a back/forward-cache restore.
  // Filled as they appear; what was filled or typed before is left alone.
  // The watcher is bounded (four hours, heartbeat slowing after half an
  // hour), cleans up after itself, and says plainly when Visaly on this
  // computer stops answering instead of leaving a green card behind.
  var rounds = 0, busy = false, laterTimer = null, laterWatch = null, laterFrom = Date.now();
  var lastRoute = location.href, beatAt = 0, beatFails = 0, disconnected = false;
  var claimedByOther = false, noteBeforeDisconnect = null;
  var scheduleLater = function (ms) {
    if (laterTimer) { clearTimeout(laterTimer); }
    laterTimer = setTimeout(later, ms);
  };
  var wakeLater = function () {
    if (!globalThis.visalySurvival || !globalThis.visalySurvival.alive) { return; }
    if (!busy) { scheduleLater(60); }
  };
  var onRouteWake = function () { wakeLater(); };
  var onVisibleWake = function () {
    if (document.visibilityState === 'visible') { wakeLater(); }
  };
  var stopSurvival = function (why) {
    if (laterWatch) { laterWatch.disconnect(); laterWatch = null; }
    if (laterTimer) { clearTimeout(laterTimer); laterTimer = null; }
    if (editTimer) { clearTimeout(editTimer); editTimer = null; }
    window.removeEventListener('popstate', onRouteWake);
    window.removeEventListener('hashchange', onRouteWake);
    window.removeEventListener('pageshow', onRouteWake);
    document.removeEventListener('visibilitychange', onVisibleWake);
    document.removeEventListener('input', onCandidateEdit, true);
    document.removeEventListener('change', onCandidateEdit, true);
    document.removeEventListener('paste', onCandidatePaste, true);
    handledEls = {}; candidateWords = {}; editPending = {};
    if (globalThis.visalySurvival) { globalThis.visalySurvival.alive = false; }
    if (why !== 'sent' && globalThis.visalyFilled &&
        globalThis.visalyFilled.app === data.app) {
      globalThis.visalyFilled = false;  // a fresh injection may start again
    }
    trace('survival-stop', why || '');
  };
  var heartbeat = async function () {
    if (!data.app || Date.now() - beatAt < 60000) { return; }
    beatAt = Date.now();
    var beat = await ask('/session/' + data.app +
      (data.owner === null || data.owner === undefined
        ? '' : '?owner=' + encodeURIComponent(data.owner)), undefined, 10);
    if (!beat) {
      beatFails += 1;
      if (beatFails >= 2 && !disconnected) {
        disconnected = true;
        noteBeforeDisconnect = lastNote;
        note(['Visaly\u2019s helper is not connected.',
          'Nothing is being filled right now and nothing has been sent. ' +
          'Open Visaly on your computer; this form resumes from where it stopped.'],
          'error');
      }
      return;
    }
    beatFails = 0;
    claimedByOther = !!beat.claimed_by_other;
    if (disconnected) {
      disconnected = false;
      if (noteBeforeDisconnect) {
        note(noteBeforeDisconnect[0], noteBeforeDisconnect[1], noteBeforeDisconnect[2]);
        noteBeforeDisconnect = null;
      }
      trace('survival-reconnected', '');
    }
  };
  var later = async function () {
    rounds += 1;
    if (Date.now() - laterFrom > 4 * 60 * 60 * 1000) {  // bounded watch
      stopSurvival('expired');
      return;
    }
    if (busy) { return; }
    if (document.visibilityState === 'hidden') {
      scheduleLater(30000);  // a hidden tab is looked at again when shown
      return;
    }
    busy = true;
    try {
      if (location.href !== lastRoute) {
        lastRoute = location.href;
        trace('survival-route', location.pathname.slice(0, 80));
      }
      if (!cardClosed && lastNote && !document.getElementById('visaly-note') &&
          document.body) {
        note(lastNote[0], lastNote[1], lastNote[2]);  // the page replaced its body
      }
      await heartbeat();
      if (claimedByOther) { return; }  // another tab owns this form now
      flushSurvival();  // a queued step report retries here, bounded
      declineCookies();  // a banner that reappears after login or a step
      dismissOverlays();
      var now = marks(inspect());
      if (now.some(function (f) { return f.type === 'password'; })) { return; }
      if (!now.length && embedded()) {
        // the form moved into a job-board frame after the page loaded
        location.assign(embedded());
        return;
      }
      // Boxes the page replaced (Bit 22): a handled question drawn again
      // empty is filled again with the candidate's own words where they
      // edited it, else the saved answer. A box they deliberately cleared
      // (candidateWords empty) and a box still holding their edit are
      // never touched.
      now.forEach(function (f) {
        var m = mark(f);
        if (!handled[m] || !empty(f) || f.type === 'file' || f.type === 'password') { return; }
        var own = candidateWords[m];
        if (own !== undefined && !String(own).trim()) { return; }  // cleared by the candidate
        var want = own !== undefined ? own : answers[key(f.label)];
        if (!want) { return; }
        answers[key(f.label)] = want;
        delete handled[m];
        trace('survival-refill', String(f.label || '').slice(0, 60));
      });
      holdUploads();
      var emptyBeforeMend = {};
      now.forEach(function (f) { if (empty(f)) { emptyBeforeMend[f.label] = true; } });
      await mendProfile(now);
      var mendedLabels = now.filter(function (f) {
        return emptyBeforeMend[f.label] && !empty(f) && f.type !== 'file' &&
          f.type !== 'password' && !declarationKind(f.label) && !neverField(f.label, f);
      }).map(function (f) { return f.label; });
      if (mendedLabels.length) {
        tellSurvival({filled_labels: mendedLabels, left: [], reasons: {}});
      }
      // the AI was busy or slow: ask again every 15 seconds for what is still empty
      if (waiting.length && Date.now() - (later.askedAt || 0) > 15000) {
        later.askedAt = Date.now();
        var open = waiting.filter(function (f) { return byId(f.type === 'radio' ? f.id + ':0' : f.id) && empty(f); });
        waiting = [];
        if (open.length) {
          var reply = await more(open);
          var mine = {filled: 0, left: []};
          var got = await refill(open, mine);
          if (!reply || reply.busy) { waiting = got.missed.filter(function (f) { return !f.tried; }); }
          if (reply && reply.busy && waiting.length && !mine.filled) { waitNote(waiting.length, got.left, got.reasons); }
          if (mine.filled || got.left.length) {
            tellSurvival({filled_labels: filledLabelsOf(got, got.left, got.reasons),
              left: got.left, reasons: got.reasons, attached: got.attached,
              ledger: got.ledger, inventories: got.inventories});
          }
          if (mine.filled) {
            report(mine.filled, [], got.left, got.reasons, {more: true, waiting: reply && reply.busy ? waiting.length : 0});
          }
        }
      }
      // Add-another (Bit 7): one block per history/education entry the page
      // has not room for. Never removes a block; duplicates are the
      // profile's own and are not added twice.
      var addBlocks = async function () {
        var kinds = [['history', /^(job )?title$|^position( title)?$/,
                      /add another|add employment|add experience/i],
                     ['education', /^school( or university)?$|^university$/,
                      /add another|add education|add school/i]];
        for (var k = 0; k < kinds.length; k += 1) {
          var entries = data[kinds[k][0]] || [];
          var blocks = now.filter(function (f) {
            return kinds[k][1].test(key(f.label));
          }).length;
          var want = entries.length - blocks;
          if (want <= 0 || later.addedFor === kinds[k][0] + ':' + entries.length) {
            continue;
          }
          var button = deepAll('button, [role=button], a').filter(function (el) {
            return shown(el) && kinds[k][2].test(words(el)) &&
              !/remove|delete/i.test(words(el));
          })[0];
          if (!button) { continue; }
          later.addedFor = kinds[k][0] + ':' + entries.length;
          for (var i = 0; i < Math.min(want, 8); i += 1) {
            button.click();
            await quiet(40, 60, 400);
          }
          return true;
        }
        return false;
      };
      if (await addBlocks()) { return; }  // the new blocks wake the next round
      // A branch answer the candidate changed on an earlier step: later
      // steps were filled under the old branch, so they are filled again.
      var branchNow = {};
      now.forEach(function (f) {
        if (['radio', 'select'].indexOf(f.type) < 0) { return; }
        var el = byId(f.id);
        var shownValue = f.type === 'radio'
          ? (f.options || []).filter(function (o, i) { return isOn(byId(f.id + ':' + i)); })[0]
          : (el && el.selectedOptions && el.selectedOptions[0] &&
             el.selectedOptions[0].text);
        if (shownValue) { branchNow[f.label] = String(shownValue).trim(); }
      });
      var knownStep = stepGraph.steps.filter(function (st) {
        return st.id === stepGraph.current;
      })[0];
      if (knownStep && Object.keys(branchNow).some(function (label) {
            return knownStep.branches[label] &&
              key(knownStep.branches[label]) !== key(branchNow[label]);
          })) {
        var here = {};
        now.forEach(function (f) { here[mark(f)] = true; });
        Object.keys(handled).forEach(function (m) {
          if (!here[m]) { delete handled[m]; }
        });
        recordStep(now, {left: []});
        tellSurvival({filled_labels: [], left: [], reasons: {}});
        note(['An earlier answer changed.',
          'Later steps were filled for the old answer, so Visaly will check ' +
          'them again as you go through.'], 'warn', {next: nextWords()});
      }
      // Validation the page only shows after Next (Bit 7): routed to its
      // fields on the card, and put right where it is only shape/AI-fixable.
      var refusedNow = now.filter(function (f) {
        var el = byId(f.id);
        return el && el.isConnected && !empty(f) && errorOf(el, f.label);
      });
      var errorMark = refusedNow.map(function (f) {
        return f.label + ':' + errorOf(byId(f.id), f.label);
      }).join('|');
      if (refusedNow.length && errorMark !== later.errorMark) {
        later.errorMark = errorMark;
        var outNow = {filled: 0, left: [], reasons: {}};
        await mendRefused(now, outNow);
        refusedNow.forEach(function (f) {
          var el = byId(f.id), error = el && errorOf(el, f.label);
          if (error && outNow.left.indexOf(leftName(f)) < 0) {
            outNow.left.push(leftName(f));
            outNow.reasons[leftName(f)] = 'the form shows an error here: ' +
              error.slice(0, 140);
          }
        });
        var mendedNow = refusedNow.filter(function (f) {
          var el = byId(f.id);
          return el && !empty(f) && !errorOf(el, f.label) &&
            !declarationKind(f.label) && !neverField(f.label, f);
        }).map(function (f) { return f.label; });
        tellSurvival({filled_labels: mendedNow, left: outNow.left,
          reasons: outNow.reasons,
          validation: outNow.left.map(function (n) {
            return {label: n, message: outNow.reasons[n] || ''};
          })});
        if (outNow.left.length) {
          report(0, [], outNow.left, outNow.reasons, {more: true});
        }
        return;
      }
      // The review step (Bit 7): sweep the summary against what was filled,
      // once per review page, and say plainly if they disagree.
      if (isReviewStep(now)) {
        var reviewId = location.pathname + '|' + now.map(function (f) {
          return key(f.label);
        }).sort().join('|');
        if (later.reviewed !== reviewId) {
          later.reviewed = reviewId;
          var sweep = reviewSweep();
          recordStep(now, {left: sweep.mismatched});
          if (data.app) {
            ask('/seen', {app: data.app, url: location.href, steps: stepGraph,
                          fields: []});
          }
          tellSurvival({filled_labels: [], left: sweep.mismatched, reasons: {}});
          report(0, [], sweep.mismatched, {}, {more: true});
        }
        return;
      }
      // A dependent list (country -> state) was empty of choices when first
      // seen and handled as left; when its choices arrive it is tried again.
      now.forEach(function (f) {
        if (handled[mark(f)] && empty(f) && answers[key(f.label)] &&
            ['select', 'listbox', 'radio'].indexOf(f.type) >= 0 &&
            (f.options || []).length) {
          delete handled[mark(f)];
        }
      });
      var fresh = now.filter(function (f) { return key(f.label || f.type) && !handled[mark(f)]; });
      if (!fresh.length) { return; }
      var next = await step(fresh, false);
      recordStep(now, next);
      tellSurvival({filled_labels: filledLabelsOf(next, next.left, next.reasons),
        left: next.left, reasons: next.reasons, attached: next.attached,
        needs_cv: next.needsCv && next.attached.indexOf('CV') < 0 ? true : undefined,
        ledger: next.ledger, inventories: next.inventories});
      // the card always says how a new step ended: never left on "Finding answers"
      if (next.filled || next.attached.length || next.left.length) {
        report(next.filled, next.attached, next.left, next.reasons, {more: true, waiting: next.waiting});
      }
    } catch (error) { /* the page is changing: look again */ } finally {
      busy = false;
      // prune what the page has thrown away, so a long-lived tab holds little
      if (rounds % 20 === 0) {
        intended.forEach(function (value, el) {
          if (!el.isConnected) { intended.delete(el); }
        });
        Object.keys(handledEls).forEach(function (m) {
          if (handledEls[m] && !handledEls[m].isConnected && !handled[m]) {
            delete handledEls[m];
          }
        });
        if (waiting.length > 60) { waiting = waiting.slice(-60); }
      }
      scheduleLater(Date.now() - laterFrom > 30 * 60 * 1000 ? 30000 : 5000);
    }
  };
  globalThis.visalySurvival = {
    app: data.app || '', alive: true,
    wake: function () { wakeLater(); },
    stop: function (why) { stopSurvival(why); },
  };
  window.addEventListener('popstate', onRouteWake);
  window.addEventListener('hashchange', onRouteWake);
  window.addEventListener('pageshow', onRouteWake);
  document.addEventListener('visibilitychange', onVisibleWake);
  try {  // a follow-up question, next step or frame navigation wakes it
    var wakeAt = 0;
    laterWatch = new MutationObserver(function (records) {
      var ours = records.every(function (r) {
        return r.target && r.target.closest && r.target.closest('#visaly-note');
      });
      if (ours || busy || Date.now() - wakeAt < 900) { return; }
      wakeAt = Date.now();
      scheduleLater(350);
    });
    laterWatch.observe(document.documentElement,
      {childList: true, subtree: true, attributes: true, attributeFilter: ['src']});
  } catch (error) { laterWatch = null; }
  laterTimer = setTimeout(later, 1500);

  if (!filled && !attached.length) {  // nothing took: never "the form is filled in"
    note(['Visaly could not fill anything on this page.',
      left.length ? 'Every question here is left for you (outlined in orange).'
        : 'The form may be drawn in a way Visaly cannot read yet: fill it in yourself.'], 'warn');
    return {ok: false, filled: 0, attached: [], left: left, reasons: result.reasons || {},
            timing: timing,
            ledger: result.ledger || null, inventories: result.inventories || null,
            why: 'Visaly found the form but could not fill any of it.', host: location.hostname, opened: openedWith,
            consent: consentOutcome, cmp: consentCmp, steps: stepGraph,
            declarations: declarationsNow()};
  }
  report(filled, attached, left, result.reasons,
    {waiting: result.waiting, needsCv: needsCv, slow: timing.slow});
  return {ok: true, timing: timing, filled: filled, filled_labels: (result.seen || []).filter(function (x) { return !x.left && left.indexOf(x.label) < 0 && !(result.reasons || {})[x.label] && !declarationKind(x.label) && !neverField(x.label, x); }).map(function (x) { return x.label; }), attached: attached, left: left, reasons: result.reasons || {}, ai: aiNow(),
          ledger: result.ledger || null, inventories: result.inventories || null,
          needs_cv: needsCv, driven: navigator.webdriver === true, host: location.hostname, opened: openedWith,
          consent: consentOutcome, cmp: consentCmp, steps: stepGraph,
          declarations: declarationsNow(),
          guided: guidedResults, account_confirmed: accountConfirmed};
}
