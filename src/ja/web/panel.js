// The Visaly panel beside the employer's form in Visaly's browser. Written by Visaly
// (handoff.py) and read from disk each time the panel opens, so a change needs no restart.
// It shows what Visaly filled in on the page in front, what is left for the candidate, and
// the other forms waiting; it can open another waiting form, filled in. It never touches
// the form itself, and nothing in it presses Submit.
(() => {
  const $ = (id) => document.getElementById(id);
  $('link').textContent = 'buttons ready ✓';  // script-alive proof
  const make = (tag, text, cls) => {
    const el = document.createElement(tag);
    if (text) { el.textContent = text; }
    if (cls) { el.className = cls; }
    return el;
  };
  const bounded = (work, fallback) => new Promise((resolve) => {
    let done = false;
    const finish = (value) => { if (!done) { done = true; clearTimeout(timer); resolve(value); } };
    const timer = setTimeout(() => finish(fallback), 3500);
    Promise.resolve().then(work).then(finish, () => finish(fallback));
  });
  const ask = (message) => new Promise((resolve) => {
    let done = false;
    const finish = (value) => { if (!done) { done = true; clearTimeout(timer); resolve(value); } };
    const timer = setTimeout(() => finish(null), 3500);
    try {
      chrome.runtime.sendMessage(message, (reply) => finish(chrome.runtime.lastError ? null : reply));
    } catch (error) { finish(null); }
  });
  const call = (path, body) => ask({op: 'call', path: path, body: body});
  const plural = (n, one) => n + ' ' + one + (n === 1 ? '' : 's');
  let reasons = [];  // why a job is declined: Visaly's list
  let opening = {};  // app -> when its Open was pressed, until Visaly shows it filling

  // the application the web page in front belongs to (set by the helper when it filled the
  // page). Opened as a tab of its own, the panel looks at the last web page used before it.
  const inFront = async () => {
    const tabs = (await bounded(() => chrome.tabs.query({currentWindow: true}).catch(() => []), []))
      .filter((t) => /^https?:/.test(t.url || ''));
    const tab = tabs.find((t) => t.active) ||
      tabs.sort((a, b) => (b.lastAccessed || 0) - (a.lastAccessed || 0))[0];
    if (!tab) { return null; }
    const claims = (await bounded(() => chrome.storage.session.get('claims').catch(() => ({})), {})).claims || {};
    return claims[tab.id] || null;
  };

  const showHere = (form, sent) => {
    const box = $('here');
    box.replaceChildren();
    if (sent) {
      box.append(make('div', sent.company, 'who'), make('div', sent.title, 'what'),
        make('div', 'Sent. The employer\'s page confirmed it, and Visaly has it on record.', 'state'));
      return;
    }
    if (!form) {
      box.append(make('div', 'This page is not one of your forms.', 'who'),
        make('div', 'Open a waiting form below and Visaly fills it in here, in this window.', 'tip'));
      return;
    }
    box.append(make('div', form.company, 'who'), make('div', form.title, 'what'));
    if (form.state === 'filling') {
      box.append(make('div', (form.progress || 'Filling in the form…'), 'state'));
      return;
    }
    if (form.state === 'failed') {
      box.append(make('div', form.note || 'The form could not be filled in.', 'state warn'));
      return;
    }
    if (form.code === 'signin' && !form.filled) {
      box.append(make('div', 'Sign in on this page with your own account. Then press Open ' +
        'filled form below and Visaly fills in the form.', 'state warn'));
      return;
    }
    // the one truthful status (Bit 10): never "filled" over anything left
    const done = make('div', form.status
      ? form.status.headline + '. ' + form.status.detail
      : 'Visaly filled in ' + plural(form.filled || 0, 'answer') +
        ((form.attached || []).includes('CV') ? ', CV attached' : '') +
        (form.attach ? '. Attach your CV by hand: this form took no file from Visaly.' : '.'),
      'state' + (form.status && form.status.tone === 'error' ? ' error'
        : form.status && form.status.tone !== 'ok' ? ' warn' : ''));
    box.append(done);
    // Bit 18: the same pre-submit verdict as the desk/card, from status
    if (form.status && form.status.trust) {
      const trust = form.status.trust;
      const line = make('div', trust.headline +
        (trust.warnings && trust.warnings.length ? '. ' + trust.warnings[0] : ''),
        'state' + (trust.ready ? '' : ' warn'));
      line.setAttribute('aria-live', 'polite');
      box.append(line);
    }
    if ((form.missing || []).length) {
      box.append(make('div', 'Still for you to answer on the page:', 'tip'));
      const list = make('ul', '', 'left');
      form.missing.slice(0, 8).forEach((label) => {
        const item = make('li', label);
        const why = (form.reasons || {})[label];
        if (why) { item.append(make('div', why[0].toUpperCase() + why.slice(1) + '.', 'why')); }
        list.append(item);
      });
      box.append(list);
    }
    box.append(make('div', 'Check every answer, pass the robot check if there is one, then ' +
      'press Submit on the page yourself. Visaly never presses it, and marks the job as sent ' +
      'when the employer confirms. Answers you type are kept for later forms, ' +
      'unless they are personal or legal, which stay with this application.', 'tip'));
  };

  const showWaiting = (forms, here) => {
    const box = $('waiting');
    box.replaceChildren();
    const others = forms.filter((form) => form.app_id !== here);
    $('waiting-title').textContent = others.length ? 'Waiting for you (' + others.length + ')' : 'Waiting for you';
    if (!others.length) {
      box.append(make('div', 'Nothing else is waiting.', 'empty'));
      return;
    }
    others.forEach((form) => {
      const row = make('div', '', 'row');
      row.append(make('div', form.company, 'who'), make('div', form.title, 'what'));
      let say = form.headline || '';
      let warn = false;
      if (form.state === 'filling') { say = (form.progress || 'Filling in the form…'); }
      else if (form.state === 'failed') { say = form.note; warn = true; }
      else if (form.state === 'ready') {
        say = form.status ? form.status.headline
          : 'Visaly filled in ' + plural(form.filled || 0, 'answer') +
            ((form.missing || []).length ? ', ' + form.missing.length + ' left for you' : '');
        warn = !!(form.status && form.status.tone !== 'ok');
      }
      row.append(make('div', say, warn ? 'say warn' : 'say'));
      const filling = form.state === 'filling';
      const busy = filling || Date.now() - (opening[form.app_id] || 0) < 20000;
      const button = make('button', filling ? 'Filling…' : busy ? 'Opening…' :
        form.state === 'ready' ? 'Open again' : form.code === 'signin' ? 'Open form' : 'Open form');
      button.disabled = busy || !form.own;
      if (!form.own && !busy) { button.textContent = 'In Visaly'; }
      button.title = form.own ? 'Opens the employer\'s form in a new tab here; Visaly fills in what it can' :
        'Handle this one in the Visaly app';
      button.addEventListener('click', async () => {
        opening[form.app_id] = Date.now();
        button.disabled = true;
        button.textContent = 'Opening…';
        const reply = await call('/open/' + form.app_id, {});
        if (!reply || reply.status !== 200) {
          delete opening[form.app_id];
          button.disabled = false;
          button.textContent = 'Try again';
          row.querySelector('.say').textContent = (reply && reply.json && reply.json.detail) ||
            'Visaly is not answering. Is the Visaly app running?';
          row.querySelector('.say').className = 'say warn';
        }
      });
      row.append(button);
      const no = make('select', '', 'decline');
      no.setAttribute('aria-label', 'Decline ' + form.company + ', ' + form.title);
      no.append(new Option('Decline this job\u2026', ''));
      (reasons || []).forEach((r) => no.append(new Option(r.label, r.code)));
      no.addEventListener('change', async () => {
        if (!no.value) { return; }
        no.disabled = true;
        const reply = await call('/decline/' + form.app_id, {reason: no.value});
        if (reply && reply.status === 200) { row.remove(); drawn = ''; return; }
        no.disabled = false;
        no.value = '';
        const say = row.querySelector('.say');
        if (say) {
          say.textContent = (reply && reply.json && reply.json.detail) ||
            'Visaly is not answering. Is the Visaly app running?';
          say.className = 'say warn';
        }
      });
      row.append(no);
      box.append(row);
    });
  };

  const showSent = (sent) => {
    const box = $('sent');
    box.replaceChildren();
    if (!sent.length) {
      box.append(make('div', 'Nothing sent yet.', 'empty'));
      return;
    }
    sent.forEach((row) => {
      const line = make('div', '', 'sent');
      line.append(make('b', row.company), document.createTextNode(', ' + row.title));
      box.append(line);
    });
  };

  let drawing = false, drawn = '';
  const draw = async () => {
    if (drawing) { return; }
    drawing = true;
    try {
      const [reply, here] = await Promise.all([call('/panel'), inFront()]);
      const link = $('link');
      if (!reply || reply.status !== 200 || !reply.json) {
        link.textContent = 'buttons ready ✓ · Visaly is not running';
        link.className = 'off';
        return;
      }
      link.textContent = 'buttons ready ✓';
      link.className = '';
      const data = reply.json;
      // redraw only when something changed: the panel polls, but a screen
      // reader is told once per change, not every poll (Bit 10)
      // An open decline menu must not be redrawn from under the person.
      if (document.activeElement &&
          document.activeElement.classList.contains('decline')) { return; }
      const signature = JSON.stringify([data, here]);
      if (signature === drawn) { return; }
      // A redraw replaces every row: remember the focused control so
      // keyboard focus is handed to its replacement, not dropped.
      const active = document.activeElement;
      const focusKey = active && active !== document.body &&
        (active.tagName === 'BUTTON' || active.tagName === 'SELECT')
        ? {tag: active.tagName,
           label: active.getAttribute('aria-label') || '',
           text: active.textContent || ''}
        : null;
      drawn = signature;
      const forms = data.forms || [];
      Object.keys(opening).forEach((app) => {
        if (forms.some((f) => f.app_id === app && f.state === 'filling')) { delete opening[app]; }
      });
      showHere(forms.find((f) => f.app_id === here) || null,
        here && !forms.some((f) => f.app_id === here) ? (data.sent || []).find((s) => s.app_id === here) : null);
      reasons = data.reasons || [];
      showWaiting(forms, here);
      showSent(data.sent || []);
      if (focusKey) {
        const match = [...document.querySelectorAll(
          'main button, main select')].find((el) =>
          el.tagName === focusKey.tag &&
          ((el.getAttribute('aria-label') || '') === focusKey.label) &&
          (focusKey.label || el.textContent === focusKey.text));
        if (match && !match.disabled) { match.focus({preventScroll: true}); }
      }
    } finally {
      drawing = false;
    }
  };

  chrome.tabs.onActivated.addListener(draw);
  chrome.tabs.onUpdated.addListener((id, change) => { if (change.status === 'complete') { draw(); } });
  chrome.storage.onChanged.addListener(draw);
  setInterval(() => { if (document.visibilityState === 'visible') { draw(); } }, 2500);
  draw();
})();
