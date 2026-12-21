// Visaly's helper, page side. The helper's loader puts this file (after fill.js) into a page
// when it has loaded, and again when the page changes route without loading (an SPA step).
// It asks Visaly on this computer, through the loader, whether this page is a form Visaly
// has just opened. If it is, fill.js fills it in and this reports what was filled. After the
// candidate has submitted the form themselves, it reports the employer's confirmation.
// Nothing here presses Submit.
//
// Survival (Bit 22): one agent per page, however often it is injected; a duplicate
// injection only wakes the agent to look at the new route. Route changes, back/forward
// cache restores and reconnects re-check idempotently: the session claim is held by this
// tab, so a reload or crash resumes its own fill and a duplicate tab cannot fill twice.
(async () => {
  if (globalThis.visalyAgent && globalThis.visalyAgent.recheck) {
    globalThis.visalyAgent.recheck('duplicate');  // wake, never a second agent
    return;
  }
  const state = {
    app: null, filledApp: null, url: location.href, running: null, receipts: [],
    before: '', told: '', toldLabels: {}, noteTimer: null, noteSending: false,
    sent: false, retries: 0, timer: null, watchTimer: null,
    watchTicks: 0, started: Date.now(), stopped: false,
  };
  globalThis.visalyAgent = state;
  const ask = (message) => new Promise((resolve) => {
    try {
      chrome.runtime.sendMessage(message, (reply) => resolve(chrome.runtime.lastError ? null : reply));
    } catch (error) { resolve(null); }
  });
  const call = (path, body) => ask({op: 'call', path: path, body: body});
  // Whether this tab shows the posting Visaly opened. Strict (round-2 C1):
  // exact origin, and the job path/query must agree — a parent path, a
  // child path for another job, or a different job number in the query is
  // another posting, never this one. The one allowed child is the
  // posting's own apply step.
  const ID_PARAMS = ['gh_jid', 'job', 'jobid', 'job_id', 'requisition',
    'requisitionid', 'req', 'reqid', 'posting', 'vacancy', 'position',
    'opening', 'id'];
  const queryOk = (tab, posting) => {
    const a = new URLSearchParams(tab.search), b = new URLSearchParams(posting.search);
    for (const [name, value] of b) {
      if (/^utm_/i.test(name)) { continue; }
      if (a.get(name) !== value) { return false; }  // posting's job identity must hold
    }
    for (const name of ID_PARAMS) {  // a job number only on this tab is another job
      if (a.has(name) && !b.has(name)) { return false; }
    }
    return true;
  };
  const loopback = (h) => ['localhost', '127.0.0.1', '::1', '[::1]']
    .includes(String(h || '').toLowerCase());
  const same = (tab, posting) => {
    try {
      const a = new URL(tab), b = new URL(posting);
      const originOk = a.origin === b.origin ||
        (loopback(a.hostname) && loopback(b.hostname) && a.port === b.port &&
         a.protocol === b.protocol);
      if (!originOk || !queryOk(a, b)) { return false; }
      const p = a.pathname.replace(/\/+$/, '') || '/',
        q = b.pathname.replace(/\/+$/, '') || '/';
      if (p === q) { return true; }
      if (!p.startsWith(q + '/')) { return false; }
      const child = p.slice(q.length + 1);
      if (/^(apply|application|apply-now|apply_online|bewerben|postuler)$/i
          .test(child)) { return true; }
      // the site adds the job's own slug to its address (/go/moved ->
      // /go/moved/the-job): one extra segment, no job number of its own
      return q !== '/' && !child.includes('/') && !/\d{5,}/.test(child);
    } catch (error) { return false; }
  };
  // Public suffixes and shared-tenant suffixes, mirrored from forms.py
  // PUBLIC_SUFFIXES: one label more is the site, so evil.github.io is not
  // victim.github.io and one ATS tenant is not another.
  const SUFFIXES = new Set(('co.uk org.uk ac.uk gov.uk me.uk net.uk ltd.uk plc.uk sch.uk ' +
    'co.jp or.jp ne.jp ac.jp go.jp com.au net.au org.au edu.au gov.au co.nz org.nz ac.nz ' +
    'com.br com.cn com.tw com.hk com.sg com.my co.in com.mx co.za co.kr com.ar com.co ' +
    'com.pe com.pk com.bd com.np co.id com.ph com.vn com.tr com.pl co.il com.eg com.ng ' +
    'com.ke com.gh github.io gitlab.io herokuapp.com netlify.app vercel.app pages.dev ' +
    'workers.dev s3.amazonaws.com azurewebsites.net cloudfront.net firebaseapp.com web.app ' +
    'appspot.com blogspot.com wordpress.com tumblr.com sites.google.com r2.dev fly.dev ' +
    'railway.app render.com onrender.com glitch.me replit.app repl.co streamlit.app hf.space ' +
    'greenhouse.io lever.co ashbyhq.com workable.com smartrecruiters.com recruitee.com ' +
    'teamtailor.com bamboohr.com jobvite.com breezy.hr pinpointhq.com myworkdayjobs.com ' +
    'icims.com personio.de personio.com successfactors.com successfactors.eu taleo.net ' +
    'oraclecloud.com join.com rippling.com gusto.com factorialhr.com softgarden.io ' +
    'onlyfy.jobs').split(' '));
  const site = (h) => {
    const host = String(h || '').toLowerCase().replace(/\.$/, '');
    if (loopback(host)) { return 'localhost'; }
    const labels = host.split('.').filter(Boolean);
    if (labels.length <= 1 || labels.every((x) => /^\d+$/.test(x))) { return host; }
    for (let width = Math.min(labels.length - 1, 3); width >= 1; width -= 1) {
      if (SUFFIXES.has(labels.slice(-width).join('.'))) {
        return labels.slice(-(width + 1)).join('.');
      }
    }
    if (labels.length >= 3 && labels[labels.length - 1].length === 2 &&
        ['co', 'com', 'ac', 'org', 'net', 'gov', 'gv', 'or', 'ne']
          .includes(labels[labels.length - 2])) {
      return labels.slice(-3).join('.');
    }
    return labels.slice(-2).join('.');
  };
  const sameSite = (url) => {
    try { return site(new URL(url).hostname) === site(location.hostname); }
    catch (error) { return false; }
  };
  // A posting may move on as it loads (databricks.com/…/job?gh_jid=8910840002 becomes
  // www.databricks.com/…/strategic-enterprise-account-executive-8910840002): the same job is
  // known by its number in the new address's path or query. A number in the
  // fragment (#…) proves nothing — any page can carry one — and is ignored.
  const moved = (f) => {
    try {
      const was = new URL(f.url);
      if (site(was.hostname) !== site(location.hostname) &&
          !/(greenhouse\.io|lever\.co|ashbyhq\.com|workable\.com|smartrecruiters\.com|recruitee\.com|teamtailor\.com|personio\.(de|com)|bamboohr\.com|jobvite\.com|breezy\.hr|pinpointhq\.com|myworkdayjobs\.com|icims\.com|workday\.com|successfactors\.(com|eu)|taleo\.net)$/i
            .test(location.hostname)) { return false; }
      const ids = (was.pathname + was.search).match(/\d{5,}/g) || [];
      const here = location.pathname + location.search;  // never the fragment
      return ids.some((id) =>
        new RegExp('(^|[^0-9])' + id + '([^0-9]|$)').test(here));
    } catch (error) { return false; }
  };
  const asks = () => [].slice.call(document.querySelectorAll(
    'input, select, textarea, [contenteditable=true]')).some((el) =>
    el.type === 'file' || (el.type !== 'hidden' && el.getBoundingClientRect().width > 0 &&
      !el.closest('header, nav, footer, [role=search]')));
  const thanked = () => state.receipts.some((test) =>
    test.test((document.body.innerText || '').slice(0, 20000)));
  // The candidate's own answers in the fields Visaly left empty. Told to Visaly as they
  // change (kept with the application at once), so a Submit, reload or crash that moves
  // to another page loses nothing.
  //
  // Poison-proof (round-2 C2): the left fields are known only from fill.js's
  // isolated WeakMap registry (globalThis.__visalyLeftInfo), never from
  // data-visaly-* attributes a page can forge or plant on hidden inputs.
  // Only a field the candidate actually touched (a trusted input/change/
  // click) is read, hidden boxes are refused, and a value the page itself
  // pre-filled (the recorded initial value) is never reported as theirs.
  const touched = new WeakSet();
  const plain = (text) => String(text || '').replace(/\s+/g, ' ').trim();
  const visibleBox = (el) => {
    if (el.type === 'hidden') { return false; }
    const face = el.getBoundingClientRect().width > 0 ? el
      : (el.labels && el.labels[0]) || el.closest('label');
    if (!face || face.getBoundingClientRect().width === 0) { return false; }
    const style = getComputedStyle(face);
    return style.display !== 'none' && style.visibility !== 'hidden';
  };
  const valueOf = (el, info, typed) => {
    if (el.tagName === 'SELECT') {
      return el.selectedIndex > 0 ? el.options[el.selectedIndex].text : '';
    }
    if (el.type === 'radio' || el.type === 'checkbox') {
      if (!el.checked) { return ''; }
      let value = plain((el.labels && el.labels[0] && el.labels[0].innerText) ||
                        el.getAttribute('aria-label') || el.value);
      if (el.type === 'checkbox' && typed[info.label]) {
        value = typed[info.label] + '; ' + value;
      }
      return value;
    }
    if (info.was !== undefined && info.was !== null) {
      const holder = el.tagName === 'INPUT' && el.closest('[class*=control], [class*=container]');
      const chosen = holder && holder.parentElement &&
        holder.parentElement.querySelector('[class*=single-value], [class*=singleValue]');
      const now = chosen ? plain(chosen.innerText)
        : plain(el.innerText || el.getAttribute('aria-label') || el.value);
      return now !== plain(info.was) ? now : '';
    }
    return String(el.value || '');
  };
  const note = async () => {
    const app = state.app || state.filledApp;
    if (!app || state.noteSending) { return; }
    const registry = globalThis.__visalyLeftInfo;
    const list = globalThis.__visalyLeftEls || [];
    if (!registry || !list.length) { return; }
    const typed = {}, kinds = {};
    const alive = [];
    list.forEach((ref) => {
      const el = ref && ref.deref ? ref.deref() : ref;
      if (!el || !el.isConnected) { return; }
      alive.push(ref);
      const info = registry.get(el);
      if (!info || !info.label || !touched.has(el) || !visibleBox(el)) { return; }
      const value = valueOf(el, info, typed).trim();
      // the page's own pre-filled value is not the candidate's answer;
      // once told, clearing (or restoring) it propagates as an empty value
      if (value && value === plain(info.initial) && !state.toldLabels[info.label]) {
        return;
      }
      if (!value && !state.toldLabels[info.label] &&
          !plain(info.initial)) { return; }
      typed[info.label] = value.slice(0, 8000);
      kinds[info.label] = {kind: info.kind || el.type || el.tagName.toLowerCase(),
                           options: info.options || []};
    });
    globalThis.__visalyLeftEls = alive;
    const now = JSON.stringify(typed);
    if (now === state.told || now === '{}') { return; }
    state.noteSending = true;
    try {
      const reply = await call('/typed', {app: app, typed: typed, kinds: kinds});
      if (reply && reply.status === 200) {
        // told only once Visaly confirms (B24): a lost reply is retried
        // by the watch tick, never assumed delivered
        state.told = now;
        state.toldLabels = {};
        Object.keys(typed).forEach((label) => {
          if (typed[label]) { state.toldLabels[label] = true; }
        });
      }
    } finally { state.noteSending = false; }
  };
  const noteSoon = () => {  // keystrokes debounce; change/submit flush at once
    if (state.noteTimer) { clearTimeout(state.noteTimer); }
    state.noteTimer = setTimeout(() => { state.noteTimer = null; note(); }, 400);
  };
  const stopWatch = () => {
    if (state.watchTimer) {
      clearInterval(state.watchTimer); clearTimeout(state.watchTimer);
      state.watchTimer = null;
    }
    if (state.noteTimer) { clearTimeout(state.noteTimer); state.noteTimer = null; }
    if (state.timer) { clearTimeout(state.timer); state.timer = null; }
  };
  // After the candidate has pressed Submit themselves, the employer's page says the
  // application arrived. Seeing that, tell Visaly, so the job is marked as sent without
  // another click. Only when the form has gone and the words were not on the page before.
  // The watch also notices route changes in a page that never loads again (Bit 22),
  // backs off over time, and stops after a day so a long-lived tab holds nothing.
  const tick = async () => {
    if (state.sent || state.stopped) { return; }
    const limit = state.app || state.filledApp ? 24 * 60 * 60 * 1000 : 30 * 60 * 1000;
    if (Date.now() - state.started > limit) { state.stopped = true; stopWatch(); return; }
    state.watchTicks += 1;
    if (location.href !== state.url) {  // an SPA step, or the thank-you page
      state.url = location.href;
      note();
      run('route');
      return;
    }
    if (document.visibilityState === 'hidden') {
      return;  // nobody is typing in a hidden tab: no DOM scans (M14)
    }
    // receipt words are checked every tick at first, then less often
    if (state.watchTicks > 300 && state.watchTicks % 5) { note(); return; }
    note();
    if (!state.filledApp || !state.receipts.length) { return; }
    // the form still open (its fields showing) is not a confirmation yet; one box on the
    // thank-you page (an email for job alerts, a search) does not count as the form
    const showing = [].slice.call(document.querySelectorAll('input, textarea')).filter((el) =>
      ['text', 'email', 'tel', 'textarea', 'url'].indexOf(el.type) >= 0 &&
      el.getBoundingClientRect().width > 0 && !el.closest('header, nav, footer, [role=search]'));
    if (showing.length > 1) { return; }
    // Visaly's own note is not the employer's words: strip it before
    // reading the receipt, or a note still on the thank-you page is
    // recorded as part of the confirmation (bit82 CI flake, macOS).
    const noteEl = document.getElementById('visaly-note');
    const noteText = noteEl
      ? (noteEl.innerText || '').replace(/\s+/g, ' ').trim() : '';
    let text = (document.body.innerText || '').slice(0, 20000)
      .replace(/\s+/g, ' ');
    if (noteText) { text = text.replace(noteText, ' '); }
    const hit = state.receipts.map((test) => test.exec(text))
      .find((found) => found && state.before.indexOf(found[0]) < 0);
    if (!hit) { return; }
    const said = text.slice(Math.max(0, hit.index - 60), hit.index + 200).replace(/\s+/g, ' ').trim();
    if (globalThis.visalySurvival) { globalThis.visalySurvival.stop('sent'); }
    const reply = await call('/sent', {app: state.filledApp, receipt: said, url: location.href});
    if (reply && reply.status === 200) {  // a lost reply is retried next tick, never assumed
      state.sent = true;
      stopWatch();
    }
  };
  const watch = (app, before) => {
    if (app) { state.app = app; }
    if (before !== undefined) { state.before = before; }
    if (!state.listeners) {
      state.listeners = true;
      const mark = (event) => {
        if (event.isTrusted && event.target) { touched.add(event.target); }
      };
      document.addEventListener('input', (event) => { mark(event); noteSoon(); }, true);
      document.addEventListener('change', (event) => { mark(event); note(); }, true);
      document.addEventListener('click', mark, true);
      document.addEventListener('keydown', mark, true);  // keyboard-chosen lists
      document.addEventListener('submit', note, true);
      window.addEventListener('popstate', () => run('popstate'));
      window.addEventListener('hashchange', () => run('hash'));
      window.addEventListener('pageshow', (event) => {
        if (event.persisted) { run('bfcache'); }  // restored, not reloaded
      });
      window.addEventListener('pagehide', note);  // flush before a crash/close can lose it
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible' && location.href !== state.url) {
          run('visible');
        }
      });
    }
    if (!state.watchTimer && !state.sent) {
      // receipt watch with backoff (M14): 2s at first, then 5s/15s/60s —
      // a day-long tab must not scan the page every two seconds
      const again = () => {
        const delay = state.watchTicks < 30 ? 2000
          : state.watchTicks < 120 ? 5000
          : state.watchTicks < 600 ? 15000 : 60000;
        state.watchTimer = setTimeout(async () => {
          state.watchTimer = null;
          await tick();
          if (!state.sent && !state.stopped) { again(); }
        }, delay);
      };
      again();
    }
  };
  const retry = (why) => {
    // Visaly on this computer is not answering (restarting, updating): keep
    // the thread with a bounded backoff instead of dying until reinjection.
    // A known form is retried for hours; an unknown page for half an hour,
    // after which a route change or reload wakes the agent again.
    const limit = state.app || state.filledApp ? 4 * 60 * 60 * 1000 : 30 * 60 * 1000;
    if (Date.now() - state.started > limit) { return; }
    const waits = [5000, 15000, 30000, 60000];
    const waitMs = waits[Math.min(state.retries, waits.length - 1)];
    state.retries += 1;
    if (state.timer) { clearTimeout(state.timer); }
    state.timer = setTimeout(() => run(why || 'retry'), waitMs);
  };
  const sendDone = async () => {
    if (!state.pendingDone) { return; }
    const told = await call('/done', state.pendingDone);
    if (told && told.status === 200) { state.pendingDone = null; state.retries = 0; }
    else { retry('done'); }  // the same result again, never a second fill
  };
  const run = (why) => {
    if (state.sent || state.stopped) { return Promise.resolve(); }
    if (state.running) {  // single-flight: queue one recheck behind it
      state.queued = why || 'again';
      return state.running;
    }
    state.running = (async () => {
      try {
        if (why === 'done' && state.pendingDone) { await sendDone(); }
        else { await once(why); }
      } catch (error) { /* the page is changing: the watch looks again */ }
      state.running = null;
      if (state.queued) {
        const queued = state.queued;
        state.queued = null;
        return run(queued);
      }
    })();
    return state.running;
  };
  const once = async (why) => {
    state.url = location.href;
    const open = await call('/pending');
    if (!open || open.status !== 200 || !open.json) { retry('pending'); return; }
    state.retries = 0;
    const forms = open.json.forms || [];
    state.receipts = (open.json.receipts || []).map((pattern) => new RegExp(pattern, 'i'));
    // a tab that showed the posting keeps the application, so a form on another page or
    // another site that the posting leads to is filled too
    const claim = await ask({op: 'claim'});
    const mine = claim && typeof claim === 'object' ? claim.app : claim;
    const tab = claim && typeof claim === 'object' ? claim.tab : null;
    if (mine) { state.app = mine; }
    // the employer's thank-you page is never filled, however many boxes it shows
    const showingNow = [].slice.call(document.querySelectorAll('input, textarea')).filter((el) =>
      ['text', 'email', 'tel', 'textarea', 'url'].indexOf(el.type) >= 0 &&
      el.getBoundingClientRect().width > 0 && !el.closest('header, nav, footer, [role=search]'));
    if (state.filledApp && thanked() && showingNow.length <= 1) {
      if (globalThis.visalySurvival) { globalThis.visalySurvival.stop('sent'); }
      watch(state.filledApp); tick(); return;
    }
    const later = open.json.later || [];
    // A later page is claimed only by the tab that owns the application
    // (exact remembered host), or by a page that is verifiably the same
    // job (same/moved against the form's own address). Any page on the
    // employer's site with a form on it is not enough (round-2 C1).
    const next = later.find((f) => f.app === mine &&
        f.hosts.some((h) => h === location.hostname)) ||
      later.find((f) => f.url && (same(location.href, f.url) || moved(f)) &&
        f.hosts.some((h) => h === location.hostname)) || null;
    const atsHost = /(greenhouse\.io|lever\.co|ashbyhq\.com|workable\.com|smartrecruiters\.com|recruitee\.com|teamtailor\.com|personio\.(de|com)|bamboohr\.com|jobvite\.com|breezy\.hr|pinpointhq\.com|myworkdayjobs\.com|icims\.com|workday\.com|successfactors\.(com|eu)|taleo\.net)$/i
      .test(location.hostname);
    if (next && thanked() && showingNow.length <= 1) {
      // the employer's thank-you page after the candidate submitted: this
      // tab filled the form, however the page was reached
      state.filledApp = next.app;
      watch(next.app, state.before); tick(); return;
    }
    const form = forms.find((f) => same(location.href, f.url)) ||
      forms.find((f) => f.app === mine && (sameSite(f.url) || atsHost ||
        (atsHost && moved(f)))) ||
      forms.find(moved) ||
      (next && asks() && !thanked() ? {app: next.app, url: '', later: true} : null);
    if (!form) {
      // not this page (yet): keep watching for a route change to the form,
      // and for the employer's confirmation if this tab filled one
      if (mine || state.filledApp) { watch(mine || state.filledApp, state.before); }
      else { watch(null, state.before); }
      return;
    }
    state.app = form.app;
    await ask({op: 'claim', app: form.app});
    const answer = await call('/pending/' + form.app + '?url=' +
      encodeURIComponent(location.href) +
      (tab === null || tab === undefined ? '' : '&owner=' + encodeURIComponent(tab)));
    if (!answer || answer.status !== 200 || !answer.json) {
      // another tab holds this form, or it is gone: look again shortly in
      // case that tab crashed and its lease lapses; never fill over it
      retry('claimed');
      return;
    }
    const data = answer.json;
    data.owner = tab;
    data.followed = form.later || form.surviving || !same(location.href, form.url);
    let result;
    try {
      result = await globalThis.visalyFill(data);
    } catch (error) {
      result = {ok: false, why: 'Visaly could not fill in this page (' +
        String((error && error.message) || error).slice(0, 120) + ').'};
    }
    if (result && result.again) {
      // the survival watcher from the first fill owns this page now; it was
      // woken by the duplicate call and fills new steps as they appear
      state.filledApp = form.app;
      watch(form.app, state.before);
      return;
    }
    if (result && result.ok) {
      state.filledApp = form.app;
      // watching starts before Visaly hears back, so nothing typed in the meantime is missed
      watch(form.app, (document.body.innerText || '').slice(0, 20000));
    } else if (result && result.signin) {
      watch(form.app, state.before);
    }
    if (result) {
      state.pendingDone = {app: form.app, result: result};
      await sendDone();
    }
  };
  state.recheck = (why) => {
    if (state.sent) { return; }
    if (state.stopped) { state.started = Date.now(); state.retries = 0; }
    state.stopped = false;
    if (Date.now() - state.started > 24 * 60 * 60 * 1000) {
      state.started = Date.now();  // a fresh injection after a day starts a new watch
      state.retries = 0;
    }
    watch(state.app || state.filledApp, state.before);
    run(why || 'recheck');
  };
  watch(null, '');
  run('load');
})();
