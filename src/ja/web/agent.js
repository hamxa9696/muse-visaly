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
    before: '', told: '', sent: false, retries: 0, timer: null, watchTimer: null,
    watchTicks: 0, started: Date.now(), stopped: false,
  };
  globalThis.visalyAgent = state;
  const ask = (message) => new Promise((resolve) => {
    try {
      chrome.runtime.sendMessage(message, (reply) => resolve(chrome.runtime.lastError ? null : reply));
    } catch (error) { resolve(null); }
  });
  const call = (path, body) => ask({op: 'call', path: path, body: body});
  // whether this tab shows the posting Visaly opened (the site may add or drop a last part)
  const same = (tab, posting) => {
    try {
      const a = new URL(tab), b = new URL(posting);
      const p = a.pathname.replace(/\/+$/, ''), q = b.pathname.replace(/\/+$/, '');
      return a.origin === b.origin && (p === q || p.startsWith(q + '/') ||
        (q.startsWith(p + '/') && p.split('/').length > 2));
    } catch (error) { return false; }
  };
  const site = (h) => String(h || '').replace(/^www\./, '').split('.').slice(-2).join('.');
  const sameSite = (url) => {
    try { return site(new URL(url).hostname) === site(location.hostname); }
    catch (error) { return false; }
  };
  // A posting may move on as it loads (databricks.com/…/job?gh_jid=8910840002 becomes
  // www.databricks.com/…/strategic-enterprise-account-executive-8910840002): the same job is
  // known by its number in the new address (another page of the site is left alone).
  const moved = (f) => {
    try {
      const was = new URL(f.url);
      if (site(was.hostname) !== site(location.hostname)) { return false; }
      const ids = (was.pathname + was.search).match(/\d{5,}/g) || [];
      return ids.some((id) => location.href.indexOf(id) >= 0);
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
  const note = () => {
    const app = state.app || state.filledApp;
    if (!app) { return; }
    const typed = {}, kinds = {};
    const plain = (text) => String(text || '').replace(/\s+/g, ' ').trim();
    [].slice.call(document.querySelectorAll('[data-visaly-left]')).forEach((el) => {
      const label = el.getAttribute('data-visaly-left');
      let value = '';
      if (el.tagName === 'SELECT') {
        value = el.selectedIndex > 0 ? el.options[el.selectedIndex].text : '';
      } else if (el.type === 'radio' || el.type === 'checkbox') {  // the choice made in a group
        if (!el.checked) { return; }
        value = plain((el.labels && el.labels[0] && el.labels[0].innerText) ||
                      el.getAttribute('aria-label') || el.value);
        if (el.type === 'checkbox' && typed[label]) { value = typed[label] + '; ' + value; }  // all ticked
      } else if (el.hasAttribute('data-visaly-was')) {  // a list that opens shows its choice
        const holder = el.tagName === 'INPUT' && el.closest('[class*=control], [class*=container]');
        const chosen = holder && holder.parentElement &&
          holder.parentElement.querySelector('[class*=single-value], [class*=singleValue]');
        const now = chosen ? plain(chosen.innerText)
          : plain(el.innerText || el.getAttribute('aria-label') || el.value);
        value = now !== plain(el.getAttribute('data-visaly-was')) ? now : '';
      } else {
        value = String(el.value || '');
      }
      if (label && value.trim()) {
        typed[label] = value.trim().slice(0, 8000);
        let options = [];
        try { options = JSON.parse(el.getAttribute('data-visaly-options') || '[]'); } catch (e) { options = []; }
        kinds[label] = {kind: el.getAttribute('data-visaly-kind') || el.type || el.tagName.toLowerCase(), options};
      }
    });
    const now = JSON.stringify(typed);
    if (now !== state.told && now !== '{}') {
      state.told = now;
      call('/typed', {app: app, typed: typed, kinds: kinds});
    }
  };
  const stopWatch = () => {
    if (state.watchTimer) { clearInterval(state.watchTimer); state.watchTimer = null; }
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
    const text = (document.body.innerText || '').slice(0, 20000);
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
      document.addEventListener('input', note, true);  // as it is typed
      document.addEventListener('change', note, true);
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
      state.watchTimer = setInterval(tick, 2000);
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
    const here = later.filter((f) => f.hosts.some((h) => site(h) === site(location.hostname)));
    const next = later.find((f) => f.app === mine &&
        f.hosts.some((h) => site(h) === site(location.hostname))) ||
      (here.length === 1 ? here[0] : null);
    const atsHost = /(greenhouse\.io|lever\.co|ashbyhq\.com|workable\.com|smartrecruiters\.com|recruitee\.com|teamtailor\.com|personio\.(de|com)|bamboohr\.com|jobvite\.com|breezy\.hr|pinpointhq\.com|myworkdayjobs\.com|icims\.com|workday\.com|successfactors\.(com|eu)|taleo\.net)$/i
      .test(location.hostname);
    const form = forms.find((f) => same(location.href, f.url)) ||
      forms.find((f) => f.app === mine && (sameSite(f.url) || atsHost)) ||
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
    const answer = await call('/pending/' + form.app +
      (tab === null || tab === undefined ? '' : '?owner=' + encodeURIComponent(tab)));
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
