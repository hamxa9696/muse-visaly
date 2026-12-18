"""Generic application-form walker for portals without a dedicated adapter.

Handles multi-page flows (Workday, SmartRecruiters, Personio, Teamtailor, Recruitee,
Workable, BambooHR and plain employer forms): start buttons, text fields, selects,
checkboxes, radio groups, custom listbox dropdowns and file uploads, step by step.

Safety model (same guarantees as the dedicated adapters):
- every step is answered by the screening resolver; a required field without an answer
  stops the run before anything is sent;
- CAPTCHA, sign-in walls and validation loops park the application with a reason;
- requests that send data (non-GET) or navigate are allowed only to the portal's own site;
- uploads are re-hashed against the generated documents;
- `begin()` persists the attempt immediately before the final click.

Each run writes a learned recipe for the host (labels that worked, step count, last park
reason) to the candidate folder; the next run tries those labels first.
"""

import hashlib
import json
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import (cdp_a11y, desktop, downloads, fillsession, gettoform,
               interact, ledger,
               naming, stage, steps, vision)
from . import guided as guided_mode  # Bit 17: `guided` below is a function; the module needs its own name
from .discovery import safe_url
from .inputs import digest
from .market import skill_root
from .portal import ACCOUNT_GATE, ANTI_BOT, CHECKED, RECEIPT, input_key

MAX_STEPS = 20  # long portals run 8+ steps; loops are caught by the graph
FILLABLE = {
    "text",
    "email",
    "tel",
    "url",
    "number",
    "textarea",
    "select",
    "checkbox",
    "radio",
    "listbox",
    "file",
    "date",
}
TWO_LEVEL = {"co", "com", "ac", "org", "net", "gov", "gv", "or", "ne"}
VALIDATION = (
    '[aria-invalid="true"], [role="alert"], .error, .errors, .field-error, '
    '[data-automation-id="errorMessage"]'
)
MORE_RECEIPTS = re.compile(
    r"bewerbung (?:wurde )?(?:erfolgreich )?(?:gesendet|eingegangen)|"
    r"sollicitatie is (?:ontvangen|verzonden)|candidature (?:a bien été )?envoyée|"
    r"thanks for applying|your application has been sent",
    re.IGNORECASE,
)

INSPECT = r"""() => {
  const out = []; let n = 0; const groups = {};
  // Forms built of web components (SmartRecruiters) keep their boxes inside shadow roots: every
  // search here goes into open shadow roots too, and a walk up leaves a shadow root by its host.
  const deep = (selector, root = document, found = []) => {
    found.push(...root.querySelectorAll(selector));
    for (const node of root.querySelectorAll('*')) {
      if (node.shadowRoot) deep(selector, node.shadowRoot, found);
      // a frame of the same site (a text editor drawn in one: TinyMCE, Froala,
      // CKEditor 4 — upstream 0728f3a); another site's frame stays closed
      let inner = null;
      try { inner = node.tagName === 'IFRAME' && node.contentDocument; } catch (e) { inner = null; }
      if (inner && inner.body) deep(selector, inner, found);
    }
    return found;
  };
  const up = node => node.parentElement ||
    (node.getRootNode && node.getRootNode() instanceof ShadowRoot ? node.getRootNode().host : null);
  const rootOf = el => (el && el.getRootNode && el.getRootNode().getElementById) ? el.getRootNode() : document;
  const squash = s => (s || '').replace(/\s+/g, ' ').trim();
  const text = el => el ? squash(el.textContent) : '';
  const visible = el => {
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
  };
  // the words the page ties to a box, not the box's own shown value (Teamtailor's list
  // button names its label and its own "Select an option")
  const byIds = (ids, el) => (ids || '').split(/\s+/).filter(Boolean)
    .map(id => rootOf(el).getElementById(id) || document.getElementById(id))
    .filter(node => node && !(el && el.contains && el.contains(node))).map(text).join(' ');
  // a box inside a web component: the component's own label attribute names it
  const hostLabel = el => {
    const root = el.getRootNode && el.getRootNode();
    const host = root instanceof ShadowRoot ? root.host : null;
    return host ? squash(host.getAttribute('label') || host.getAttribute('aria-label') ||
      [...(host.querySelectorAll(':scope > [slot=label], :scope > label'))].map(x => x.textContent).join(' ')) : '';
  };
  const labelOf = el => {
    let t = [...(el.labels || [])].map(label => {
      const copy = label.cloneNode(true);
      copy.querySelectorAll('input, select, textarea, option, svg').forEach(node => node.remove());
      return copy.textContent;
    }).join(' ');
    t = squash(t) || byIds(el.getAttribute('aria-labelledby'), el);
    // the accessible name's order (WAI-ARIA accname): label, aria-label, then the title a
    // pointer shows, then the placeholder; the coded name only when nothing says more
    return squash(t || el.getAttribute('aria-label') || hostLabel(el) || el.getAttribute('title') ||
      el.getAttribute('placeholder') || el.getAttribute('name') || '');
  };
  // An upload or a list whose own label only says what to do ("Choose file", "Select...")
  // takes its question from the words the page ties to it (Workable: "Resume" in a separate
  // tag), or from the nearest label above it in its own box.
  const GENERIC = /^(choose|select|upload|attach|browse|add|drop)( an?| your)?( files?| documents?| here)?\.{0,3}$|^(or )?drag and drop( here)?$/i;
  const controls = box => [...box.querySelectorAll('input:not([type=hidden]), select, textarea')];
  // The words a person reads in a box: not icons and their fallback text ("SVGs not supported
  // by this browser"), hidden text, a list's own choices or the box's current value.
  const ICONS = /svgs? (are )?not supported( by this browser)?\.?/gi;  // an icon's fallback text
  const JUNK = /svgs? (are )?not supported( by this browser)?\.?|select an option…?|select\.\.\.|choose an option…?|please select…?/gi;
  const wordsOf = (box, el) => {
    const copy = box.cloneNode(true);
    copy.querySelectorAll('svg, img, script, style, noscript, [aria-hidden=true], [hidden], [role=listbox], [role=option], option, input, select, textarea, button')
      .forEach(node => node.remove());
    let words = squash(copy.innerText || copy.textContent).replace(JUNK, ' ');
    const value = el && squash(el.value || el.textContent || '');
    if (value && value.length > 2) words = words.split(value).join(' ');
    return squash(words).replace(/^\*\s*|\s*\*$/g, '').trim();
  };
  // boxes whose question is the words in their own box (a table row, "City <input>"): a real
  // question even when the box itself carries only a coded name
  const asked = new WeakSet();
  const question = el => {
    for (const attr of ['aria-labelledby', 'aria-describedby']) {
      for (const id of (el.getAttribute(attr) || '').split(/\s+/).filter(Boolean)) {
        const t = text(rootOf(el).getElementById(id) || document.getElementById(id));
        if (t && !GENERIC.test(t)) return t;
      }
    }
    const mine = new Set([...(el.labels || [])]);
    // the boxes in a wrapper, also those inside its web components (SmartRecruiters draws
    // each question's box inside an spl-input: counted in its own root, the wrapper holding
    // the question's words would seem to hold no box at all)
    const boxes = box => deep('input:not([type=hidden]), select, textarea', box);
    let box = up(el);
    for (let i = 0; i < 10 && box && box !== document.body; i++, box = up(box)) {
      if (boxes(box).some(other => other !== el && other.type !== el.type)) break;
      // a component that carries its question as an attribute and draws it itself
      const named = box !== el && box.tagName.includes('-') &&
        squash(box.getAttribute('label') || box.getAttribute('question') || box.getAttribute('aria-label') || '');
      if (named && !GENERIC.test(named) && boxes(box).length === 1) return named.replace(/^\*\s*|\s*\*$/g, '').trim();
      const near = [...box.querySelectorAll('label, legend, [id$=_label], [id$=-label], [class*=label i]')]
        .find(node => !mine.has(node) && !node.contains(el) && text(node) && !GENERIC.test(text(node)) &&
          (node.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING));
      if (near) return text(near).replace(/^\*\s*|\s*\*$/g, '').trim();
      if (boxes(box).length === 1) {  // the words in its own box (a heading over the box)
        // the words outside the part that holds the box: its question, not what sits
        // beside the box itself (a unit such as "GBP", a hint)
        let branch = el;
        while (branch && up(branch) !== box) branch = up(branch);
        const at = branch && branch.parentElement === box ? [...box.children].indexOf(branch) : -1;
        let own = '';
        if (at >= 0) {
          const copy = box.cloneNode(true);
          copy.children[at].remove();
          own = wordsOf(copy, null);
        }
        if (!(own.length > 3) || GENERIC.test(own)) own = wordsOf(box, el);
        if (own.length > 3 && !GENERIC.test(own)) { asked.add(el); return own.slice(0, 300); }
      }
    }
    return '';
  };
  // A choice with no legend (Workable): the question is the words in the group's own box that
  // are not its choices. Never the input's name (a code like "CA_34934").
  const groupQuestion = (el, name) => {
    let box = up(el);
    for (let i = 0; i < 7 && box && box !== document.body; i++, box = up(box)) {
      const mine = controls(box).filter(o => o.type === 'radio' && o.name === name);
      if (controls(box).length > mine.length) break;
      let t = ' ' + wordsOf(box, null) + ' ';
      for (const o of mine) {
        const said = labelOf(o);
        if (said) t = t.split(said).join(' ');
      }
      t = squash(t.replace(/\b(yes|no)\b/gi, ' ')).replace(/^\*\s*|\s*\*$/g, '').trim();
      if (t.length > 3) return t.slice(0, 300);
    }
    return '';
  };
  // a box in a frame of the same site (a text editor) asks what the page says
  // around the frame; the editor's own hidden textarea keeps the page's label
  const framed = el => el.ownerDocument !== document && el.ownerDocument.defaultView &&
    el.ownerDocument.defaultView.frameElement;
  const frameLabel = frame => {
    for (let box = frame.parentElement, i = 0; box && i < 4; box = box.parentElement, i++) {
      const hidden = [...box.querySelectorAll('textarea, input:not([type=hidden])')].find(b => !visible(b));
      const said = hidden && squash([...(hidden.labels || [])].map(l => l.textContent).join(' '));
      if (said) return said;
    }
    return question(frame) || fieldLabel(frame);
  };
  const fieldLabel = el => {
    const t = squash(labelOf(el).replace(ICONS, ' '));
    if (nameOnly(el)) return question(el) || t;  // its own name is a code, not a question
    return t && !GENERIC.test(t) ? t : (question(el) || t);
  };
  const nameOnly = el => !squash([...(el.labels || [])].map(l => l.textContent).join(' ')) &&
    !byIds(el.getAttribute('aria-labelledby'), el) && !el.getAttribute('aria-label') && !hostLabel(el) &&
    !el.getAttribute('title') && !el.getAttribute('placeholder') && !!el.getAttribute('name');
  deep('[data-rc]').forEach(el => el.removeAttribute('data-rc'));
  const selector = 'input, select, textarea, [role=combobox]:not(input), ' +
    'button[aria-haspopup=listbox], button[aria-haspopup=menu][aria-labelledby], ' +
    '[role=switch], [contenteditable=true], [contenteditable=""]';
  // a list's prompt, not an answer: an empty value, or a value or text that says none was
  // chosen (JazzHR: "-- No answer --" with the value resumator_no_selection)
  const unpicked = o => o.value === '' || /no_?selection|^null$|^none$/i.test(o.value) ||
    /^(--|—|-\s|select\b|choose\b|please (select|choose)|no answer\b|bitte (wählen|auswählen)|sélectionnez|choisissez|kies\b|selecciona|seleziona)/i.test(squash(o.text));
  // the choices of a list drawn as a button and a menu (Teamtailor: role=menuitemradio)
  const menuChoices = el => {
    const box = el.getAttribute('aria-controls') && rootOf(el).getElementById(el.getAttribute('aria-controls'));
    return box ? [...box.querySelectorAll('[role=option], [role=menuitemradio], [role=menuitemcheckbox], [role=menuitem]')]
      .map(text).filter(Boolean).slice(0, 80) : [];
  };
  const tag0 = el => el.tagName;
  for (const el of deep(selector)) {
    if (el.closest('header, nav, footer, [role=search], [role=navigation]')) continue;
    if (el.disabled) continue;
    // a readonly date box is still a question when a calendar button beside
    // it opens the picker (MUI, Ant, PrimeReact); other readonly boxes are
    // the page's own words, not questions
    const datepicker = !!(el.readOnly && tag0(el) === 'INPUT' &&
      (/\b(dd|mm|yyyy)\b/i.test(el.getAttribute('placeholder') || '') ||
       /date|dob|birth|available|start/i.test(fieldLabel(el)) ||
       (el.parentElement && [...el.parentElement.querySelectorAll('button')]
         .some(b => /calendar|choose date/i.test(b.getAttribute('aria-label') || '')))));
    if (el.readOnly && !datepicker) continue;
    const tag = el.tagName;
    // a text editor (rich text: Quill, Draft, ProseMirror) is a long text box; its inner
    // paragraphs are part of it
    const rich = el.isContentEditable && !['INPUT', 'TEXTAREA'].includes(tag);
    if (rich && el.parentElement && el.parentElement.isContentEditable) continue;
    const type = rich ? 'textarea'
      : el.getAttribute('role') === 'switch' ? 'checkbox'
      : tag === 'INPUT' ? el.type
      : (tag === 'BUTTON' || el.getAttribute('role') === 'combobox') ? 'listbox'
      : tag.toLowerCase();
    if (type === 'password') { if (visible(el)) out.push({id: -1, type: 'password'}); continue; }
    if (['hidden', 'submit', 'button', 'reset', 'search', 'image'].includes(type)) continue;
    const required = el.required || el.getAttribute('aria-required') === 'true' ||
      !!el.closest('[aria-required=true]');
    if (type === 'radio') {
      if (!visible(el) && !(el.labels && [...el.labels].some(visible))) continue;
      const key = el.name || ('anon-' + n);
      if (!groups[key]) {
        const box = el.closest('fieldset, [role=radiogroup]');
        let question = '';
        if (box) {
          const legend = box.querySelector('legend');
          question = legend ? text(legend)
            : squash(box.getAttribute('aria-label')) || byIds(box.getAttribute('aria-labelledby'), box);
        }
        question = question || groupQuestion(el, el.name);
        groups[key] = {id: n++, type: 'radio', label: question || key, required, options: [],
                       unnamed: !question, accepts: '', value: ''};
        out.push(groups[key]);
      }
      const group = groups[key];
      el.setAttribute('data-rc', group.id + ':' + group.options.length);
      group.options.push(labelOf(el));
      group.required = group.required || required;
      if (el.checked) group.value = labelOf(el);
      continue;
    }
    if (type !== 'file' && !visible(el)) continue;
    const id = n++;
    el.setAttribute('data-rc', String(id));
    out.push({
      id, type, label: framed(el) ? frameLabel(framed(el)) : fieldLabel(el), required, accepts: el.getAttribute('accept') || '',
      named: nameOnly(el) && !asked.has(el),
      // what the page coded the box as, for browsers' autofill: read when its label is weak
      auto: (el.getAttribute('autocomplete') || '').toLowerCase().slice(0, 60),
      code: squash((el.getAttribute('name') || '') + ' ' + (el.id || '')).slice(0, 80),
      options: tag === 'SELECT'
        ? [...el.options].filter(o => !unpicked(o)).map(o => o.text.trim())
        : tag === 'BUTTON' ? menuChoices(el) : [],
      ...(datepicker ? {datepicker: true} : {}),
      value: type === 'checkbox'
        ? ((el.checked || el.getAttribute('aria-checked') === 'true') ? 'yes' : '')
        : tag === 'SELECT' ? (el.selectedOptions[0] && !unpicked(el.selectedOptions[0]) ? squash(el.selectedOptions[0].text) : '')
        : type === 'listbox' ? '' : rich ? squash(el.innerText) : (el.value || ''),
      ...(rich ? {rich: true} : {}),
    });
  }
  // Choices drawn without inputs: radio buttons and tick boxes made of divs (role=radio,
  // role=checkbox) and yes/no shown as buttons that stay pressed (aria-pressed). One question
  // each, its choices numbered as a radio group's are.
  const on = o => o.getAttribute('aria-checked') === 'true' || o.getAttribute('aria-pressed') === 'true';
  for (const box of deep('[role=radiogroup], [role=group], fieldset')) {
    if (box.closest('header, nav, footer') || !visible(box)) continue;
    const opts = [...box.querySelectorAll(
      '[role=radio], [role=checkbox]:not([role=switch]), button[aria-pressed]:not([role=switch])')]
      .filter(o => !o.hasAttribute('data-rc') && o.parentElement.closest('[role=radiogroup], [role=group], fieldset') === box &&
        !o.querySelector('input') && visible(o));
    if (!opts.length) continue;
    const names = opts.map(o => squash(o.getAttribute('aria-label') || o.textContent));
    let label = text(box.querySelector(':scope > legend')) || squash(box.getAttribute('aria-label')) ||
      byIds(box.getAttribute('aria-labelledby'), box);
    if (!label) {
      let t = ' ' + wordsOf(box, null) + ' ';
      for (const said of names) t = t.split(said).join(' ');
      label = squash(t).replace(/^\*\s*|\s*\*$/g, '').slice(0, 300);
    }
    if (!label) continue;
    const id = n++;
    opts.forEach((o, i) => o.setAttribute('data-rc', id + ':' + i));
    out.push({id, type: 'radio', drawn: true, many: opts.every(o => o.getAttribute('role') === 'checkbox'),
              label, options: names, accepts: '',
              required: box.getAttribute('aria-required') === 'true' || /\*\s*$/.test(label),
              value: opts.filter(on).map(o => squash(o.textContent)).join(', ')});
  }
  // an icon's fallback text is never a question (Workable: "SVGs not supported by this browser")
  for (const f of out) if (f.label) f.label = squash(String(f.label).replace(ICONS, ' '));
  return out;
}"""

# Completeness accounting (Muse Visaly Bit 2): three independent inventories of
# one form step, collected in the page so the candidate's browser helper and the
# automatic walker are judged by exactly the same reading. The DOM inventory
# knows native controls, frames and components; the accessibility inventory
# knows roles and accessible names (computed in-page: the helper has no
# Playwright/CDP, and one collector for both paths beats two readings that can
# drift; no new dependency, same on Mac and Windows); the tab inventory knows
# what sequential keyboard focus reaches. ja.ledger reconciles them.
# Outcomes ({filled: [labels], reasons: {label: reason}}) mark what filling did;
# the returned summary mirrors ja.ledger for the card, and the inventories go
# back to Visaly, which reconciles them authoritatively before recording.
LEDGER_JS = r"""(outcomes) => {
  outcomes = outcomes || {};
  const filledCounts = {};
  for (const x of outcomes.filled || []) {
    const k = String(x).toLowerCase();
    filledCounts[k] = (filledCounts[k] || 0) + 1;
  }
  const reasons = outcomes.reasons || {};
  const squash = t => String(t || '').replace(/\s+/g, ' ').trim();
  const up = node => node.parentElement || (node.getRootNode && node.getRootNode().host) || null;
  const closestUp = (node, sel) => {
    for (let n = node; n; n = up(n)) if (n.matches && n.matches(sel)) return n;
    return null;
  };
  const shown = el => {
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && r.right > 0 && r.bottom > 0 &&
      s.display !== 'none' && s.visibility !== 'hidden';
  };
  const labelShown = el => (el.labels && [...el.labels].some(shown)) ||
    (el.id && [...document.querySelectorAll('label[for="' + CSS.escape(el.id) + '"]')].some(shown));
  const ariaHidden = el => !!closestUp(el, '[aria-hidden="true"]');
  const inNav = el => !!closestUp(el, 'header, nav, footer, [role=navigation], [role=banner], [role=contentinfo]');
  const textOf = el => squash(el.innerText || el.textContent || '').slice(0, 160);
  const accName = el => {
    const by = el.getAttribute && el.getAttribute('aria-labelledby');
    if (by) {
      const root = el.getRootNode();
      const parts = by.split(/\s+/).map(id => {
        const n = (root.getElementById && root.getElementById(id)) || document.getElementById(id);
        return n ? textOf(n) : '';
      }).filter(Boolean);
      if (parts.length) return parts.join(' ');
    }
    if (el.getAttribute && el.getAttribute('aria-label')) return squash(el.getAttribute('aria-label'));
    if (el.labels && el.labels.length) return squash([...el.labels].map(textOf).join(' '));
    const host = el.getRootNode && el.getRootNode().host;
    if (host && host.getAttribute && host.getAttribute('aria-label')) return squash(host.getAttribute('aria-label'));
    if (el.placeholder) return squash(el.placeholder);
    if (el.title) return squash(el.title);
    return '';
  };
  const wrapperLabel = el => {
    // the question's words drawn beside the box, when no label names it
    // (a code like QA_12703466 is never a question's name)
    for (let box = up(el), depth = 0; box && depth < 4; box = up(box), depth += 1) {
      if (!box.querySelectorAll) continue;
      for (const node of box.querySelectorAll('legend, strong, span, p, label, div')) {
        if (node.contains(el) || node.querySelector('input, select, textarea, button')) continue;
        const words = textOf(node).replace(/SVGs not supported by this browser\.?/gi, '').trim();
        if (words && words.length > 2 && words.length < 160) return words;
      }
    }
    return '';
  };
  const codeLike = text => /^[A-Za-z]{1,5}_?\d{4,}$/.test(text || '') ||
    !/[a-z]/i.test(text || '');
  const groupLabel = el => {
    const box = closestUp(el, 'fieldset, [role=radiogroup], [role=group]');
    if (!box) return '';
    const legend = box.querySelector && box.querySelector('legend');
    return squash((legend && textOf(legend)) || box.getAttribute('aria-label') ||
      accName(box) || '');
  };
  const IMPLICIT = {SELECT: 'combobox', TEXTAREA: 'textbox', BUTTON: 'button', SUMMARY: 'button'};
  const roleOf = el => {
    const role = (el.getAttribute && el.getAttribute('role') || '').split(/\s+/)[0];
    if (role) return role;
    const tag = el.tagName;
    if (tag === 'A') return el.hasAttribute('href') ? 'link' : '';
    if (tag === 'INPUT') {
      const t = (el.type || 'text').toLowerCase();
      return {checkbox: 'checkbox', radio: 'radio', range: 'slider', number: 'spinbutton',
              search: 'searchbox', submit: 'button', button: 'button', reset: 'button',
              image: 'button', file: 'button', hidden: '', password: 'textbox'}[t] || 'textbox';
    }
    if (el.isContentEditable) return 'textbox';
    return IMPLICIT[tag] || '';
  };
  const QUESTION_ROLES = new Set(['textbox', 'combobox', 'listbox', 'radio', 'checkbox',
    'switch', 'slider', 'spinbutton', 'searchbox']);
  const NAV_ROLES = new Set(['button', 'link', 'tab', 'menuitem', 'treeitem', 'option']);
  const SKIP_ROLES = new Set(['presentation', 'none', 'img', 'heading', 'list', 'listitem',
    'alert', 'status', 'group', 'radiogroup', 'form', 'region', 'main', 'dialog',
    'tooltip', 'separator', 'progressbar', 'table', 'row', 'cell', 'grid', 'tablist',
    'menu', 'menubar', 'toolbar', 'navigation', 'banner', 'contentinfo', 'complementary']);
  const SEL = 'input, select, textarea, button, a[href], summary, canvas, iframe, ' +
    '[role], [contenteditable], [tabindex]';
  const elements = [];
  const scan = (root, frameLabel) => {
    for (const el of root.querySelectorAll(SEL)) elements.push([el, frameLabel]);
    for (const el of root.querySelectorAll('*')) {
      if (el.shadowRoot) scan(el.shadowRoot, frameLabel);
      else if (el.tagName === 'IFRAME') {
        let doc = null;
        try { doc = el.contentDocument; } catch (e) { doc = null; }
        if (doc && doc.body) scan(doc, frameLabel || 'a frame on the page');
      } else if (el.tagName.includes('-')) elements.push([el, frameLabel]);
    }
  };
  scan(document, '');
  const inventories = {dom: [], a11y: [], tab: []};
  const seen = new Set();
  let seq = 0;
  const idOf = el => {
    if (!el.__visalyLedgerId) el.__visalyLedgerId = 'L' + (++seq) + ':' +
      (el.tagName || '') + ':' + (el.name || el.id || '');
    try { el.setAttribute('data-visaly-ledger', el.__visalyLedgerId); } catch (e) {}
    return el.__visalyLedgerId;
  };
  const valuePresent = el => {
    const t = (el.type || '').toLowerCase();
    if (t === 'checkbox' || t === 'radio') return !!el.checked;
    if (t === 'file') return !!(el.files && el.files.length);
    if (el.tagName === 'SELECT') return !!el.value;
    if ('value' in el) return !!String(el.value || '').trim();
    if (el.isContentEditable) return !!squash(el.textContent);
    if (el.getAttribute && el.getAttribute('aria-checked') === 'true') return true;
    if (el.getAttribute && ['listbox', 'menu'].includes(el.getAttribute('aria-haspopup') || '')) {
      const shownText = textOf(el);
      return !!shownText && !/^(select|choose|please select)/i.test(shownText);
    }
    if (el.getAttribute && el.getAttribute('aria-valuenow')) return true;
    return false;
  };
  const trapLike = el => {
    if (el.getAttribute && el.getAttribute('data-visaly-trap')) return true;
    const t = (el.type || '').toLowerCase();
    if (!['text', 'email', 'tel', 'url', 'search', ''].includes(t) || el.tagName !== 'INPUT') return false;
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    const hidden = r.width < 3 || r.height < 3 || r.bottom < 0 || r.right < 0 ||
      parseFloat(s.opacity) < 0.05 || s.visibility === 'hidden' || s.display === 'none' ||
      ariaHidden(el);
    return hidden && !labelShown(el) && !el.getAttribute('aria-label');
  };
  const FORMY = /input|select|field|form|picker|upload|checkbox|radio|switch|slider|date|phone|combobox|textbox|textarea|dropzone|signature/i;
  const add = (source, entry) => inventories[source].push(entry);
  for (const [el, frameLabel] of elements) {
    if (seen.has(el) || closestUp(el, '#visaly-note')) continue;
    seen.add(el);
    const tag = el.tagName, type = (el.type || '').toLowerCase(), role = roleOf(el);
    if (role && SKIP_ROLES.has(role) && !QUESTION_ROLES.has(role) &&
        tag !== 'CANVAS') continue;
    // an open choice list belongs to the box that opened it; only a list a
    // person can tab to and operate itself is its own question
    if ((role === 'listbox' || role === 'menu') && el.tabIndex < 0) continue;
    if (tag.includes('-') && (el.shadowRoot || el.querySelector(SEL))) continue;
    const native = ['INPUT', 'SELECT', 'TEXTAREA', 'BUTTON', 'A', 'SUMMARY'].includes(tag);
    const custom = tag.includes('-');
    const editable = !!el.isContentEditable;
    const tabbable = !el.disabled && el.tabIndex >= 0 && shown(el) &&
      !(tag === 'INPUT' && type === 'hidden');
    const inDom = native || editable || tag === 'CANVAS' || tag === 'IFRAME' || custom;
    const inA11y = !!role && (QUESTION_ROLES.has(role) || NAV_ROLES.has(role)) &&
      !ariaHidden(el) && (shown(el) || labelShown(el));
    const inTab = tabbable && (native || editable || el.hasAttribute('tabindex') ||
      QUESTION_ROLES.has(role) || NAV_ROLES.has(role));
    if (!inDom && !inA11y && !inTab) continue;
    let label = accName(el) || (QUESTION_ROLES.has(role) ? groupLabel(el) : '') ||
      (NAV_ROLES.has(role) || tag === 'BUTTON' || tag === 'A' ? textOf(el) : '');
    if ((type === 'radio' || type === 'checkbox') && groupLabel(el)) label = groupLabel(el);
    if (QUESTION_ROLES.has(role) && (!label || codeLike(label) ||
        type === 'radio' || type === 'checkbox')) {
      const words = wrapperLabel(el);
      if (words && (!label || codeLike(label) ||
          ((type === 'radio' || type === 'checkbox') && label.length <= 30 &&
           words.length > label.length)))
        label = words;
    }
    if (!label && !codeLike(squash(el.name || el.id || '')))
      label = squash(el.name || el.id || '');
    label = label.replace(/\s*\*\s*$/, '').slice(0, 200);
    if (['listbox', 'menu'].includes(el.getAttribute('aria-haspopup') || '')) {
      const shownText = textOf(el);
      if (shownText && label.toLowerCase().endsWith(shownText.toLowerCase()))
        label = label.slice(0, label.length - shownText.length).trim();
      label = label.replace(/\s*(select|choose)( an? option)?\.{0,3}$/i, '').trim() || label;
    }
    const required = !!el.required || el.getAttribute('aria-required') === 'true' ||
      !!(closestUp(el, '[aria-required="true"]')) || /\*\s*$/.test(accName(el));
    const box = el.getBoundingClientRect();
    const entry = {id: idOf(el), label, type: type || tag.toLowerCase(), role,
                   required, question: true, expected: [],
                   rect: {x: box.x, y: box.y, width: box.width, height: box.height},
                   kit_hint: tag.toLowerCase() + ':' + (role || '') + ':' +
                     String(el.className && el.className.baseVal !== undefined
                       ? el.className.baseVal : el.className || '')
                       .split(/\s+/)[0].replace(/[0-9].*$/, '').slice(0, 24)};
    if (frameLabel) entry.note = 'inside ' + frameLabel;
    // groups and composites count once
    if ((type === 'radio' || type === 'checkbox') && el.name)
      entry.group = type + ':' + el.name;
    else if (role === 'radio' || role === 'checkbox' ||
             (tag === 'BUTTON' && el.hasAttribute('aria-pressed'))) {
      const box = closestUp(el, '[role=radiogroup], [role=group], fieldset');
      if (box) {
        entry.group = 'drawn:' + idOf(box);
        const named = groupLabel(el);
        if (named) label = named.replace(/\s*\*\s*$/, '');
        entry.label = label;
      }
    }
    const datePart = /\b(day|month|year|dd|mm|yyyy)\b/i.test(label + ' ' + (el.name || ''));
    if (datePart && closestUp(el, 'fieldset, [role=group]')) {
      entry.group = 'date:' + idOf(closestUp(el, 'fieldset, [role=group]'));
      const named = groupLabel(el);
      if (named) { label = named.replace(/\s*\*\s*$/, ''); entry.label = label; }
    }
    if (/calling code|country code|dial/i.test(label + ' ' +
          (el.getAttribute('aria-label') || '')) || type === 'tel') {
      for (let box = el.parentElement, depth = 0; box && depth < 4;
           box = box.parentElement, depth += 1) {
        if (box.querySelector && box.querySelector('input[type=tel]') &&
            [...box.querySelectorAll('button')].some(b =>
              /calling code|country code|dial/i.test(b.getAttribute('aria-label') || ''))) {
          entry.group = 'phone:' + idOf(box);
          if (type === 'tel') entry.label = label;
          break;
        }
      }
    }
    if (el.getAttribute && el.getAttribute('aria-setsize'))
      entry.note = 'a long list shown a part at a time';
    // dispositions the collector can already see
    if (tag === 'IFRAME') {
      const src = el.src || '';
      const r = el.getBoundingClientRect();
      if (/captcha|recaptcha|hcaptcha|turnstile/i.test(src)) {
        entry.question = false; entry.not_question_reason = 'a robot check, left to you';
      } else if (r.width < 10 || r.height < 10 || !shown(el)) {
        entry.question = false; entry.not_question_reason = 'a hidden frame, not a question';
      } else if (!el.contentDocument &&
                 /payment|checkout|card|cvv|bank|stripe|adyen|paypal/i.test((el.src || '') + ' ' + label)) {
        // a payment-like frame: accounted and parked, never guided into
        entry.uninspectable = 'Visaly cannot look inside this part of the form ' +
          '(it comes from another site): fill it in yourself';
        entry.label = label || 'a frame from another site';
        entry.sensitive = true;
      } else if (!el.contentDocument &&
                 (/form|apply|upload|sign|question|survey/i.test((el.src || '') + ' ' + label) ||
                  (r.width > 300 && r.height > 200 &&
                   !/chat|help|support|cookie|consent|video|map/i.test((el.src || '') + ' ' + label)))) {
        entry.uninspectable = 'Visaly cannot look inside this part of the form ' +
          '(it comes from another site): fill it in yourself';
        entry.label = label || wrapperLabel(el) || 'a frame from another site';
      } else continue;  // same-origin: its own boxes were inventoried
      entry.expected = ['dom'];
    } else if (custom && !el.shadowRoot && !el.querySelector(SEL)) {
      // a closed web component: only a problem when it looks like a question
      if (!(FORMY.test(tag) || QUESTION_ROLES.has(role) || (label && el.tabIndex >= 0)) || !shown(el)) continue;
      if (/signature/i.test(tag + ' ' + label)) entry.signature = true;
      else entry.uninspectable = 'Visaly cannot look inside this part of the form ' +
        '(a closed component): fill it in yourself';
      entry.label = label || wrapperLabel(el) || tag.toLowerCase();
      entry.expected = ['dom'];
    } else if (tag === 'CANVAS') {
      if (/sign/i.test(label + ' ' + (el.className || ''))) {
        entry.signature = true;
        entry.label = label.replace(/\s*signature pad$/i, '').trim() || 'Signature';
        label = entry.label;
      }
      else if (el.tabIndex >= 0 || role || label) {
        entry.uninspectable = 'Visaly cannot look inside this drawn box: fill it in yourself';
        entry.label = label || 'a drawn box';
      } else continue;  // decoration or a chart
      entry.expected = inTab ? ['dom', 'tab'] : ['dom'];
    } else if (type === 'hidden') {
      entry.question = false; entry.not_question_reason = 'a hidden field, not a question';
      entry.expected = ['dom'];
    } else if (type === 'password') {
      entry.question = false;
      entry.not_question_reason = 'a sign-in box, handled by waiting for you';
      entry.expected = ['dom'];
    } else if (trapLike(el)) {
      entry.honeypot = true; entry.expected = ['dom'];
    } else if (!QUESTION_ROLES.has(role) &&
               type !== 'file' &&
               !(tag === 'BUTTON' && el.hasAttribute('aria-pressed') &&
                 closestUp(el, '[role=radiogroup], [role=group], fieldset')) &&
               !['listbox', 'menu'].includes(el.getAttribute('aria-haspopup') || '') &&
               (NAV_ROLES.has(role) || tag === 'BUTTON' || tag === 'A' || tag === 'SUMMARY')) {
      entry.question = false;
      entry.not_question_reason = inNav(el) ? 'site navigation' : 'a button or link, not a question';
      entry.expected = ['dom', 'a11y'];
      if (!el.disabled && el.tabIndex >= 0) entry.expected.push('tab');
    } else if (!QUESTION_ROLES.has(role) && !native && !editable) {
      // a tab stop with no role and no native control: div-soup. Accounted,
      // never silently skipped; a plain-looking one is parked as unread.
      if (!inTab) continue;
      if (!closestUp(el, 'form') && !/\?\s*$/.test(label) &&
          el.getAttribute('aria-required') !== 'true') {
        entry.question = false;
        entry.not_question_reason = 'a tab stop outside the form, not a question';
        entry.expected = ['tab'];
      } else entry.parked_reason = 'Visaly could not read this box — it needs your eyes: fill it in yourself';
      entry.label = label || textOf(el) || 'a box without a name';
      entry.expected = ['tab'];
    } else {
      entry.question = true;
      entry.expected = native || editable ? ['dom', 'a11y'] : ['a11y'];
      if (type === 'file' && !shown(el)) entry.expected = ['dom'];  // its button stands for it
      else if (!el.disabled && el.tabIndex >= 0) entry.expected.push('tab');
      if (el.disabled) entry.disabled = true;
      if (el.readOnly) entry.readonly = true;
      if (required && !shown(el) && !labelShown(el) && type !== 'file' &&
          !ariaHidden(el) && el.tabIndex !== -1) {
        entry.parked_reason = 'Visaly could not read this required box: it is ' +
          'hidden on the page, so check it yourself';
        entry.expected = ['dom'];
      }
    }
    if (entry.question && valuePresent(el)) entry.value_present = true;
    if (entry.question && filledCounts[label.toLowerCase()] &&
        (['file', 'listbox', 'combobox', 'radio', 'checkbox'].includes(type) ||
         ['combobox', 'listbox', 'radio', 'checkbox', 'switch'].includes(role) ||
         ['listbox', 'menu'].includes(el.getAttribute('aria-haspopup') || '')))
      entry.filled_candidate = true;
    if (entry.question && reasons[label] && !entry.parked_reason)
      entry.parked_candidate = String(reasons[label]).slice(0, 300);
    if (inDom) add('dom', entry);
    if (inA11y) add('a11y', entry);
    if (inTab) add('tab', entry);
  }
  // reconcile for the card; ja.ledger repeats this authoritatively
  const merged = new Map();
  for (const source of ['dom', 'a11y', 'tab']) {
    for (const e of inventories[source]) {
      const key = e.group ? 'group:' + e.group : 'id:' + e.id;
      const held = merged.get(key) || {...e, sources: []};
      held.sources = [...new Set([...held.sources, source])];
      held.required = held.required || e.required;
      held.value_present = held.value_present || e.value_present;
      held.sensitive = held.sensitive || e.sensitive;
      held.filled = held.filled || e.filled;
      held.filled_candidate = held.filled_candidate || e.filled_candidate;
      held.parked_candidate = held.parked_candidate || e.parked_candidate;
      held.parked_reason = held.parked_reason || e.parked_reason;
      held.uninspectable = held.uninspectable || e.uninspectable;
      held.signature = held.signature || e.signature;
      held.honeypot = held.honeypot || e.honeypot;
      if (e.label && (!held.label ||
          (key.startsWith('group:phone:') && /country code|calling code/i.test(held.label)) ||
          (!key.startsWith('group:') && e.label.length > held.label.length)))
        held.label = e.label;
      merged.set(key, held);
    }
  }
  // H4: a label-keyed filled/reason outcome accounts duplicates only
  // when its count matches the duplicate count exactly.
  const labelTotals = {};
  for (const e of merged.values()) {
    const k = String(e.label || '').toLowerCase();
    labelTotals[k] = (labelTotals[k] || 0) + 1;
  }
  for (const e of merged.values()) {
    const k = String(e.label || '').toLowerCase();
    if (e.filled_candidate && filledCounts[k] >= labelTotals[k]) e.filled = true;
    if (e.parked_candidate && !e.parked_reason &&
        (labelTotals[k] <= 1 || filledCounts[k] === undefined))
      e.parked_reason = e.parked_candidate;
    delete e.filled_candidate; delete e.parked_candidate;
  }
  const reasonCode = (reason) => {
    const t = String(reason || '').toLowerCase();
    if (/password|passcode|\botp\b|verification code|security code|one[- ]time|never types|never handles/.test(t)) return 'never_touch';
    if (/captcha|robot check|human verification/.test(t)) return 'captcha';
    if (/assessment|measures your own ability|take the test/.test(t)) return 'assessment';
    if (/declaration|consent|never agrees|never declares|only you can tick/.test(t)) return 'declaration';
    if (/bank|payment|card number|cvv|sort code|iban/.test(t)) return 'payment';
    if (/another person|their details/.test(t)) return 'other_person';
    if (/who is filling|human or|automation question/.test(t)) return 'automation';
    if (/sensitive|diversity|personal question|identity or right-to-work/.test(t)) return 'sensitive';
    if (/could not read|cannot read|needs your eyes|hidden on the page/.test(t)) return 'unread';
    if (/signature|sign it|only you can sign/.test(t)) return 'signature';
    if (/cannot look inside|could not look inside/.test(t)) return 'uninspectable';
    if (/one way but not another/.test(t)) return 'disagreement';
    if (/required box is still empty/.test(t)) return 'required_empty';
    return 'left';
  };
  const DECLARATION = /\bi (confirm|declare|agree|consent|certify|understand|acknowledge|accept)\b|declaration|\bconsent\b|privacy (notice|policy)|terms (and|&|of)|i have read|truthful|accurate and complete|gdpr|data protection/i;
  const counts = {filled: 0, parked: 0, honeypot: 0, 'not-a-question': 0, uninspectable: 0};
  const parked = [];
  for (const e of merged.values()) {
    let disposition, reason = '', code = '';
    if (e.honeypot) disposition = 'honeypot';
    else if (e.signature) { disposition = 'parked'; reason = 'this asks for a signature: only you can sign it'; code = 'signature'; }
    else if (!e.question) disposition = 'not-a-question';
    else if (DECLARATION.test(e.label || '') && !e.filled) {
      disposition = 'parked'; code = 'declaration';
      reason = 'a declaration or consent: only you can tick this, if it is true';
    }
    else if (e.uninspectable) { disposition = 'uninspectable'; reason = e.uninspectable; code = 'uninspectable'; }
    else if (e.parked_reason) { disposition = 'parked'; reason = e.parked_reason; code = reasonCode(e.parked_reason); }
    else if (e.filled || e.value_present) disposition = 'filled';
    else if ((e.disabled || e.readonly) && !e.required) disposition = 'not-a-question';
    else if (e.disabled || e.readonly) { disposition = 'parked'; reason = 'this box is switched off on the page: check it yourself'; code = 'disabled'; }
    else if ((e.expected || []).some(s => !e.sources.includes(s))) {
      disposition = 'parked'; code = 'disagreement';
      reason = 'Visaly could see this box one way but not another, so it could ' +
        'not be sure what it asks: fill it in yourself';
    } else if (e.required) { disposition = 'parked'; reason = 'this required box is still empty'; code = 'required_empty'; }
    else { disposition = 'parked'; reason = 'Visaly has no saved answer for it yet'; code = 'no_answer'; }
    counts[disposition] += 1;
    if ((disposition === 'parked' || disposition === 'uninspectable') &&
        !(code === 'no_answer' && !e.required))
      parked.push({label: e.label || 'a field without a name', reason, reason_code: code,
                   required: !!e.required, sources: e.sources, id: e.id,
                   type: e.type, role: e.role, rect: e.rect, kit_hint: e.kit_hint,
                   // guided mode (Bit 13) may walk the candidate to this box:
                   // unreadable remainder only, never signature or sensitive
                   assistable: ['uninspectable', 'unread', 'disagreement'].includes(code) &&
                     !e.sensitive &&
                     !/card number|credit card|cvv|bank|sort code|iban|payment|password|passcode|otp|verification code|security code|captcha|robot|declaration|consent|agree|certify|assessment|\btests?\b|coding|work sample|case study|date of birth|dob|signature/i
                       .test((e.label || '') + ' ' + (e.kit_hint || ''))});
  }
  const requiredUnaccounted = parked.filter(p => p.required).map(p => p.label);
  const summary = {counts, questions: [...merged.values()].filter(e => e.question).length,
    disagreements: parked.filter(p => p.reason_code === 'disagreement').length,
    required_unaccounted: requiredUnaccounted, parked: parked.slice(0, 20),
    complete: true, filled_ok: !requiredUnaccounted.length,
    submit_ok: !requiredUnaccounted.length &&
      !parked.some(p => ['disagreement', 'uninspectable', 'signature', 'unread',
        'declaration', 'consent', 'assessment', 'sensitive', 'never_touch',
        'payment', 'captcha', 'other_person', 'automation',
        'required_empty'].includes(p.reason_code))};
  return {inventories, summary, parked};
}"""


# Identity hints the page itself shows (Bit 13): "signed in as ...", an
# account menu naming an email or name, header/nav account labels. Bounded,
# visible text only; compared locally by guided.assess_account and never
# stored or sent. Form fields are excluded: an email typed in the form is
# the answer, not the account.
ACCOUNT_HINTS_JS = r"""() => {
  const squash = t => String(t || '').replace(/\s+/g, ' ').trim();
  const hints = [];
  const push = text => {
    text = squash(text).slice(0, 160);
    if (text && !hints.includes(text) && hints.length < 20) hints.push(text);
  };
  const head = document.querySelector('header, nav, [role=banner], [role=navigation]');
  const scopes = head ? [head] : [];
  for (const scope of scopes) {
    for (const el of scope.querySelectorAll('a, button, [role=button], [aria-label], img[alt]')) {
      const label = squash(el.getAttribute && (el.getAttribute('aria-label') || el.getAttribute('title') || ''));
      const text = squash(el.innerText || el.alt || '');
      if (/account|profile|signed in|sign out|log ?out/i.test(label + ' ' + text) ||
          /[\w.+-]+@[\w-]+\.[\w.]+/.test(label + ' ' + text))
        push(label || text);
    }
    const words = squash(scope.innerText || '');
    const signed = words.match(/signed in as\s+([^|]{2,80})/i);
    if (signed) push('signed in as ' + signed[1]);
    for (const email of words.match(/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g) || [])
      push(email);
  }
  const body = squash((document.body && document.body.innerText || '').slice(0, 6000));
  const signed = body.match(/signed in as\s+([^|]{2,80})/i);
  if (signed) push('signed in as ' + signed[1]);
  return hints;
}"""


def expected_identity(folder, app_id):
    """The candidate's own name/email from their confirmed profile, for the
    wrong-account comparison. Local only; {} when unavailable."""
    if not folder or not app_id:
        return {}
    try:
        from . import db

        with db.reading(Path(folder)) as connection:
            row = connection.execute(
                "SELECT p.profile_json FROM applications a"
                " JOIN profile_revisions p ON p.digest = a.profile_digest"
                " WHERE a.id = ?", (app_id,)).fetchone()
        profile = json.loads(row["profile_json"]) if row else {}
    except Exception:  # noqa: BLE001 - no identity, no claim
        return {}
    contact = [str(v) for v in profile.get("contact", [])]
    email = next((v for v in contact if "@" in v), "")
    return {"name": str(profile.get("name") or ""), "email": email}


def account_check(page, package):
    """Wrong-account reading for this page (Bit 13): guided.assess_account
    over the hints the page shows. A candidate-confirmed host (shared or
    family account) is remembered as a structure trait and never asked
    again there. Observed identity is compared in memory and dropped."""
    folder = package.get("candidate_folder")
    expected = package.get("identity") or expected_identity(
        folder, package.get("application_id"))
    if not expected or not (expected.get("name") or expected.get("email")):
        return {"state": "unknown", "block": False, "words": ""}
    host = urlsplit(page.url).hostname or ""
    confirmed = ()
    if folder:
        try:
            from . import structure

            if structure.has_trait(Path(folder), host, "account_confirmed"):
                confirmed = (host,)
        except Exception:  # noqa: BLE001
            pass
    try:
        hints = page.evaluate(ACCOUNT_HINTS_JS)
    except Exception:  # noqa: BLE001 - no hints, no claim
        hints = []
    return guided_mode.assess_account(expected, hints, host=host,
                                 confirmed_hosts=confirmed)


# ---------------------------------------------------------------- recipes


def builtin():
    return json.loads((skill_root() / "standards/portals.json").read_text("utf-8"))["portals"]


# Public suffixes and shared-tenant suffixes: one label more is the site.
# Without these, every *.github.io / *.co.uk / ATS tenant looks like one
# employer, and a pending form could be claimed on a stranger's page.
# Mirrored in web/agent.js (site()) and web/fill.js; keep the lists in step.
PUBLIC_SUFFIXES = {
    "co.uk", "org.uk", "ac.uk", "gov.uk", "me.uk", "net.uk", "ltd.uk",
    "plc.uk", "sch.uk", "co.jp", "or.jp", "ne.jp", "ac.jp", "go.jp",
    "com.au", "net.au", "org.au", "edu.au", "gov.au", "co.nz", "org.nz",
    "ac.nz", "com.br", "com.cn", "com.tw", "com.hk", "com.sg", "com.my",
    "co.in", "com.mx", "co.za", "co.kr", "com.ar", "com.co", "com.pe",
    "com.pk", "com.bd", "com.np", "co.id", "com.ph", "com.vn", "com.tr",
    "com.pl", "co.il", "com.eg", "com.ng", "com.ke", "com.gh",
    # shared hosting / tenant suffixes (each tenant is a different site)
    "github.io", "gitlab.io", "herokuapp.com", "netlify.app", "vercel.app",
    "pages.dev", "workers.dev", "s3.amazonaws.com", "azurewebsites.net",
    "cloudfront.net", "firebaseapp.com", "web.app", "appspot.com",
    "blogspot.com", "wordpress.com", "tumblr.com", "sites.google.com",
    "r2.dev", "fly.dev", "railway.app", "render.com", "onrender.com",
    "glitch.me", "replit.app", "repl.co", "streamlit.app", "hf.space",
    # ATS tenant suffixes: each employer's board is a different site
    "greenhouse.io", "lever.co", "ashbyhq.com", "workable.com",
    "smartrecruiters.com", "recruitee.com", "teamtailor.com",
    "bamboohr.com", "jobvite.com", "breezy.hr", "pinpointhq.com",
    "myworkdayjobs.com", "icims.com", "personio.de", "personio.com",
    "successfactors.com", "successfactors.eu", "taleo.net",
    "oraclecloud.com", "join.com", "rippling.com", "gusto.com",
    "factorialhr.com", "softgarden.io", "onlyfy.jobs",
}


def site_of(host):
    """The registrable site of a host, public-suffix aware."""
    host = str(host or "").strip().lower().rstrip(".")
    labels = [part for part in host.split(".") if part]
    if not labels:
        return ""
    if len(labels) == 1 or all(part.isdigit() for part in labels):
        return host  # localhost / an address: itself only
    for width in range(min(len(labels) - 1, 3), 0, -1):
        if ".".join(labels[-width:]) in PUBLIC_SUFFIXES:
            return ".".join(labels[-(width + 1):])
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in TWO_LEVEL:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def portal_for(url):
    # classification only, no fetch: a non-public host (a test server, a
    # local posting) is "generic", never a crash in remember_start
    try:
        host = urlsplit(safe_url(url)).hostname
    except ValueError:
        host = urlsplit(str(url or "")).hostname or ""
    for name, recipe in builtin().items():
        if any(host == s or host.endswith("." + s) for s in recipe["host_suffixes"]):
            return name, host, recipe
    return "generic", host, builtin()["generic"]


def recipe_path(folder, host):
    return Path(folder) / "portal_recipes" / f"{host}.json"


def load_learned(folder, host):
    if not folder:
        return {}
    path = recipe_path(folder, host)
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def shared_path(folder):
    return Path(folder) / "portal_recipes" / "_shared.json"


def load_shared(folder):
    """Button names the model taught on any site: tried on every site after the built-in ones."""
    try:
        return json.loads(shared_path(folder).read_text("utf-8")) if folder else {}
    except (OSError, ValueError):
        return {}


def merged(recipe, learned, shared=None):
    combined = dict(recipe)
    combined["vision_kits"] = {
        kit: record for kit, record in (learned.get("vision_kits") or {}).items()
        if isinstance(record, dict) and not record.get("quarantined")}
    for key in ("start", "next", "submit"):
        seen = learned.get(key, [])
        combined[key] = list(dict.fromkeys(
            [*seen, *recipe[key], *((shared or {}).get(key) or [])]))
    return combined


def recipe_for(folder, url):
    """(portal, host, recipe) with everything learned so far folded in."""
    from . import formtypes  # noqa: PLC0415 - the platform database's buttons, after these

    portal, host, base = portal_for(url)
    recipe = merged(base, load_learned(folder, host), load_shared(folder))
    recipe["start"] = list(dict.fromkeys([*recipe["start"], *formtypes.starts(url)]))
    return portal, host, recipe


def _write_private(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    old = os.umask(0o077)
    try:
        temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", "utf-8")
        desktop.replace(temporary, path)
    finally:
        os.umask(old)


def learn(folder, host, portal, trace, outcome):
    if not folder:
        return
    path = recipe_path(folder, host)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = load_learned(folder, host) or {"host": host, "portal": portal, "runs": 0, "successes": 0}
    data["runs"] += 1
    data["last_outcome"] = outcome
    data["updated"] = datetime.now(UTC).isoformat(timespec="seconds")
    if outcome == "submitted":
        data["successes"] += 1
        for key in ("start", "next", "submit"):
            labels = [label for label in trace.get(key, []) if label]
            data[key] = list(dict.fromkeys([*labels, *data.get(key, [])]))[:6]
        data["steps"] = trace.get("steps", [])
    # a button the model picked and that then did its job: from now on code finds it, here
    # (first in line) and on every other site (after the built-in names)
    shared = None
    for key in trace.get("proved", []):
        label = (trace.get("guided") or {}).get(key)
        if not label:
            continue
        data[key] = list(dict.fromkeys([label, *data.get(key, [])]))[:6]
        data.setdefault("taught", {})[key] = label
        shared = shared if shared is not None else load_shared(folder)
        shared[key] = list(dict.fromkeys([*(shared.get(key) or []), label]))[-40:]
    # verified vision rescues (Bit 8): fingerprint -> how the drawn kit is
    # operated, so next time the worker needs no vision. A learned kit that
    # fails verification twice is quarantined, like operator recipes.
    kits = data.setdefault("vision_kits", {})
    for record in trace.get("vision", []):
        if isinstance(record, dict) and record.get("fingerprint"):
            kits[record["fingerprint"]] = {**record, "ok": kits.get(
                record["fingerprint"], {}).get("ok", 0) + 1, "streak": 0,
                "quarantined": False, "last_verified": data["updated"][:10]}
    for kit in trace.get("vision_failed", []):
        if kit in kits:
            kits[kit]["streak"] = kits[kit].get("streak", 0) + 1
            if kits[kit]["streak"] >= 2:
                kits[kit]["quarantined"] = True
    if len(kits) > 40:
        for kit in list(kits)[:-40]:
            del kits[kit]
    _write_private(path, data)
    if shared is not None:
        _write_private(shared_path(folder), shared)


def remember_start(folder, host, label, taught=False):
    """The button that opened a form in Visaly's browser: tried first on this site from now
    on. One the AI picked (`taught`) is also tried on every other site, after the built-in
    names, as the automatic sender's own picks are (learn)."""
    if not folder or not host or not label:
        return
    data = load_learned(folder, host) or {"host": host, "portal": portal_for(f"https://{host}/")[0],
                                          "runs": 0, "successes": 0}
    data["start"] = list(dict.fromkeys([label, *data.get("start", [])]))[:6]
    data["opened"] = data.get("opened", 0) + 1
    data["updated"] = datetime.now(UTC).isoformat(timespec="seconds")
    if taught:
        data.setdefault("taught", {})["start"] = label
        shared = load_shared(folder)
        shared["start"] = list(dict.fromkeys([*(shared.get("start") or []), label]))[-40:]
        _write_private(shared_path(folder), shared)
    _write_private(recipe_path(folder, host), data)


# ---------------------------------------------------------------- page helpers


def blockers(page, fields=None):
    title = page.title()
    if (
        ANTI_BOT.search(title)
        or page.locator(
            'iframe[title*="challenge" i], iframe[title*="verification" i], '
            'iframe[src*="recaptcha"], iframe[src*="hcaptcha"]'
        ).first.is_visible()
    ):
        raise ValueError("CAPTCHA: the portal asks for human verification.")
    if ACCOUNT_GATE.search(title) or any(f["type"] == "password" for f in fields or []):
        kind = fillsession.classify(title=title, has_password=True) or "signin"
        raise ValueError(
            f"NEEDS_ACCOUNT[{kind}]: {fillsession.REASONS[kind]} "
            "Sign in once with `ja portal login --url <apply url>`; later runs reuse "
            "that browser session and filling resumes by itself."
        )


# Consent handling (Bit 6), the automatic walker's twin of fill.js: decline
# first, Manage layers opened, optional toggles turned off before saving,
# accept only when a banner offers no decline and is actually blocking.
# Detector patterns are Visaly's own (gettoform.CMP_SELECTORS); no
# Consent-O-Matic rules are copied (no verifiable licence).
DECLINE_COOKIES = """(opts) => {
  const accept = !!(opts && opts.accept), managed = !!(opts && opts.managed);
  const sure = /^(decline all|reject all|refuse all|deny all|decline optional cookies|reject optional cookies|only necessary|necessary only|use necessary cookies only|reject non-essential|decline non-essential|reject all cookies|decline all cookies|accept only essential cookies|accept only necessary cookies|accept essential cookies|accept necessary cookies|allow necessary cookies only|allow essential cookies only|only accept necessary cookies|necessary cookies only|essential cookies only|continue without accepting|alle ablehnen|nur notwendige( cookies)?|nur essenzielle cookies|nur erforderliche cookies|tout refuser|refuser tout|continuer sans accepter|alles weigeren|alleen noodzakelijke? cookies|alleen noodzakelijk|rifiuta tutti|rechazar todo|rechazar todas)$/i;
  const maybe = /^(decline|reject|refuse|deny|ablehnen|refuser|weigeren|rifiuta|rechazar|recusar|rejeitar)$/i;
  const yes = /^(accept|accept all|accept all cookies|accept cookies|allow all|allow all cookies|allow cookies|i accept|agree|i agree|agree and close|accept (and|&) close|ok|okay|got it|i understand|understood|alle akzeptieren|akzeptieren|zustimmen|alle zulassen|einverstanden|tout accepter|accepter|j'accepte|accepter et fermer|alles accepteren|accepteren|akkoord|accetta|accetta tutti|accetto|aceptar|aceptar todo|aceptar todas|aceitar|aceitar todos)[.!]?$/i;
  const manage = /^(manage|customi[sz]e|personali[sz]e|adjust|change|more|show|view|set)?\\s*(cookie |my |your )?(settings|preferences|options|choices|purposes|cookies)$|^(cookie )?(settings|preferences)$|^(manage|customi[sz]e)\\b|einstellungen|anpassen|personnaliser|parametres|instellingen|aanpassen|personalizza|preferenze|configurar|personalizar|gestionar|ajustes/i;
  const keep = /^(save|confirm|accept|allow)( my| the)? (choices|selection|settings|preferences|current settings)$|^(save|confirm)( and (close|exit|continue))?$/i;
  const BANNER = %r;
  const shown = (e) => { const r = e.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden'; };
  const about = (e) => { for (let n = e, i = 0; n && i < 7; n = n.parentElement, i++) {
      if (/cookie/i.test((n.innerText || '').slice(0, 1500) + n.id + n.className)) return true;
      if (n.matches && n.matches(BANNER)) return true; } return false; };
  const all = (root, out = []) => { out.push(...root.querySelectorAll('button, [role=button], a'));
    for (const n of root.querySelectorAll('*')) {
      if (n.shadowRoot) all(n.shadowRoot, out);
      else if (n.tagName === 'IFRAME') { try {
        if (n.contentDocument && n.contentDocument.body) all(n.contentDocument, out);
      } catch (err) {} } }
    return out; };
  const text = (e) => (e.getAttribute('aria-label') || e.innerText || '').trim();
  const buttons = all(document).filter((e) => { const t = text(e);
    return t && t.length <= 60 && shown(e) && getComputedStyle(e).pointerEvents !== 'none'; });
  const cmpOf = (e) => { let said = '';
    for (let n = e, i = 0; n && i < 7; n = n.parentElement, i++)
      said += ' ' + (n.id || '') + ' ' + (typeof n.className === 'string' ? n.className : '');
    const marks = [['onetrust',/onetrust|optanon/],['cookiebot',/cookiebot|cybot/],
      ['usercentrics',/usercentrics/],['didomi',/didomi/],['trustarc',/trustarc|truste/],
      ['sourcepoint',/sourcepoint|sp_message/],['quantcast',/quantcast|qc-cmp/],
      ['civic',/ccc-/],['osano',/osano/],['termly',/termly/],['iubenda',/iubenda/],
      ['cookieyes',/cky-/],['complianz',/cmplz/],['borlabs',/borlabs/],
      ['axeptio',/axeptio/],['klaro',/klaro/],['securiti',/securiti/],['ketch',/ketch/]];
    for (const [name, re] of marks) if (re.test(said.toLowerCase())) return name;
    return ''; };
  const blocks = (e) => { let box = e;
    for (let n = e, i = 0; n && i < 7; n = n.parentElement, i++)
      if (n.matches && n.matches(BANNER)) { box = n; break; }
    const r = box.getBoundingClientRect(), st = getComputedStyle(box);
    if (box.getAttribute && (box.getAttribute('aria-modal') === 'true' ||
        box.getAttribute('role') === 'alertdialog')) return true;
    if (document.body && /hidden/.test(getComputedStyle(document.body).overflow) &&
        r.width > innerWidth * 0.5) return true;
    if ((st.position === 'fixed' || st.position === 'sticky') &&
        r.width > innerWidth * 0.6 && r.height > 16) return true;
    return r.width > innerWidth * 0.5 && r.height > innerHeight * 0.4 &&
      r.top < innerHeight / 2 && r.bottom > innerHeight / 2; };
  const turnOffOptional = () => {
    const OPTIONAL = /analytics|marketing|advertis|tracking|performance|functional|personal|social|targeting|statistics|preferences|third.party|partner/i;
    const NECESSARY = /strictly necessary|necessary|essential|required|always active|always on/i;
    const scan = (root) => { for (const el of root.querySelectorAll(
        'input[type=checkbox], [role=switch], [role=checkbox]')) {
        if (!shown(el) || el.disabled || !about(el)) continue;
        if (!(el.checked === true || el.getAttribute('aria-checked') === 'true')) continue;
        const label = (el.getAttribute('aria-label') || '') + ' ' +
          ((el.closest('label, li, div') || el).innerText || '');
        if (NECESSARY.test(label) && !OPTIONAL.test(label)) continue;
        el.click(); }
      for (const n of root.querySelectorAll('*')) if (n.shadowRoot) scan(n.shadowRoot); };
    scan(document); };
  for (const e of buttons) {
    const t = text(e);
    if ((sure.test(t) || maybe.test(t)) && about(e)) {
      if (managed) turnOffOptional();
      e.click(); return {label: t, outcome: 'declined', cmp: cmpOf(e)}; }
  }
  if (managed) for (const e of buttons) {
    if (keep.test(text(e)) && about(e)) { turnOffOptional(); e.click();
      return {label: text(e), outcome: 'declined', cmp: cmpOf(e)}; }
  }
  for (const e of buttons) {
    if (manage.test(text(e)) && about(e) && !e.dataset.visalyManaged) {
      e.dataset.visalyManaged = '1'; e.click();
      return {label: text(e), outcome: 'manage', cmp: cmpOf(e)}; }
  }
  for (const e of buttons) {
    const t = text(e);
    if (yes.test(t) && about(e)) {
      if (!blocks(e)) return {label: t, outcome: 'left-for-candidate', cmp: cmpOf(e)};
      if (!accept) return {label: '', outcome: 'wait', cmp: cmpOf(e)};
      e.click(); return {label: t, outcome: 'accepted-blocking', cmp: cmpOf(e)}; }
  }
  for (const e of document.querySelectorAll('button, [role=button]')) {
    if (sure.test((e.textContent || '').trim()) && !shown(e))
      return {label: '', outcome: 'wait', cmp: ''};
  }
  return null;
}""" % gettoform.CMP_SELECTORS


COOKIE_BANNER = ("[data-ui^='cookie-consent'], #onetrust-banner-sdk, #CybotCookiebotDialog, "
                 "[id*='cookie-banner' i], [class*='cookie-banner' i], [aria-label*='cookie' i], "
                 + gettoform.CMP_SELECTORS)

# The last banner outcome on this page, for the recipe memory.
last_consent = {}


def decline_cookies(page, folder=None):
    """Answer a cookie banner decline-first: reject/necessary-only wherever
    it exists, Manage layers opened (up to three) with optional toggles
    turned off before saving. An accept-only banner is accepted only when
    it is actually blocking the form, after a few seconds in which a
    decline could still appear; a corner notice is left for the candidate.
    Returns the label pressed, or None. Outcome remembered per host."""
    global last_consent
    managed = 0
    try:
        for attempt in range(24):
            got = page.evaluate(
                DECLINE_COOKIES, {"accept": attempt >= 8, "managed": managed > 0})
            if got and got.get("outcome") == "manage" and managed < 3:
                managed += 1
                page.wait_for_timeout(250)
                continue
            if got and got.get("outcome") in (
                    "declined", "accepted-blocking", "left-for-candidate"):
                last_consent = {"outcome": got["outcome"], "cmp": got.get("cmp") or "",
                                "host": urlsplit(page.url).hostname or ""}
                if folder:
                    gettoform.remember_consent(
                        folder, last_consent["host"], got["outcome"], got.get("cmp") or "")
                if got["outcome"] == "left-for-candidate":
                    return None
                try:
                    page.wait_for_function(
                        "() => !document.querySelector(%r)" % COOKIE_BANNER, timeout=500)
                except Exception:  # noqa: BLE001,S110 - still there: the caller copes
                    pass
                return got.get("label") or None
            if got is None and not page.locator(COOKIE_BANNER).count():
                return None
            page.wait_for_timeout(250)  # the banner is there but not ready to be pressed
    except Exception:  # noqa: BLE001, S110 - no banner, or the page is still loading
        pass
    return None


DISMISS_OVERLAYS = """() => {
  const OVERLAY = '[class*=newsletter i], [id*=newsletter i], [class*=popup i], [id*=popup i], ' +
    '[class*=modal i], [id*=modal i], [class*=chat-widget i], [id*=chat-widget i], ' +
    '[class*=intercom i], [id*=intercom i], [class*=drift i], [class*=crisp i], ' +
    '[class*=tawk i], [class*=zendesk i], [class*=hubspot-messages i], ' +
    '[class*=app-banner i], [class*=smartbanner i], [class*=survey i], [id*=survey i], ' +
    '[class*=feedback-widget i], [aria-label*=newsletter i], [aria-label*=chat i]';
  const WORDS = /newsletter|subscribe|sign up for (our|job) alerts|job alerts|get the app|download (our|the) app|chat with us|need help|how can we help|take (our|a) survey|feedback|rate your experience|before you go|special offer/i;
  const CLOSE = /^(close|dismiss|no thanks|no, thanks|not now|maybe later|skip|continue to (site|website)|x|\u00d7|\u2715)$/i;
  const shown = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  let dismissed = 0;
  const all = (root, out = []) => { out.push(...root.querySelectorAll('button, [role=button], a'));
    for (const n of root.querySelectorAll('*')) {
      if (n.shadowRoot) all(n.shadowRoot, out);
      else if (n.tagName === 'IFRAME') { try {
        if (n.contentDocument && n.contentDocument.body) all(n.contentDocument, out);
      } catch (err) {} } }
    return out; };
  for (const el of all(document)) {
    if (dismissed >= 4 || !shown(el)) continue;
    const label = (el.getAttribute('aria-label') || el.innerText || '').trim().toLowerCase();
    if (!CLOSE.test(label) && !/close|dismiss/.test(label)) continue;
    const box = el.closest(OVERLAY);
    if (!box) continue;
    const text = (box.innerText || '').slice(0, 1200);
    if (!WORDS.test(text + ' ' + box.id + ' ' + box.className)) continue;
    if (box.querySelector('input[type=password], input[type=file], textarea, select')) continue;
    if (/sign in|log in|verification code|cookie|consent|required|error/i.test(text)) continue;
    if (box.querySelectorAll('input:not([type=hidden])').length > 1) continue;
    dismissed += 1;
    el.click();
  }
  return dismissed;
}"""


def dismiss_overlays(page):
    """Close non-essential overlays (newsletter/chat/app/survey) standing
    over the form. Never a form, sign-in, consent or validation dialog."""
    try:
        return page.evaluate(DISMISS_OVERLAYS) or 0
    except Exception:  # noqa: BLE001, S110 - page still changing
        return 0


ROUTE_TEXT = """() => {
  const main = document.querySelector('main, article, [role=main]') || document.body;
  return {text: (main.innerText || '').slice(0, 6000),
          hrefs: [...document.querySelectorAll('a[href]')].map(a => a.href).slice(0, 200)};
}"""


def route_stop(page):
    """A posting that announces no form to fill (already applied, closed,
    email-only, age gate, paywall, geo wall): park with the plain reason."""
    try:
        got = page.evaluate(ROUTE_TEXT)
    except Exception:  # noqa: BLE001 - page still changing
        return ""
    kind = gettoform.classify_route(got.get("text") or "", got.get("hrefs") or [])
    if kind:
        reason = gettoform.ROUTE_STOPS[kind]
        if kind == "email_apply":
            email = gettoform.email_of(got.get("hrefs") or [])
            if email:
                reason = reason.replace("the address on the posting", email)
        raise ValueError(f"ROUTE_{kind.upper()}: {reason}")
    return ""


WRITTEN = {"text", "email", "tel", "textarea", "file", "url"}
ROBOT_CHECK = re.compile(r"challenges\.cloudflare\.com|turnstile|hcaptcha|recaptcha|arkoselabs",
                         re.IGNORECASE)


def is_form(fields):
    """An application form has something to type or upload. A lone group of round buttons
    or a tick box (a feedback widget, a cookie choice) on a posting page is not one."""
    return any(field["type"] in WRITTEN for field in fields)


LOADING = ('[data-ui*="loader" i], [class*="loader" i], [class*="spinner" i], '
           '[aria-busy="true"], [role="progressbar"]')


LIGHT_FIELDS = ("() => document.querySelectorAll("
                "'input:not([type=hidden]):not([type=submit]), textarea, select').length")


def await_fields(page, seconds=12, loading=45):
    """After 'Apply now' a form can take a while to draw: wait until it has fields. While
    the page shows a loading sign the wait goes on, up to `loading` seconds in all.
    A light count is polled quickly; the full inspection (which opens lists) runs only
    once boxes exist, instead of every second."""
    waited = 0.0
    while waited < loading:
        try:
            if page.evaluate(LIGHT_FIELDS) and is_form(inspect(page)):
                return True
            busy = page.locator(LOADING).first.is_visible()
        except Exception:  # noqa: BLE001 - the page is still changing
            busy = True
        if waited >= seconds and not busy:
            return False
        page.wait_for_timeout(100)
        waited += 0.1
    return False


def open_form(page, labels):
    """On a posting page whose form only appears after 'Apply now': press that button (it
    opens the form; nothing is sent). True when fillable fields are on the page."""
    for _ in range(2):
        try:
            if is_form(inspect(page)):
                return True
            decline_cookies(page)
            dismiss_overlays(page)
            route_stop(page)
            _label, control = button(page, labels, roles=("button", "link"), same_ok=True)
            if not control:
                return False
            try:
                interact.natural_click(control, timeout=10_000)
            except Exception:  # noqa: BLE001 - the form is already opening over the button
                pass
            settle(page)
            if await_fields(page):
                return True
        except Exception as error:  # noqa: BLE001 - leave the page as it is for the candidate
            open_form.why = f"{type(error).__name__}: {str(error)[:200]}"
            return False
    return is_form(inspect(page))


open_form.why = ""


QUIET_JS = """(opts) => new Promise((resolve) => {
  const cap = (opts && opts.cap) || 1500, calm = (opts && opts.calm) || 120;
  const from = Date.now(); let last = from;
  const watcher = new MutationObserver(() => { last = Date.now(); });
  try {
    watcher.observe(document.documentElement,
                    {childList: true, subtree: true, attributes: true});
  } catch (error) { resolve(true); return; }
  const tick = () => {
    if (Date.now() - last >= calm || Date.now() - from >= cap) {
      watcher.disconnect(); resolve(true); return; }
    setTimeout(tick, 25);
  };
  setTimeout(tick, 25);
})"""


def settle(page):
    """Wait for the page to draw, not for its network to fall silent: a portal
    with analytics beacons never reaches networkidle, and the old fixed wait
    taxed every step up to five seconds. DOM quiet (120ms without a change,
    capped) is the signal the walker actually needs; inspect() right after
    is the proof, and await_fields keeps waiting where fields are due."""
    try:
        page.wait_for_load_state("domcontentloaded", timeout=15_000)
    except Exception:  # noqa: BLE001, S110 - a busy page is still usable
        pass
    try:
        page.evaluate(QUIET_JS)
    except Exception:  # noqa: BLE001, S110 - mid-navigation: inspect will see
        pass
    decline_cookies(page)
    dismiss_overlays(page)


def button(page, labels, roles=("button",), same_ok=False):
    """Return (label, locator) for the first label with a visible control. Pages often show
    the same button twice (in the page and in a sticky bar): of several with one label, the
    only one inside a form or dialog is taken; `same_ok` (buttons that only open the form)
    takes the first. Otherwise several identical controls stop the run."""
    for label in labels:
        pattern = re.compile(rf"^\s*{re.escape(label)}\s*$", re.IGNORECASE)
        found = []
        for role in roles:
            found += [
                item for item in page.get_by_role(role, name=pattern).all() if item.is_visible()
            ]
        if len(found) == 1:
            return label, found[0]
        if len(found) > 1:
            for scope in ("form", "[role=dialog], dialog"):  # the form's own button first
                inside = [item for item in found
                          if item.evaluate(f"e => !!e.closest('{scope}')")]
                if len(inside) == 1:
                    return label, inside[0]
            if same_ok:
                return label, found[0]
            raise ValueError(f"FORM_AMBIGUOUS: several '{label}' controls are visible.")
    return None, None


def inspect(page):
    fields = page.evaluate(INSPECT)
    for field in fields:
        if field["type"] == "listbox":
            control = page.locator(f'[data-rc="{field["id"]}"]')
            interact.natural_click(control, timeout=5000)
            options = page.get_by_role("option")
            try:
                options.first.wait_for(state="visible", timeout=3000)
            except Exception:  # noqa: BLE001, S110 - an empty list stays empty
                pass
            field["options"] = [
                " ".join(item.inner_text().split()) for item in options.all() if item.is_visible()
            ]
            field["options"] = [
                o for o in field["options"] if o and not o.lower().startswith("select")
            ]
            page.keyboard.press("Escape")
        elif field["type"] == "file" and not re.search(
                r"resume|\bcv\b|cover|lebenslauf|curriculum|letter", field["label"], re.I):
            # the visible text is only the button ("Choose file"): the form names the upload
            # in an attribute or a separate heading (Workable)
            try:
                hints = page.locator(f'[data-rc="{field["id"]}"]').first.evaluate(
                    """el => [el.getAttribute('data-ui'),
                        ...(el.getAttribute('aria-labelledby') || '').split(/\\s+/)
                            .map(id => (document.getElementById(id) || {}).textContent),
                        el.getAttribute('aria-label'), el.name].filter(Boolean)""")
            except Exception:  # noqa: BLE001 - the label stays as it is
                hints = []
            for hint in hints:
                if re.search(r"resume|\bcv\b|cover|lebenslauf|curriculum", hint, re.I):
                    field["label"] = " ".join(hint.replace("_", " ").split())[:80]
                    break
    return fields


def upload_kind(field, fields, page_text):
    key = input_key(field["label"])
    if "cover" in key:
        return "letter"
    if re.search(r"\b(?:resume|cv|lebenslauf|curriculum)\b", key):
        return "cv"
    files = [f for f in fields if f["type"] == "file"]
    if len(files) == 1 and re.search(r"resume|\bcv\b|lebenslauf", page_text, re.IGNORECASE):
        return "cv"
    return None


def pick_document(field, kind, documents):
    accepted = field["accepts"].casefold()
    permits_pdf = not accepted or "pdf" in accepted or "*" in accepted
    permits_docx = "docx" in accepted or "word" in accepted
    if permits_pdf and f"{kind}.pdf" in documents:
        return documents[f"{kind}.pdf"]
    if permits_docx and f"{kind}.docx" in documents:
        return documents[f"{kind}.docx"]
    return None


def inner(field):
    """An optional input with no label of its own, only a name: the inside of a widget (an
    address box keeps 'city' and 'country' this way). The widget fills it; writing to it
    garbles what the widget shows, so it is left alone."""
    return bool(field.get("named")) and not field.get("required") and field["type"] != "file"


# Choices that say the same as an answer written another way. fill.js keeps the same lists
# (bestOption): change both together.
SAME = (
    ("yes", "y", "yes i do", "yes i am", "yes i will", "yes i have", "yes i can", "i do", "i am",
     "true"),
    ("no", "n", "no i do not", "no i don t", "no i am not", "no i will not", "no i won t",
     "no i have not", "no i cannot", "i do not", "i don t", "i am not", "false"),
    ("uk", "u k", "united kingdom", "great britain", "gb"),
    ("us", "u s", "usa", "u s a", "united states", "united states of america"),
    ("uae", "u a e", "united arab emirates"),
    ("prefer not to say", "prefer not to answer", "i prefer not to say", "i prefer not to answer",
     "decline to self identify", "i decline to self identify", "i don t wish to answer",
     "i do not wish to answer", "rather not say", "i d rather not say", "i would rather not say",
     "prefer not to disclose", "decline to answer", "i choose not to disclose"),
)
PLACEHOLDER = re.compile(
    r"^(please )?(select|choose|pick)\b|^no answer$|^none selected$|^bitte (wahlen|auswahlen)$"
    r"|^selectionnez|^choisissez|^selecciona|^seleziona|^kies\b"
)
NEGATION = {"not", "no", "never", "don", "doesn", "didn", "won", "wont", "cannot", "isn", "aren",
            "haven", "without", "nicht", "kein", "keine", "pas"}
LITTLE = {"the", "a", "an", "of", "and", "or", "to", "in", "i", "my", "for", "with", "is", "am",
          "are", "be", "s"}


def _placeholder(option):
    raw = str(option or "").strip()
    folded = input_key(raw)
    return not folded or raw[:2] in ("--", "—") or bool(PLACEHOLDER.search(folded))


def _same_group(text):
    return next((group for group in SAME if text in group), None)


def _polarity(text):
    group = _same_group(text)
    if group in (SAME[0], SAME[1]):
        return group[0]
    first = text.split(" ")[0] if text else ""
    return "yes" if first in ("yes", "y") else "no" if first in ("no", "n") else ""


def _negated(text):
    return bool(NEGATION & set(text.split())) or " can t" in f" {text}"


def _agree(answer, option):
    """Neither choice says the opposite of the answer: a "No" never picks "Yes, ...", and
    "I am authorised" never picks "I am not authorised"."""
    a, o = _polarity(answer), _polarity(option)
    return (not a or not o or a == o) and _negated(answer) == _negated(option)


def option_match(options, answer, label=""):
    """The choice that answers `answer`, as the form writes it, or None. In order: the same
    words; a synonym (Yes/"Yes, I do", UK/United Kingdom, the ways of preferring not to
    say); a choice that begins with the answer (never a bare Yes/No into a
    long consent/sponsorship sentence) or that the answer begins with;
    most words in common. Exact duplicates park. A one-word answer other than yes or
    no is never found inside a longer choice ("Male" never becomes "Female"), and a choice that
    says the opposite is never taken. Ties are left to the AI (None)."""
    want = input_key(str(answer or ""))
    if not want:
        return None
    choices = [(o, input_key(str(o))) for o in options or [] if not _placeholder(o)]
    exact = [option for option, k in choices if k == want]
    if len(exact) > 1:
        return None  # H10: exact duplicates are two controls; park
    if exact:
        return exact[0]
    group = _same_group(want)
    if group:
        hits = [option for option, k in choices if k in group]
        if len(hits) > 1:
            return None
        if hits:
            return hits[0]
    variants = [want] + [v for v in (group or ()) if group not in (SAME[0], SAME[1]) and v != want]

    def unique(hits):
        hits = list(dict.fromkeys(hits))
        return hits[0] if len(hits) == 1 else None

    # H10: a bare Yes/No never picks a long consent sentence that merely
    # starts with it. A factual sentence about the very topic the question
    # asks ("Do you require visa sponsorship?" -> "Yes, I will require
    # sponsorship") is that question's own yes, not a bundled consent:
    # consent verbs always block, a topic word blocks only when the
    # question itself does not name that topic.
    consenting = re.compile(
        r"\b(agree|consent|confirm|declare|certify|acknowledge|accept|terms)\b")
    topics = re.compile(
        r"\b(sponsor\w*|visa|authori\w*|eligible|right to work|"
        r"convict\w*|criminal)\b")
    asked = input_key(str(label or ""))

    def blocked(k):
        if want not in ("yes", "no", "y", "n") or len(k.split()) <= 3:
            return False
        if consenting.search(k):
            return True
        found = topics.findall(k)
        return bool(found) and not any(
            topic[:6] in asked for topic in found)

    starts = [option for option, k in choices for v in variants
              if k.startswith(v + " ") and _agree(want, k) and not blocked(k)]
    if starts:
        return unique(starts)
    within = [option for option, k in choices
              if len(k.split()) <= 3 and want.startswith(k + " ") and _agree(want, k)]
    if within:
        return unique(within)
    if len(want.split()) < 2:
        return None
    mine = set(want.split()) - LITTLE
    if not mine:
        return None
    scored = []
    for option, k in choices:
        theirs = set(k.split()) - LITTLE
        common = len(mine & theirs)
        if not common or not _agree(want, k):
            continue
        score = common / len(mine | theirs)
        if mine <= theirs or score >= 0.6:
            scored.append((score, option))
    if not scored:
        return None
    scored.sort(key=lambda pair: -pair[0])
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        return None
    return scored[0][1]


def plan_step(fields, answers, documents, page_text, encountered=None):
    """Decide what to do with each control. Returns (items, missing_required_labels).

    ``encountered`` is the caller's set of (label, type, occurrence) marks
    Visaly has already planned in earlier rounds/steps. A differing value
    present at first encounter is the page's own pre-fill (stale portal
    data) and the planned answer corrects it; a differing value that
    appears only in a later round (candidate/autofill/CV-parse after
    Visaly started) is kept and flagged, never overwritten (Bit 24).
    Written answers keep the protection always: a saved draft is the
    candidate's own words.
    """
    if callable(answers):
        from . import adjacent as _adjacent, screening as _screening  # noqa: PLC0415
        visible = [
            {**f, "type": "select" if f["type"] in ("radio", "listbox") else f["type"]}
            for f in fields
            if f["type"] in FILLABLE - {"file"} and not inner(f)
            # C1/H2: never-touch and assessment fields are not even
            # shown to the resolver/AI
            and not _screening.never_touch(f.get("label"), f)
            and not _adjacent.park_reason(
                f, _adjacent.classify(f.get("section") or "",
                                      [f.get("label") or ""]))
        ]
        answers = answers(visible) if visible else {}
    indexed = {input_key(label): str(value).strip() for label, value in (answers or {}).items()}
    items, missing = [], []
    seen_count = {}
    for field in fields:
        kind, key = field["type"], input_key(field["label"])
        base = (field.get("label"), kind)
        seen_count[base] = seen_count.get(base, 0) + 1
        mark = (*base, seen_count[base])
        first_encounter = encountered is None or mark not in encountered
        if encountered is not None:
            encountered.add(mark)
        item = {**field, "status": "unanswered"}
        from . import adjacent as _adjacent, screening as _screening  # noqa: PLC0415

        if _screening.never_touch(field.get("label"), field) or \
                _adjacent.park_reason(
                    field, _adjacent.classify(field.get("section") or "",
                                               [field.get("label") or ""])):
            pass  # C1/H2: parked, never filled from any answer source
        elif kind == "file":
            wanted = upload_kind(field, fields, page_text)
            record = pick_document(field, wanted, documents) if wanted else None
            if record:
                item.update(status="upload", document=record)
        elif kind in FILLABLE and key in indexed and indexed[key] and not inner(field):
            value = indexed[key]
            # Source and timing decide (see docstring): page pre-fill at
            # first encounter is corrected; a later-appearing differing
            # value, and any written draft, stays with unknown provenance,
            # flagged for the trust check.
            existing = str(field.get("value") or "").strip()
            if existing and (kind == "textarea" or not first_encounter) and \
                    kind in ("text", "email", "tel", "url",
                             "number", "textarea", "date") and \
                    " ".join(existing.split()).casefold() != \
                    " ".join(value.split()).casefold():
                item.update(status="prefilled", value=existing,
                            provenance="browser-autofill",
                            autofill_conflict=True)
                items.append(item)
                continue
            if kind in ("radio", "listbox", "select") and field["options"]:
                value = option_match(field["options"], value, field.get("label") or "")  # the form's own words
            if not value or kind == "checkbox" and value.casefold() not in CHECKED:
                pass
            else:
                item.update(status="answer", value=value)
        elif field.get("value"):
            item["status"] = "prefilled"
        if field.get("required") and item["status"] == "unanswered":
            missing.append(field["label"] or kind)
        items.append(item)
    return items, missing


def verify_file(document):
    path = Path(document["file"])
    if (
        not path.is_file()
        or path.is_symlink()
        or hashlib.sha256(path.read_bytes()).hexdigest() != document["sha256"]
    ):
        raise ValueError("APP_DOCS_MATCH: a generated document changed.")
    return path


def _holds(page, item):
    """Read a filled control back: does the page still hold the intended answer?
    Formatting-only differences (phone spacing, case) count as holding."""
    try:
        got = page.locator(f'[data-rc="{item["id"]}"]').evaluate(
            """el => el.type === 'checkbox' || el.type === 'radio' ? String(el.checked)
                     : el.tagName === 'SELECT'
                       ? (el.selectedOptions[0] ? el.selectedOptions[0].text : '')
                       : String(el.value ?? el.innerText ?? '')""")
    except Exception:  # noqa: BLE001 - a redrawn control is judged by the next inspection
        return True
    want = str(item.get("value") or "")
    if item["type"] in ("checkbox", "radio"):
        return got == "true"
    digits = lambda t: re.sub(r"\D", "", t)  # noqa: E731
    return (input_key(got) == input_key(want)
            or (len(digits(want)) >= 4 and digits(got) == digits(want))
            or (len(input_key(got)) >= 8 and input_key(want) in input_key(got)))


def fill(page, items):
    """Fill each control on its own: one control refusing (or gone after a redraw) never
    stops the rest of the form. Returns the labels that would not fill or would not hold
    their answer after one retry, so the walk can park instead of submitting blind."""
    failed = []
    # quick controls first, uploads and lists that open last: a slow list never blocks
    # the plain boxes, and conditional questions appear before the step is judged
    order = {"text": 0, "email": 0, "tel": 0, "url": 0, "number": 0, "date": 0,
             "textarea": 1, "select": 2, "radio": 2, "checkbox": 2, "listbox": 3, "file": 4}
    for item in sorted(items, key=lambda i: order.get(i["type"], 2)):
        status, kind = item["status"], item["type"]
        if status not in ("answer", "upload"):
            continue
        for attempt in (1, 2):
            try:
                if kind == "radio":
                    index = next(
                        i for i, option in enumerate(item["options"])
                        if input_key(option) == input_key(item["value"]))
                    target = page.locator(f'[data-rc="{item["id"]}:{index}"]')
                    interact.approach(target)
                    try:
                        target.check(timeout=5000)
                    except Exception:  # noqa: BLE001 - styled radios: click its label
                        target.check(timeout=5000, force=True)
                else:
                    control = page.locator(f'[data-rc="{item["id"]}"]')
                    interact.approach(control, focus=kind not in ("file", "select", "checkbox", "listbox"))
                    if status == "upload":
                        control.set_input_files(naming.upload(verify_file(item["document"])),
                                                timeout=10_000)
                    elif kind == "select":
                        option = next(o for o in item["options"]
                                      if input_key(o) == input_key(item["value"]))
                        control.select_option(label=option, timeout=5000)
                    elif kind == "checkbox":
                        control.check(timeout=5000)
                    elif kind == "listbox":
                        interact.natural_click(control, timeout=5000)
                        option = next(o for o in item["options"]
                                      if input_key(o) == input_key(item["value"]))
                        interact.natural_click(
                            page.get_by_role("option", name=option, exact=True).first,
                            timeout=5000)
                    else:
                        interact.type_value(control, item["value"], timeout=5000)
            except Exception:  # noqa: BLE001 - this control only; the rest still fill
                if attempt == 2:
                    failed.append(item.get("label") or kind)
                continue
            if status == "upload" or _holds(page, item):
                break
            if attempt == 2:  # written twice and still not held: park, never submit blind
                failed.append(item.get("label") or kind)
    return failed


def fingerprint(page, fields):
    return (page.url, tuple(sorted((f["type"], f.get("label", "")) for f in fields)))


def receipt(page):
    for pattern in (RECEIPT, MORE_RECEIPTS):
        found = page.get_by_text(pattern).first
        if found.is_visible():
            return " ".join(found.inner_text().split())[:500]
    return None


def validation_message(page):
    texts = []
    for node in page.locator(VALIDATION).all()[:6]:
        try:
            if node.is_visible():
                value = " ".join(node.inner_text().split())
                if value:
                    texts.append(value)
        except Exception:  # noqa: BLE001, S112
            continue
    return "; ".join(dict.fromkeys(texts))[:200]

VALIDATION_ERRORS = r"""() => {
  const squash = s => (s || '').replace(/\s+/g, ' ').trim();
  const shown = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const labelOf = el => squash([...(el.labels || [])].map(l => l.textContent).join(' ')
    || el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.name || '');
  const out = [], seen = new Set();
  const add = (label, message) => { message = squash(message).slice(0, 300);
    const mark = label + '|' + message;
    if (message && !seen.has(mark) && out.length < 12) { seen.add(mark);
      out.push({label: squash(label).slice(0, 200), message}); } };
  // a box the page itself marks wrong, with the message it ties to it
  for (const el of document.querySelectorAll('[aria-invalid="true"]')) {
    if (!shown(el)) continue;
    const ids = (el.getAttribute('aria-errormessage') || el.getAttribute('aria-describedby') || '')
      .split(/\s+/).filter(Boolean);
    const said = ids.map(id => { const n = document.getElementById(id);
      return n ? n.innerText || n.textContent : ''; }).join(' ');
    add(labelOf(el), said || 'the form says this answer is not right');
  }
  // error words beside a box, and a summary that links to its fields
  for (const node of document.querySelectorAll(
      '[role="alert"], .error, .errors, .field-error, [data-automation-id="errorMessage"]')) {
    if (!shown(node) || node.querySelector('input, textarea, select')) continue;
    const link = node.querySelector('a[href^="#"]');
    const target = link && document.getElementById(link.getAttribute('href').slice(1));
    add(target ? labelOf(target) : '', node.innerText || node.textContent);
  }
  return out;
}"""

SUMMARY_PAIRS = r"""() => {
  const squash = s => (s || '').replace(/\s+/g, ' ').trim();
  const out = {};
  for (const dt of document.querySelectorAll('dt')) {
    const dd = dt.nextElementSibling;
    if (dd && dd.tagName === 'DD') out[squash(dt.innerText).slice(0, 200)] =
      squash(dd.innerText).slice(0, 500);
  }
  for (const row of document.querySelectorAll('tr')) {
    const cells = [...row.querySelectorAll('th, td')];
    if (cells.length >= 2 && squash(cells[0].innerText))
      out[squash(cells[0].innerText).slice(0, 200)] = squash(cells[1].innerText).slice(0, 500);
  }
  return out;
}"""


def validation_errors(page):
    """The page's errors tied to their fields (Bit 7): [{label, message}]."""
    try:
        return page.evaluate(VALIDATION_ERRORS) or []
    except Exception:  # noqa: BLE001 - mid-navigation: no reading is honest
        return []


def summary_pairs(page):
    """A review step's shown answers, {label: shown}, for the sweep."""
    try:
        return page.evaluate(SUMMARY_PAIRS) or {}
    except Exception:  # noqa: BLE001
        return {}


BACK_LABELS = ["Back", "Previous", "Previous step", "Go back", "Zurück", "Terug",
               "Retour", "Volver", "Indietro"]
ADD_LABELS = ["Add another", "Add another employer", "Add another job",
              "Add employment", "Add experience", "Add another education",
              "Add education", "Add another school", "Add school"]
ENTRY_LABELS = (  # repeat-block fields, by the entry value they take
    (re.compile(r"^(job )?title$|^position( title)?$", re.I), "history", "title"),
    (re.compile(r"^company( name)?$|^employer( name)?$|^organi[sz]ation$", re.I),
     "history", "company"),
    (re.compile(r"^school( or university)?$|^university$|^institution$|^school name$", re.I),
     "education", "school"),
    (re.compile(r"^degree$", re.I), "education", "degree"),
)


def add_repeat_blocks(page, fields, package):
    """Add-another (Bit 7): open one block per profile entry the page has not
    room for yet. Never removes a block, never adds beyond the entries, and
    duplicate entries are refused by steps.repeat_plan. Returns how many
    blocks were added (the caller re-inspects)."""
    added = 0
    for kind in ("history", "education"):
        entries = package.get(kind) or []
        if not entries:
            continue
        anchor = "title" if kind == "history" else "school"
        blocks = sum(1 for f in fields
                     if any(rx.search(f.get("label") or "") and k == kind and a == anchor
                            for rx, k, a in ENTRY_LABELS))
        plan = steps.repeat_plan(blocks, entries)
        for _ in range(min(plan["add"], 8)):
            _label, control = button(page, ADD_LABELS, same_ok=True)
            if not control:
                return added
            try:
                interact.natural_click(control, timeout=5000)
            except Exception:  # noqa: BLE001 - the blocks already there still fill
                return added
            added += 1
            settle(page)
    return added


def entry_overrides(items, package):
    """Duplicate repeat-block labels take each entry's own value, in order:
    the second Employer box is the second job, not the first again."""
    from . import adjacent as _adjacent, screening as _screening  # noqa: PLC0415
    counts = {}
    for item in items:
        if _screening.never_touch(item.get("label"), item) or \
                _adjacent.park_reason(item, _adjacent.classify(
                    item.get("section") or "", [item.get("label") or ""])):
            continue  # C1/H2: a repeat override never un-parks these
        for pattern, kind, attr in ENTRY_LABELS:
            if not pattern.search(item.get("label") or ""):
                continue
            entries = steps.repeat_plan(0, package.get(kind) or [])["entries"]
            at = counts.get((kind, attr), 0)
            counts[(kind, attr)] = at + 1
            if at < len(entries) and entries[at].get(attr):
                item.update(status="answer", value=str(entries[at][attr]))
            break
    return items


# ---------------------------------------------------------------- the walk


found = {"form_url": None}  # set by a walk: the address at which the form itself was found


advisor = None  # set by the caller: (looking_for, controls, context) -> {"label", "kind"} or None
AVOID = re.compile(  # never offered to the model, so never pressed on its word
    r"sign.?in|log.?in|sign.?up|register|account|linkedin|indeed|google|facebook|apple|seek|"
    r"xing|draft|save for|share|refer|back|previous|cancel|close|delete|remove|withdraw|"
    r"cookie|accept|decline|reject|privacy|terms|upload|attach|browse|choose|add another|"
    r"agree|consent|declare|certify|payment|bank|password|"
    r"search|menu|language|"
    r"inlog|anmeld|einlog|registrier|connexion|connecter|inscri|iniciar ses|acceder|accedi|"
    r"zur.ck|terug|retour|volver|indietro|abbrechen|annuler|annuleren|cancelar", re.IGNORECASE)
CONTROLS = r"""(links) => {
  const squash = s => (s || '').replace(/\s+/g, ' ').trim();
  const seen = new Set(); const out = [];
  const selector = 'button, [role=button], input[type=submit], input[type=button]' +
    (links ? ', a[href], [role=link]' : '');
  for (const el of document.querySelectorAll(selector)) {
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    if (!(r.width > 0 && r.height > 0) || s.visibility === 'hidden' || s.display === 'none') continue;
    const t = squash(el.getAttribute('aria-label') || el.innerText || el.value);
    if (!t || t.length > 60 || seen.has(t.toLowerCase())) continue;
    seen.add(t.toLowerCase()); out.push(t);
    if (out.length >= 120) break;
  }
  return out;
}"""


def guided(page, looking_for, trace, progress=None, review=False):
    """No known button name matched: ask the model, once, which visible control it is.

    `looking_for` is "start" (opens the form) or "advance" (next step or the final send).
    Returns (label, control, kind) or None. The choice is kept in trace["guided"]; once the
    click has proved right it is saved by learn(), so the next run needs no model at all."""
    limit = 1 if looking_for == "start" else 2
    if not advisor or trace["asked"].count(looking_for) >= limit:
        return None
    trace["asked"].append(looking_for)
    try:
        controls = [text for text in page.evaluate(CONTROLS, looking_for == "start")
                    if not AVOID.search(text)][:50]
    except Exception:  # noqa: BLE001 - the page is mid-navigation
        return None
    if not controls:
        return None
    stage.say("Asking the AI which button to press")
    pick = advisor(looking_for, controls,
                   {"title": page.title()[:120], "site": urlsplit(page.url).hostname}) or {}
    label = pick.get("label")
    if label not in controls:
        return None
    kind = "start" if looking_for == "start" else "next" if pick.get("kind") == "next" else "submit"
    if looking_for == "advance":
        # C2: the model's word never reclassifies a submit-like button
        # as a harmless Next (Continue/Proceed/Apply/Send/Confirm, or a
        # Next on a final/review step, go through submit safeguards)
        read = steps.nav_kind(label, progress, review)
        if read in ("next", "submit"):
            kind = read
    _, control = button(page, [label], roles=("button", "link") if kind == "start" else ("button",),
                        same_ok=kind == "start")
    if not control:
        return None
    trace["guided"][kind] = label
    return label, control, kind


def _filled_labels(items, unfilled):
    """Filled labels with duplicates preserved, so the JS ledger can
    require a count match before accounting duplicate labels (H4)."""
    return [item["label"] for item in items
            if item.get("status") in ("answer", "upload", "prefilled")
            and item["label"] not in unfilled]


def step_ledger(page, items, unfilled):
    """Completeness accounting for one walker step (Bit 2): three inventories
    of the page as it now stands, reconciled. Returns the ledger; a step with
    a required question unaccounted for, or a control Visaly could not read,
    must not advance or submit. Accounting failure raises (C3)."""
    grouped = {}
    for item in items:
        if item.get("type") == "vision" and item.get("status") == "answer":
            value = "verified"
        elif item.get("status") in ("answer", "upload", "prefilled") \
                and item["label"] not in unfilled:
            value = "filled"
        elif item["label"] in unfilled:
            value = "the page would not take Visaly's answer"
        else:
            continue
        grouped.setdefault(item["label"], []).append(value)
    # H4: duplicate labels travel as a list; the ledger applies it only
    # when its duplicate count matches exactly
    outcomes = {label: values[0] if len(values) == 1 else values
                for label, values in grouped.items()}
    try:
        got = page.evaluate(LEDGER_JS, {"filled": _filled_labels(items, unfilled),
                                        "reasons": {k: v for k, v in outcomes.items()
                                                    if isinstance(v, str)
                                                    and v not in ("filled", "verified")}})
    except Exception as error:  # noqa: BLE001
        # C3: accounting that fails blocks advance/submit. A fill that
        # cannot be accounted for is not a fill that worked.
        raise ValueError(
            "FORM_INCOMPLETE: Visaly could not check every box on this "
            "step, so nothing was sent. Check the form yourself.") from error
    inventories = got.get("inventories") or {}
    # Bit 25: Chromium's real accessibility tree as a fourth witness, where
    # the walker has CDP. Absence is graceful — three witnesses judge.
    cdp = cdp_a11y.collect(page, inventories)
    if cdp is not None:
        inventories["cdp"] = cdp
    return ledger.reconcile(inventories, outcomes)



vision_proposer = None  # set by the caller: (image_png, context) -> proposal dict or None

VISION_STATE = r"""(id) => {
  const el = document.querySelector('[data-visaly-ledger="' + CSS.escape(id) + '"]');
  if (!el) return '';
  const parts = [el.tagName, el.className && el.className.baseVal !== undefined
    ? el.className.baseVal : el.className || '',
    el.getAttribute('aria-checked') || '', el.getAttribute('aria-pressed') || '',
    el.getAttribute('aria-selected') || '', el.getAttribute('aria-valuenow') || '',
    el.getAttribute('data-value') || '', el.getAttribute('data-selected') || '',
    (el.innerText || el.textContent || '').slice(0, 200)];
  for (const node of el.querySelectorAll('input, select, textarea')) {
    parts.push(node.type, String(node.value || ''), String(!!node.checked));
  }
  const form = el.closest('form') || document;
  for (const node of form.querySelectorAll('input[type=hidden]')) {
    parts.push(node.name || '', String(node.value || ''));
  }
  for (const canvas of [el, ...el.querySelectorAll('canvas')]) {
    if (canvas.tagName === 'CANVAS') {
      try { const url = canvas.toDataURL(); parts.push(String(url.length), url.slice(-64)); }
      catch (e) { parts.push('canvas-tainted'); }
    }
  }
  return parts.join('|').slice(0, 2000);
}"""


def _vision_answer(answers, proposal):
    """The worker's own answer for the question vision read, through the same
    resolver as every other field (bank/rules/AI backup, sensitive parked).
    Vision itself never sees or supplies the answer."""
    kind = proposal["kind"]
    field = {"label": proposal["label"], "required": True,
             "type": {"choice": "select", "dropdown": "select", "rating": "select",
                      "slider": "select", "toggle": "checkbox"}.get(kind, "text"),
             "options": [o["text"] for o in proposal["options"]]}
    try:
        if callable(answers):
            got = answers([field]) or {}
            return got.get(proposal["label"])
        indexed = {input_key(k): v for k, v in (answers or {}).items()}
        return indexed.get(input_key(proposal["label"]))
    except Exception:  # noqa: BLE001 - no answer is a park, not a crash
        return None


def _vision_state(page, entry):
    identity = str(entry.get("identity") or "")
    element_id = identity[3:] if identity.startswith("id:") else ""
    if not element_id:
        return ""
    try:
        return page.evaluate(VISION_STATE, element_id)
    except Exception:  # noqa: BLE001
        return ""


def _vision_execute(page, execution, crop=None):
    point = execution.get("page_point")
    if point is None:
        point = {"x": crop["x"] + execution["point"]["x"] * crop["width"],
                 "y": crop["y"] + execution["point"]["y"] * crop["height"]}
    page.mouse.click(point["x"], point["y"])
    if execution["action"] == "type":
        page.keyboard.type(execution["text"], delay=10)
    settle(page)


def vision_rescue(page, accounted, answers, recipe, trace):
    """Bit 8: try the ledger leftovers the worker could not read, bounded.

    For each: scroll it into view, re-read geometry (never stale after a
    scroll/resize), crop-screenshot just that control, ask the candidate's
    writer what it is, match the worker's own answer, click/type, and
    verify the page state actually changed. A known kit fingerprint is
    operated without vision. Anything unverified parks — no second blind
    click. Returns [{label, value}] rescued, for the ledger re-check."""
    leftovers = vision.leftovers(accounted)
    if not leftovers:
        return []
    kits = (recipe or {}).get("vision_kits") or {}
    if not vision_proposer and not kits:
        return []  # no vision available: park honestly, needs your eyes
    rescued, calls = [], 0
    deadline = time.monotonic() + 180
    for entry in leftovers:
        if time.monotonic() > deadline:
            break
        # scroll into view, then re-inventory for fresh geometry
        identity = str(entry.get("identity") or "")
        element_id = identity[3:] if identity.startswith("id:") else ""
        try:
            if element_id:
                page.evaluate(
                    """id => { const el = document.querySelector(
                      '[data-visaly-ledger="' + CSS.escape(id) + '"]');
                      if (el) el.scrollIntoView({block: 'center'}); }""", element_id)
            settle(page)
            fresh = step_ledger(page, [], [])
            if fresh:
                again = next((e for e in fresh["entries"]
                              if e["identity"] == identity), None)
                if again and again.get("rect"):
                    entry = again
        except Exception:  # noqa: BLE001 - geometry is best-effort; crop checks bounds
            pass
        before = _vision_state(page, entry)
        record = kits.get(vision.fingerprint(entry))
        execution = proposal = crop = None
        if record:
            # known kit: the label is known, so the answer lookup needs no vision
            proposal = {"kind": record.get("kind"), "label": record.get("label") or "",
                        "options": [{"text": record.get("option") or "",
                                     "point": {"x": 0.5, "y": 0.5}}]
                        if record.get("option") else []}
            answer = _vision_answer(answers, proposal)
            execution = vision.learned_execution(record, entry, answer)
        if execution is None and vision_proposer and calls < 6:
            viewport = page.viewport_size or {"width": 1280, "height": 800}
            crop = vision.crop_for(entry.get("rect"), viewport)
            if crop is None:
                continue
            for _look in range(2):  # a dropdown may need a second look once open
                if calls >= 6 or time.monotonic() > deadline:
                    break
                try:
                    image = page.screenshot(clip=crop)
                except Exception:  # noqa: BLE001
                    image = None
                if not image:
                    break
                calls += 1
                stage.say("Asking the AI to look at a box Visaly cannot read")
                raw = vision_proposer(image, {"label": entry.get("label") or ""})
                image = None  # the crop lives only for the call
                proposal = vision.validate_proposal(raw, entry.get("label"))
                if proposal is None:
                    break
                answer = _vision_answer(answers, proposal)
                execution = vision.plan_execution(proposal, answer)
                if execution is not None:
                    break
                if vision.opening_allowed(proposal):
                    # open it, then look again at the opened list
                    _vision_execute(page, {"action": "click",
                                           "point": proposal["point"]}, crop)
                    rect = dict(entry.get("rect") or {})
                    rect["height"] = (rect.get("height") or 0) + 260
                    crop = vision.crop_for(rect, viewport) or crop
                    continue
                break
        if execution is None or proposal is None:
            continue
        try:
            _vision_execute(page, execution, crop)
        except Exception:  # noqa: BLE001 - a failed click parks, never retries blind
            continue
        after = _vision_state(page, entry)
        verified = bool(after) and after != before
        if verified and vision_proposer and crop is not None \
                and proposal.get("kind") in ("choice", "rating", "dropdown") \
                and execution.get("option") and calls < 6:
            # Bit 17 confirmation look: state changed, but did the *right*
            # choice land? Geometry errors no validation can see (points
            # pulled to centre, choices swapped) are caught here. A clear
            # "different choice selected" parks and never learns; unsure
            # keeps the state-change verdict. No second click either way.
            try:
                image = page.screenshot(clip=crop)
                calls += 1
                check = vision_proposer(
                    image, {"label": proposal.get("label") or "",
                            "verify_option": execution["option"]})
                image = None
                if isinstance(check, dict) and check.get("selected") \
                        and float(check.get("confidence") or 0) >= 0.8 \
                        and not vision._matches(check["selected"],
                                                execution["option"]):
                    verified = False
            except Exception:  # noqa: BLE001 - confirmation is best-effort
                pass
        if not verified:
            # hallucinated or inert control: park it, quarantine a learned kit
            if record:
                trace.setdefault("vision_failed", []).append(
                    vision.fingerprint(entry))
            continue
        value = execution.get("option") or execution.get("text") or answer
        rescued.append({"label": proposal["label"], "value": str(value or ""),
                        "ledger_label": entry.get("label") or proposal["label"]})
        if crop is not None and not record:
            trace.setdefault("vision", []).append(
                vision.learned_entry(entry, proposal, execution, crop))
        elif record:
            trace.setdefault("vision", []).append(record)
    return rescued



DOWNLOAD_CONTROLS = """() => [...document.querySelectorAll('a[href], button, [role=button]')]
  .filter(el => { const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0; })
  .map((el, i) => { el.setAttribute('data-rc-download', String(i));
    return {index: i,
      label: (el.getAttribute('aria-label') || el.innerText || '').trim().slice(0, 160),
      href: el.href || '', download: el.hasAttribute('download')}; })"""


def capture_copies(page, package, trace, *, review=False):
    """Bit 24: capture confirmation/offer/application-copy downloads and a
    print-to-PDF copy into the candidate's documents/. Best-effort and
    truthful: a refused or failed copy is parked in the trace in plain
    words and never changes the application outcome. Nothing downloaded
    is ever executed or opened."""
    folder = package.get("candidate_folder")
    trace.setdefault("downloads", [])
    trace.setdefault("download_parked", [])
    if not folder:
        return
    company = str(package.get("company") or "")
    title = str(package.get("title") or "")
    try:
        controls = page.evaluate(DOWNLOAD_CONTROLS) or []
    except Exception:  # noqa: BLE001 - page still changing
        controls = []
    captured = 0
    for control in controls:
        if captured >= 3:
            break
        label, href = control.get("label", ""), control.get("href", "")
        if not downloads.is_download_control(
                label, href, bool(control.get("download"))):
            continue
        kind = downloads.kind_of(label, href)
        suggested = href.rsplit("/", 1)[-1].split("?")[0] if href else ""
        if re.search(r"\bprint\b", label, re.I) and not suggested:
            continue  # print handled by print-to-PDF below, not a click
        ok, reason = downloads.decide(suggested)
        if suggested and not ok:
            trace["download_parked"].append(reason)
            continue
        try:
            with page.expect_download(timeout=8_000) as waiting:
                page.locator(
                    f'[data-rc-download="{control["index"]}"]').click(
                    timeout=5_000)
            download = waiting.value
            record = downloads.save_file(
                folder, download.path(),
                download.suggested_filename or suggested,
                kind=kind, company=company, title=title)
            trace["downloads"].append(record)
            captured += 1
        except ValueError as error:
            trace["download_parked"].append(str(error))
        except Exception:  # noqa: BLE001 - a copy is never worth the outcome
            trace["download_parked"].append(
                "a copy the site offered did not download, so none was "
                "kept; download it yourself from the site if you need it")
    if captured:
        return
    # No download control worked: a print-to-PDF copy where the browser
    # allows it (Chromium headless). Failure parks plainly.
    try:
        pdf = page.pdf(prefer_css_page_size=True,
                       display_header_footer=False)
        record = downloads.print_copy(folder, pdf, company=company,
                                      title=title)
        record["kind"] = "review-copy" if review else "confirmation"
        trace["downloads"].append(record)
    except Exception:  # noqa: BLE001
        trace["download_parked"].append(
            "Visaly could not save a print copy of this page; use your "
            "browser's Print / Save as PDF if you want one")


def walk(page, package, answers, begin, recipe, *, permitted=None, wait_receipt=30_000,
         trace=None):
    """Fill and submit a multi-step form on an already opened page.

    Returns (observation, trace). Raises ValueError with a REASON: prefix to park.
    """
    documents = {record["file"].rsplit("/", 1)[-1]: record for record in package["documents"]}
    found["form_url"] = None
    trace = {} if trace is None else trace  # the caller's dict: kept even when the walk stops
    trace.update(start=[], next=[], submit=[], steps=[], guided={}, proved=[], asked=[])
    stage.say("Finding the application form")
    blockers(page)
    decline_cookies(page)
    dismiss_overlays(page)
    if not is_form(inspect(page)):
        route_stop(page)
    for _ in range(3):
        fields = inspect(page)
        blockers(page, fields)
        if is_form(fields):
            break
        label, control = button(page, recipe["start"], roles=("button", "link"), same_ok=True)
        for _wait in range(80):  # a slow page draws its Apply button late: look for a while
            if control:
                break
            page.wait_for_timeout(250)
            fields = inspect(page)
            if is_form(fields):
                break
            label, control = button(page, recipe["start"], roles=("button", "link"),
                                    same_ok=True)
        if is_form(fields):
            break
        if not control:
            pick = guided(page, "start", trace)
            if not pick:
                raise ValueError("FORM_UNAVAILABLE: no application form or Apply button found.")
            label, control = pick[:2]
        trace["start"].append(label)
        decline_cookies(page)  # a banner that came late would cover the button
        try:
            interact.natural_click(control, timeout=10_000)
        except Exception as error:  # noqa: BLE001 - only a browser timeout is expected here
            if isinstance(error, ValueError) or not await_fields(page):
                raise  # not the form opening over the button
        settle(page)
        await_fields(page)
    else:
        raise ValueError("FORM_UNAVAILABLE: the Apply buttons did not open a form.")
    if trace["guided"].get("start"):
        trace["proved"].append("start")  # the button the model picked did open the form
    found["form_url"] = page.url  # where the form itself is, for opening it directly later

    reviewed = []
    graph = steps.new_graph()
    trace["graph"] = graph
    filled_answers = {}  # label -> value Visaly put in, for the review sweep
    encountered = set()  # fields already planned: later values are not pre-fill
    backtracks = 0
    account_checked = False
    for _step in range(MAX_STEPS):
        step_from = time.monotonic()
        blockers(page, fields)
        if not account_checked:
            account_checked = True
            account = account_check(page, package)
            trace["account"] = account["state"]
            if account["block"]:
                raise ValueError(
                    "NEEDS_ACCOUNT[wrong_account]: " + account["words"])
        if receipt(page):
            raise ValueError("RECONCILE: a confirmation is visible before submitting.")
        page_text = page.locator("body").inner_text()[:20_000]
        progress = steps.parse_progress(page_text)
        review_step = steps.is_review(page_text, fields)
        if steps.draft_saved(page_text):
            graph["draft_saved"] = True
        # Conditional rounds (Bit 7): fill what is here, look again — an answer
        # can reveal questions, require new ones, or feed a dependent list
        # (country -> state). Repeat until the step stops changing, bounded.
        items, missing, unfilled = [], [], []
        filled_ok = set()  # (label, type, occurrence) already held on the page
        for _round in range(4):
            if add_repeat_blocks(page, fields, package):
                settle(page)
                fields = inspect(page)
                page_text = page.locator("body").inner_text()[:20_000]
            stage.say("Working out the answers")
            items, missing = plan_step(fields, answers, documents, page_text,
                                       encountered)
            items = entry_overrides(items, package)
            missing = [label for label in missing
                       if not any(i.get("label") == label
                                  and i.get("status") in ("answer", "upload")
                                  for i in items)]
            stage.say("Filling in the form and attaching your CV")
            # later rounds fill only what is new or still empty: re-filling a
            # list that already holds its answer can toggle it shut
            seen_count, todo = {}, []
            for item in items:
                mark = (item.get("label"), item.get("type"))
                seen_count[mark] = seen_count.get(mark, 0) + 1
                item["_mark"] = (*mark, seen_count[mark])
                if item["_mark"] not in filled_ok or not item.get("value"):
                    todo.append(item)
            unfilled = fill(page, todo)
            for item in todo:
                if item.get("status") in ("answer", "upload") \
                        and item.get("label") not in unfilled:
                    filled_ok.add(item["_mark"])
                    if item.get("status") == "answer":
                        filled_answers[item["label"]] = item.get("value") or ""
            settle(page)
            again = inspect(page)
            changed = steps.diff_fields(fields, again)
            fields = again
            if not (changed["revealed"] or changed["newly_required"]
                    or changed["options_arrived"]):
                break
            trace.setdefault("conditional", []).append(changed)
        if missing:
            raise ValueError("FORM_INCOMPLETE: " + "; ".join(missing)[:200])
        required_unfilled = [label for label in unfilled
                             if any(i.get("label") == label and i.get("required") for i in items)]
        if required_unfilled:
            raise ValueError("FORM_INCOMPLETE: the page would not take "
                             + "; ".join(required_unfilled)[:200])
        accounted = step_ledger(page, items, unfilled)  # C3: failure raises
        if not accounted["submit_ok"]:
            # Vision rescue (Bit 8): only the unread leftovers, after the
            # worker pass, bounded and verified. Rescued answers join the
            # step; anything the rescue reveals is filled in one more round.
            rescued = vision_rescue(page, accounted, answers, recipe, trace)
            if rescued:
                for got in rescued:
                    filled_answers[got["label"]] = got["value"]
                    items.append({"label": got["ledger_label"], "type": "vision",
                                  "status": "answer", "value": got["value"],
                                  "required": True})
                fields = inspect(page)
                more_items, _more_missing = plan_step(fields, answers, documents,
                                                     page_text, encountered)
                todo = [i for i in more_items
                        if i.get("status") in ("answer", "upload")
                        and i["label"] not in filled_answers]
                if todo:
                    still = fill(page, todo)
                    items.extend(todo)
                    unfilled = [label for label in unfilled if label in still]
                    for i in todo:
                        if i.get("status") == "answer" and i["label"] not in still:
                            filled_answers[i["label"]] = i.get("value") or ""
                accounted = step_ledger(page, items, unfilled)
        if True:
            trace.setdefault("ledger", []).append(accounted["summary"])
            if not accounted["submit_ok"]:
                names = "; ".join(
                    f"{p['label']} ({p['reason']})" for p in accounted["parked"]
                    if p["required"] or p["reason_code"] in ledger.UNACCOUNTED)
                # guided mode (Bit 13): the exact boxes, one at a time, in
                # plain words for the candidate in their own browser
                trace["guided_queue"] = guided_mode.queue(accounted["parked"])
                raise ValueError(
                    "FORM_INCOMPLETE: Visaly could not account for every box on this "
                    f"step, so nothing was sent: {names}"[:400])
        # Review sweep (Bit 7): the summary must agree with what was filled,
        # before any button that could send is pressed.
        if review_step:
            if not trace.get("review_copy_done"):
                trace["review_copy_done"] = True
                capture_copies(page, package, trace, review=True)
            check = steps.review_check(summary_pairs(page), filled_answers)
            graph["review"] = {**check, "swept_at": datetime.now(UTC).isoformat()}
            if check["mismatched"]:
                raise ValueError(
                    "FORM_REVIEW: the review page disagrees with what Visaly filled ("
                    + ", ".join(check["mismatched"][:5])
                    + "), so nothing was sent. Check it yourself.")
        for item in items:
            if item.get("autofill_conflict"):
                trace.setdefault("autofill_unknown", []).append(
                    item["label"])
                filled_answers[item["label"]] = item.get("value") or ""
        dispositions = {}
        for item in items:
            if item.get("status") in ("answer", "upload", "prefilled"):
                dispositions[item["label"]] = "filled"
            elif item.get("required"):
                dispositions[item["label"]] = "parked-required"
            else:
                dispositions[item["label"]] = "parked"
        branches = {i["label"]: i.get("value") for i in items
                    if i.get("type") in ("radio", "select", "listbox", "checkbox")
                    and i.get("status") == "answer"}
        steps.record_step(
            graph, url=page.url, title=page.title()[:120], progress=progress,
            fields=fields, dispositions=dispositions, branches=branches,
            timing_ms=int((time.monotonic() - step_from) * 1000), review=review_step)
        visits = next((st["visits"] for st in graph["steps"]
                       if st["id"] == graph["current"]), 1)
        if visits > 4:  # the same step again and again: a loop, not progress
            raise ValueError("FORM_VALIDATION: this step keeps coming back, "
                             "so nothing was sent.")
        reviewed.append(
            {
                "url": page.url,
                "fields": [{k: v for k, v in item.items() if k not in ("id", "_mark")} for item in items],
                "ledger": accounted["summary"] if accounted else {},
            }
        )
        trace["steps"].append([item.get("label", "") for item in items][:40])
        next_label, next_control = button(page, recipe["next"])
        submit_label = submit_control = None
        if not next_control:
            submit_label, submit_control = button(page, recipe["submit"])
            if not submit_control:
                pick = guided(page, "advance", trace,
                              progress=progress, review=review_step)
                if pick and pick[2] == "next":
                    next_label, next_control = pick[:2]
                elif pick:
                    submit_label, submit_control = pick[:2]
        if next_control and steps.nav_kind(
                next_label, progress, review_step) == "submit":
            # C2: a submit-like Next (bare Continue/Proceed on a final or
            # unmarked step, Next on a final/review step) never takes the
            # Next path past the submit safeguards. On a review step the
            # press is the candidate's; otherwise it is reclassified as
            # the submit control and every safeguard below applies
            # (ledger already checked, graph verdict, destination,
            # robot-check recipe, begin() before the click).
            if review_step:
                raise ValueError(
                    "FORM_REVIEW: this looks like the review step and its only button "
                    f"says {next_label!r}, which may send the application, so Visaly "
                    "filled everything and did not press it. Check it and press it yourself.")
            submit_label, submit_control = next_label, next_control
            next_label = next_control = None
        if next_control:
            before = fingerprint(page, fields)
            trace["next"].append(next_label)
            interact.natural_click(next_control, timeout=10_000)
            settle(page)
            fields = inspect(page)
            if fingerprint(page, fields) == before:
                # Validation routing (Bit 7): tie errors to fields, put right
                # what is only shape, go back for an earlier step's error,
                # else park with the page's own words.
                errors = validation_errors(page)
                known = [label for st in graph["steps"] for label in st["fields"]]
                routed = steps.route_validation(errors, fields, known)
                fixed = False
                for error in routed:
                    if error["where"] != "this-step" or not error["fixable"]:
                        continue
                    item = next((i for i in items
                                 if i.get("label") == error["label"]
                                 and i.get("status") == "answer"), None)
                    better = item and steps.fix_value(
                        error["label"], item.get("value"), error["message"])
                    if better and better != item.get("value"):
                        item["value"] = better
                        filled_answers[error["label"]] = better
                        fixed = not fill(page, [item])
                if fixed:
                    interact.natural_click(next_control, timeout=10_000)
                    settle(page)
                    fields = inspect(page)
                if fingerprint(page, fields) == before:
                    earlier = [e for e in routed if e["where"] == "earlier-step"]
                    _back_label, back_control = button(page, BACK_LABELS, same_ok=True)
                    if earlier and back_control and backtracks < 2:
                        backtracks += 1
                        trace.setdefault("back", []).append(earlier[0]["label"])
                        interact.natural_click(back_control, timeout=10_000)
                        settle(page)
                        fields = inspect(page)
                        continue
                    message = "; ".join(
                        f"{e['label']}: {e['message']}" if e["label"] else e["message"]
                        for e in routed) or validation_message(page)
                    raise ValueError(
                        "FORM_VALIDATION: " + (message or "the step did not advance after Next.")
                    )
            if next_label == trace["guided"].get("next") and "next" not in trace["proved"]:
                trace["proved"].append("next")
                recipe = {**recipe, "next": [next_label, *recipe["next"]]}  # later steps: by code
            continue
        if not submit_control:
            if graph.get("draft_saved"):
                raise ValueError(
                    "FORM_DRAFT: the site saved a draft and this step has no way on "
                    "Visaly can press. Your answers are kept; open it again to carry on.")
            raise ValueError("FORM_AMBIGUOUS: no Next or Submit control on this step.")
        for _ in range(80):  # an upload still being read keeps Submit greyed out for a while
            if submit_control.is_enabled():
                break
            page.wait_for_timeout(250)
        else:
            message = validation_message(page)
            raise ValueError("FORM_INCOMPLETE: the Submit control is disabled"
                             + (f" ({message})." if message else "."))
        verdict = steps.graph_verdict(graph)  # M3: checked pre-submit
        if not verdict["filled_ok"]:
            raise ValueError(
                "FORM_INCOMPLETE: " + "; ".join(verdict["reasons"])[:300]
                + ", so nothing was sent.")
        action = submit_control.evaluate("b => (b.form && b.form.action) || ''")
        if permitted and action and not permitted(action):
            raise ValueError("FORM_DESTINATION: the form sends to another site.")
        if recipe.get("robot_check"):
            if submit_label == trace["guided"].get("submit"):
                trace["proved"].append("submit")  # found and ready; a person presses it
            # the form is filled and every answer is kept; a person presses Submit
            raise ValueError(
                "CAPTCHA_REFUSED_OWN: this employer's form checks for robots when Submit is "
                "pressed, so Visaly filled it in and did not press it. Nothing was sent.")
        trace["submit"].append(submit_label)
        begin(digest({"application_id": package["application_id"], "steps": reviewed}))
        stage.say("Pressing Submit and waiting for the employer's confirmation")
        replies, said = [], ""
        page.on("response", lambda r: replies.append(r) if r.request.method in (
            "POST", "PUT") else None)
        submit_control.click(timeout=10_000)
        deadline = time.monotonic() + wait_receipt / 1000
        while time.monotonic() < deadline:
            settle(page)
            observed = receipt(page)
            if observed:
                capture_copies(page, package, trace)
                if submit_label == trace["guided"].get("submit"):
                    trace["proved"].append("submit")
                return observed, trace
            try:  # a message that shows only for a moment (a toast, an error line)
                said = validation_message(page) or " ".join(
                    page.locator('[role="alert"], [role="status"], [class*="toast" i]')
                    .first.inner_text(timeout=300).split())[:300] or said
            except Exception:  # noqa: BLE001, S110 - nothing is showing
                pass
            page.wait_for_timeout(200)
        stopped = getattr(permitted, "blocked", None) or []
        if not replies and any(ROBOT_CHECK.search(target) for target in stopped):
            # the page asked for a robot check instead of sending anything
            raise ValueError("CAPTCHA_REFUSED_OWN: the form asked for a robot check when Submit was "
                             "pressed. Nothing was sent.")
        # no confirmation seen: keep what the page shows, so the stop can be read afterwards
        try:
            if package.get("after_screenshot"):
                page.screenshot(path=package["after_screenshot"], full_page=True, timeout=8_000)
                Path(package["after_screenshot"]).chmod(0o600)
            if package.get("after_text"):
                text = " ".join(page.locator("body").inner_text(timeout=3_000).split())[:1500]
                message = validation_message(page) or said
                lines = []
                for reply in replies[-8:]:  # the site's own answers to the send
                    try:
                        body = " ".join(reply.text().split())[:300]
                    except Exception:  # noqa: BLE001
                        body = "(no body)"
                    lines.append(f"REPLY {reply.status} {reply.url[:120]} {body}")
                stopped = getattr(permitted, "blocked", None) or []
                if stopped:
                    lines.append("STOPPED BY VISALY'S GUARD: " + "; ".join(stopped[-12:]))
                Path(package["after_text"]).write_text(
                    (f"THE FORM SAID: {message}\n\n" if message else "")
                    + ("\n".join(lines) + "\n\n" if lines else "") + text, "utf-8")
                Path(package["after_text"]).chmod(0o600)
        except Exception:  # noqa: BLE001, S110 - evidence, not a condition
            pass
        return None, trace
    raise ValueError(f"FORM_TOO_LONG: more than {MAX_STEPS} steps.")


# ---------------------------------------------------------------- browser session


def profile_dir(folder, portal, host):
    return Path(folder) / "browser" / (portal if portal != "generic" else host)


def guard(url, recipe):
    host = urlsplit(url).hostname
    allowed = {site_of(host), *recipe["post_suffixes"]}

    def permitted(target):
        name = urlsplit(target).hostname or ""
        return any(name == s or name.endswith("." + s) for s in allowed)

    def enforce(route):
        request = route.request
        if permitted(request.url) or (
            request.method == "GET" and not request.is_navigation_request()
        ):
            route.fallback()
        else:
            enforce.blocked.append(f"{request.method} {request.url[:140]}")
            if os.environ.get("VISALY_FORM_DEBUG"):
                print("guard blocked", enforce.blocked[-1], flush=True)
            route.abort()

    enforce.blocked = []  # what the guard stopped: the first thing to check after a stop
    permitted.blocked = enforce.blocked
    return enforce, permitted


def route_generic(package, answers, approved, executable, begin, finish, *, setup=None):
    """Submit through the generic walker. Auto mode only (review digests cover one page)."""
    if approved is not None:
        raise ValueError("REVIEW_ONLY: multi-step portals submit only in auto mode.")
    url = package.get("apply_url")
    if not url:
        raise ValueError("A verified application URL is required.")
    folder = package.get("candidate_folder")
    portal, host, recipe = recipe_for(folder, url)
    from playwright.sync_api import Error, sync_playwright

    attempted = {"value": False}

    def mark(review_digest):
        begin(review_digest)
        attempted["value"] = True

    observation, trace, outcome = None, {}, "parked"
    # Step graph (Bit 7) kept with the fill session, so a walk that parks
    # mid-form (login expired between steps, validation, review) resumes
    # knowing where it got to. Degrades to nothing without a candidate db.
    folder_path = Path(folder) if folder else None
    if folder_path is not None:
        # Bit 19: a host that blocked the walker is helper-only, and one
        # host gets one paced form at a time. Explicit blocks are parked
        # for the candidate, never retried through.
        from . import workerroute

        decision = workerroute.decide(folder_path, url)
        if decision["route"] == "parked":
            raise ValueError(f"HELPER_ONLY: {decision['reason']}")
        if decision["route"] == "helper":
            raise ValueError(f"HELPER_FIRST: {decision['reason']}")
        wait = workerroute.claim(folder_path, url)
        if wait:
            raise ValueError(
                f"PACING_WAIT: this site is being paced so it does not turn "
                f"Visaly away; try again in about {max(1, wait // 60)} minutes.")
        fillsession.start(folder_path, package.get("application_id"), url, portal=portal)
    try:
        with sync_playwright() as driver:
            session = profile_dir(folder, portal, host) if folder else None
            options = {"executable_path": executable, "chromium_sandbox": True,
                       "timeout": 20_000, "accept_downloads": True}
            if session:
                # Bit 19 profile hygiene: always the persistent per-portal
                # profile (cookies, consent and sign-in survive between
                # applications, storage is never cleared), with the
                # candidate's own locale/timezone, consistent every run.
                from . import workerroute

                session.mkdir(mode=0o700, parents=True, exist_ok=True)
                context = driver.chromium.launch_persistent_context(
                    session, **options, **workerroute.profile_options(folder))
                browser = None
            else:
                browser = driver.chromium.launch(**options)
                context = browser.new_context(accept_downloads=True)
            try:
                if setup:
                    setup(context)  # tests serve a fake portal; registered before the guard
                enforce, permitted = guard(url, recipe)
                context.route("**/*", enforce)
                page = context.new_page()
                # Bit 21: bounded transient retry, Retry-After honoured,
                # DNS/TLS park plain; session kept for resume.
                interact.goto_resilient(page, url)
                if not permitted(page.url):
                    raise ValueError("The vacancy redirected outside its application site.")
                settle(page)
                observation, _ = walk(page, package, answers, mark, recipe, permitted=permitted,
                                      trace=trace)
                outcome = "submitted" if observation else "uncertain"
            finally:
                context.close()
                if browser:
                    browser.close()
    except ValueError as error:
        if folder_path is not None:
            from . import workerroute

            from . import blocks

            kind = blocks.classify(str(error))
            if kind:
                workerroute.note_warning(
                    folder_path, url, blocked=blocks.is_hard(kind), kind=kind)
            elif any(code in str(error).upper() for code in
                     ("CAPTCHA", "ANTI_BOT", "FIREWALL", "BLOCKED")):
                workerroute.note_warning(folder_path, url, blocked=True,
                                         kind="firewall")
            else:
                workerroute.release(folder_path, url)
        learn(folder, host, portal, trace, str(error).split(":", 1)[0])
        if folder_path is not None and trace.get("graph"):
            fillsession.record_steps(folder_path, package.get("application_id"),
                                     trace["graph"])
            if str(error).startswith("NEEDS_ACCOUNT"):
                kind = fillsession.classify(hint=str(error).split("[", 1)[-1].split("]")[0]) \
                    or "session_expired"
                fillsession.wait_for_candidate(
                    folder_path, package.get("application_id"), kind, url=url)
            elif not attempted["value"]:
                fillsession.transition(folder_path, package.get("application_id"),
                                       "parked", reason=str(error)[:300])
        if not attempted["value"] or str(error).startswith("CAPTCHA_REFUSED"):
            raise  # nothing was sent: this is a stop, not an unconfirmed send
    except Error as error:
        if folder_path is not None:
            from . import workerroute

            workerroute.release(folder_path, url)
        learn(folder, host, portal, trace, "BROWSER_ERROR")
        if not attempted["value"]:
            raise ValueError(
                f"Portal run could not finish: {str(error).splitlines()[0]}"
            ) from error
    else:
        if folder_path is not None:
            from . import blocks, workerroute

            workerroute.release(folder_path, url)
            blocks.note_success(folder_path, url, route="walker")
        learn(folder, host, portal, trace, outcome)
        if folder_path is not None and trace.get("graph"):
            fillsession.record_steps(folder_path, package.get("application_id"),
                                     trace["graph"])
            if observation:
                fillsession.transition(folder_path, package.get("application_id"), "done")
    return finish(observation)


def login(folder, url, executable=None):
    """Open a visible browser with the portal's saved session so the candidate can sign in.

    Rolecraft never sees or stores the password; it only reuses the browser profile.
    """
    portal, host, _ = portal_for(url)
    session = profile_dir(folder, portal, host)
    session.mkdir(mode=0o700, parents=True, exist_ok=True)
    from playwright.sync_api import sync_playwright

    with sync_playwright() as driver:
        context = driver.chromium.launch_persistent_context(
            session, headless=False, executable_path=executable, chromium_sandbox=True
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(safe_url(url), wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_event("close", timeout=0)
        context.close()
    return {"portal": portal, "host": host, "session": str(session)}
