// The form zoo's shared builders (Muse Visaly Bit 3).
//
// Each builder reproduces a control kit's *behaviour* — how it opens, filters,
// takes a value only through the events it listens to, clears what was typed,
// portals its list to the end of the page — in plain vanilla JS. No framework
// is vendored and nothing is fetched: a fixture must run offline, identically
// on Mac and Windows, and the thing under test is Visaly's driver, not React.
// A value counts only when the page's own state took it (benchField readers),
// never because a box merely shows some text.
window.zooSeq = 0;
window.zooId = function (p) { return p + (++window.zooSeq); };
window.zooEl = function (tag, attrs, text) {
  var el = document.createElement(tag);
  Object.keys(attrs || {}).forEach(function (k) {
    if (k === 'class') { el.className = attrs[k]; }
    else if (k === 'style') { el.setAttribute('style', attrs[k]); }
    else { el.setAttribute(k, attrs[k]); }
  });
  if (text != null) { el.textContent = text; }
  return el;
};
window.zooWrap = function (label, required) {
  var form = document.getElementById('form');
  var wrap = zooEl('div', {'class': 'zoo-field', style: 'margin:10px 0'});
  var lab = zooEl('div', {'class': 'zoo-label', id: zooId('zl')},
    label + (required ? ' *' : ''));
  wrap.appendChild(lab);
  form.appendChild(wrap);
  return {wrap: wrap, labelId: lab.id};
};
window.zooText = function (label, o) {
  o = o || {};
  var id = zooId('zt'), w = zooWrap(label, o.required);
  var input = zooEl(o.textarea ? 'textarea' : 'input', {
    id: id, type: o.type || 'text', 'aria-labelledby': w.labelId,
    placeholder: o.placeholder || '', autocomplete: o.autocomplete || 'off',
    name: o.name || ''});
  if (o.required) { input.required = true; }
  if (o.value) { input.value = o.value; }
  if (o.readonly) { input.readOnly = true; }
  w.wrap.appendChild(input);
  var state = o.value || '';
  input.addEventListener('input', function () { state = input.value; });
  input.addEventListener('change', function () { state = input.value; });
  if (o.mask) { zooMask(input, o.mask, function (v) { state = v; }); }
  benchField(label, function () { return state; });
  return input;
};
window.zooMask = function (input, kind, set) {
  // a keystroke mask: rebuilds the value from the digits typed, as
  // PrimeReact InputMask / react-imask do; a bare value-set is put back
  var state = '';
  input.addEventListener('input', function (e) {
    if (!/^insert|^delete/.test(e.inputType || '')) { input.value = state; return; }
    var d = input.value.replace(/\D/g, '');
    if (kind === 'date') {
      d = d.slice(0, 8);
      state = d.length > 4 ? d.slice(0, 2) + '/' + d.slice(2, 4) + '/' + d.slice(4)
        : d.length > 2 ? d.slice(0, 2) + '/' + d.slice(2) : d;
    } else {  // postcode-ish: letters then digits, upper-cased
      state = input.value.toUpperCase().replace(/[^A-Z0-9 ]/g, '').slice(0, 8);
    }
    input.value = state; set(state);
  });
};
// A searchable combobox as React Select / MUI Autocomplete / Ant Select draw
// it: input role=combobox, listbox portalled to <body>, typed text cleared on
// blur, only a pressed option sets state. Options: remote (async, late),
// multi (chips), grouped, disabled, virtual (windowed rendering of a long
// list), existing value with a clear button, aria-activedescendant.
window.zooCombo = function (label, choices, o) {
  o = o || {};
  var id = zooId('zc'), w = zooWrap(label, o.required);
  var control = zooEl('div', {'class': 'select__control zoo-box',
    style: 'border:1px solid #999;padding:4px;width:340px;display:flex;gap:4px;flex-wrap:wrap'});
  var chips = zooEl('span', {'class': 'zoo-chips'});
  var single = zooEl('span', {'class': 'select__single-value'}, o.existing || '');
  var input = zooEl('input', {id: id, role: 'combobox', 'aria-expanded': 'false',
    'aria-autocomplete': 'list', 'aria-labelledby': w.labelId,
    'aria-controls': id + '-list', autocomplete: 'off', style: 'border:0;outline:0;flex:1'});
  if (o.required) { input.setAttribute('aria-required', 'true'); }
  control.appendChild(chips); control.appendChild(single); control.appendChild(input);
  if (o.clearable) {
    var clear = zooEl('button', {type: 'button', 'aria-label': 'Clear ' + label}, '×');
    clear.addEventListener('click', function () { value = ''; values = []; drawChips(); });
    control.appendChild(clear);
  }
  w.wrap.appendChild(control);
  var value = o.existing || '', values = o.existing && o.multi ? [o.existing] : [];
  var list = null, timer = null, active = -1, shown = [];
  function drawChips() {
    chips.innerHTML = '';
    values.forEach(function (v) {
      var chip = zooEl('span', {'class': 'select__multi-value zoo-chip',
        style: 'background:#eef;border-radius:8px;padding:1px 6px;margin-right:4px'}, v);
      var x = zooEl('button', {type: 'button', 'aria-label': 'Remove ' + v}, '×');
      x.addEventListener('click', function () {
        values = values.filter(function (y) { return y !== v; }); drawChips(); });
      chip.appendChild(x); chips.appendChild(chip);
    });
    single.textContent = o.multi ? '' : value;
  }
  drawChips();
  function close() {
    if (list) { list.remove(); list = null; }
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
  }
  function pick(c) {
    if (o.multi) {
      if (values.indexOf(c) < 0) { values.push(c); }
      drawChips(); input.value = ''; search(); input.focus();
    } else {
      value = c; drawChips(); input.value = ''; close();
    }
  }
  function optionEl(c, i) {
    var text = typeof c === 'string' ? c : c.text;
    var opt = zooEl('div', {role: 'option', id: id + '-opt-' + i,
      'class': 'zoo-opt', style: 'padding:4px;cursor:pointer'}, text);
    if (c.disabled) {
      opt.setAttribute('aria-disabled', 'true');
      opt.setAttribute('style', 'padding:4px;color:#aaa;cursor:not-allowed');
    }
    if (o.virtual) {
      opt.setAttribute('aria-setsize', String(shown.length));
      opt.setAttribute('aria-posinset', String(i + 1));
    }
    opt.addEventListener('mousedown', function (e) { e.preventDefault(); });
    opt.addEventListener('click', function () { if (!c.disabled) { pick(text); } });
    return opt;
  }
  function draw(hits) {
    shown = hits;
    if (!list) {
      list = zooEl('div', {id: id + '-list', role: 'listbox',
        'aria-labelledby': w.labelId,
        'aria-multiselectable': o.multi ? 'true' : 'false',
        style: 'border:1px solid #999;width:340px;background:#fff;max-height:180px;overflow:auto'});
      document.body.appendChild(list);
      if (o.virtual) {
        list.addEventListener('scroll', function () { renderWindow(); });
      }
    }
    renderWindow();
    input.setAttribute('aria-expanded', 'true');
  }
  function renderWindow() {
    if (!list) { return; }
    list.innerHTML = '';
    var start = 0, slice = shown;
    if (o.virtual) {
      start = Math.max(0, Math.min(shown.length - 8,
        Math.floor(list.scrollTop / 24)));
      slice = shown.slice(start, start + 8);
      var top = zooEl('div', {style: 'height:' + (start * 24) + 'px'});
      list.appendChild(top);
    }
    var lastGroup = null;
    slice.forEach(function (c, j) {
      if (c.group && c.group !== lastGroup) {
        lastGroup = c.group;
        list.appendChild(zooEl('div', {role: 'group', 'aria-label': c.group,
          style: 'font-weight:700;padding:4px'}, c.group));
      }
      list.appendChild(optionEl(c, start + j));
    });
    if (o.virtual) {
      var rest = shown.length - start - slice.length;
      list.appendChild(zooEl('div', {style: 'height:' + (rest * 24) + 'px'}));
    }
    if (!shown.length) {
      list.appendChild(zooEl('div', {style: 'padding:4px;color:#777'}, 'No options'));
    }
  }
  function search() {
    var q = input.value.toLowerCase();
    var flat = choices.filter(function (c) {
      return (typeof c === 'string' ? c : c.text).toLowerCase().indexOf(q) >= 0;
    });
    if (o.remote) {
      if (q.length < (o.minChars || 1)) { draw([]); return; }
      clearTimeout(timer);
      draw([{text: 'Loading…', disabled: true}]);
      timer = setTimeout(function () { draw(flat.slice(0, o.limit || 6)); },
        o.delay || 600);
      return;
    }
    draw(flat);
  }
  input.addEventListener('mousedown', function () {
    if (input.getAttribute('aria-expanded') === 'true') { close(); } else { search(); }
  });
  input.addEventListener('input', search);
  input.addEventListener('keydown', function (e) {
    if (e.key === 'ArrowDown') {
      if (!list) { search(); }
      active = Math.min(active + 1, shown.length - 1);
      if (o.activedescendant && shown[active]) {
        input.setAttribute('aria-activedescendant', id + '-opt-' + active);
      }
      e.preventDefault();
    } else if (e.key === 'Enter' && list && active >= 0 && shown[active]) {
      var c = shown[active];
      if (!c.disabled) { pick(typeof c === 'string' ? c : c.text); }
      e.preventDefault();
    } else if (e.key === 'Escape') { close(); }
  });
  input.addEventListener('blur', function () {
    input.value = ''; setTimeout(close, 120);
  });
  benchField(label, function () { return o.multi ? values.join(', ') : value; });
  return input;
};
// A listbox behind a button: Radix Select / Headless UI Listbox / Chakra
// Menu / PrimeReact Dropdown. Options take focus (or a filter box sits in
// the panel); only a pressed option sets state.
window.zooListButton = function (label, choices, o) {
  o = o || {};
  var id = zooId('zb'), w = zooWrap(label, o.required);
  var button = zooEl('button', {type: 'button', id: id, 'aria-haspopup': 'listbox',
    'aria-expanded': 'false', 'aria-labelledby': w.labelId + ' ' + id + '-v',
    style: 'border:1px solid #999;padding:5px;width:340px;text-align:left'});
  var shown = zooEl('span', {id: id + '-v'}, o.existing || 'Select…');
  button.appendChild(shown);
  w.wrap.appendChild(button);
  var value = o.existing || '', panel = null;
  function close() {
    if (panel) { panel.remove(); panel = null; }
    button.setAttribute('aria-expanded', 'false');
  }
  button.addEventListener('click', function () {
    if (panel) { close(); return; }
    panel = zooEl('div', {style: 'border:1px solid #999;width:340px;background:#fff'});
    var list = zooEl('ul', {role: 'listbox', 'aria-labelledby': w.labelId,
      style: 'list-style:none;margin:0;padding:0;max-height:200px;overflow:auto'});
    function draw(q) {
      var keepTop = list.scrollTop;
      list.innerHTML = '';
      var hits = choices.filter(function (c) {
        return c.toLowerCase().indexOf((q || '').toLowerCase()) >= 0;
      });
      var startAt = 0;
      if (o.virtual) {
        startAt = Math.max(0, Math.min(hits.length - 8,
          Math.floor(keepTop / 24)));
        var topSpacer = zooEl('div', {style: 'height:' + (startAt * 24) + 'px'});
        list.appendChild(topSpacer);
        hits = hits.slice(startAt, startAt + 8);
      }
      hits.forEach(function (c) {
        var li = zooEl('li', {role: 'option', tabindex: '-1',
          style: 'padding:5px;cursor:pointer'}, c);
        li.addEventListener('click', function () {
          value = c; shown.textContent = c; close(); button.focus();
        });
        li.addEventListener('keydown', function (e) {
          if (e.key === 'Enter' || e.key === ' ') { li.click(); e.preventDefault(); }
        });
        list.appendChild(li);
      });
      if (o.virtual) {
        var rest = choices.length - startAt - hits.length;
        list.appendChild(zooEl('div', {style: 'height:' + (rest * 24) + 'px'}));
        list.scrollTop = keepTop;
      }
    }
    if (o.virtual) {
      list.addEventListener('scroll', function () { draw(''); });
    }
    if (o.filter) {
      var filter = zooEl('input', {'aria-label': 'Filter ' + label,
        placeholder: 'Search', style: 'width:96%;margin:4px'});
      filter.addEventListener('input', function () { draw(filter.value); });
      panel.appendChild(filter);
      setTimeout(function () { filter.focus(); }, 0);
    }
    draw('');
    panel.appendChild(list);
    document.body.appendChild(panel);
    button.setAttribute('aria-expanded', 'true');
    if (o.focusOptions && list.firstChild) { list.firstChild.focus(); }
  });
  benchField(label, function () { return value; });
  return button;
};
// Select2 / Chosen: a hidden native select behind a styled container; the
// dropdown carries its own search box. State lives in the native select.
window.zooSelect2 = function (label, choices, o) {
  o = o || {};
  var id = zooId('zs'), w = zooWrap(label, o.required);
  var native = zooEl('select', {id: id, 'aria-labelledby': w.labelId,
    style: 'display:none'});
  if (o.multi) { native.multiple = true; }
  native.appendChild(zooEl('option', {value: ''}, ''));
  choices.forEach(function (c) { native.appendChild(zooEl('option', {}, c)); });
  var box = zooEl('span', {'class': 'select2-container', role: 'combobox',
    'aria-expanded': 'false', 'aria-labelledby': w.labelId, tabindex: '0',
    'aria-multiselectable': o.multi ? 'true' : 'false',
    style: 'display:inline-block;border:1px solid #999;padding:5px;width:340px'},
    o.placeholder || 'Select…');
  w.wrap.appendChild(native); w.wrap.appendChild(box);
  var panel = null;
  function sync() {
    var picked = [].slice.call(native.selectedOptions)
      .map(function (x) { return x.text; }).filter(Boolean);
    box.textContent = picked.join(', ') || o.placeholder || 'Select…';
  }
  native.addEventListener('change', sync);
  function close() {
    if (panel) { panel.remove(); panel = null; }
    box.setAttribute('aria-expanded', 'false');
  }
  box.addEventListener('click', function () {
    if (panel) { close(); return; }
    panel = zooEl('div', {style: 'border:1px solid #999;width:340px;background:#fff'});
    var search = zooEl('input', {'aria-label': 'Search ' + label,
      style: 'width:96%;margin:4px'});
    var list = zooEl('ul', {role: 'listbox', style: 'list-style:none;margin:0;padding:0'});
    function draw(q) {
      list.innerHTML = '';
      choices.filter(function (c) {
        return c.toLowerCase().indexOf(q.toLowerCase()) >= 0;
      }).forEach(function (c) {
        var li = zooEl('li', {role: 'option', style: 'padding:5px;cursor:pointer'}, c);
        li.addEventListener('click', function () {
          [].slice.call(native.options).forEach(function (opt) {
            if (opt.text === c) { opt.selected = true; }
            else if (!o.multi) { opt.selected = false; }
          });
          native.dispatchEvent(new Event('change', {bubbles: true}));
          if (!o.multi) { close(); }
        });
        list.appendChild(li);
      });
    }
    search.addEventListener('input', function () { draw(search.value); });
    draw('');
    panel.appendChild(search); panel.appendChild(list);
    document.body.appendChild(panel);
    box.setAttribute('aria-expanded', 'true');
    setTimeout(function () { search.focus(); }, 0);
  });
  benchField(label, function () {
    return [].slice.call(native.selectedOptions)
      .map(function (x) { return x.text; }).filter(Boolean).join(', ');
  });
  return native;
};
window.zooNativeSelect = function (label, choices, o) {
  o = o || {};
  var id = zooId('zn'), w = zooWrap(label, o.required);
  var select = zooEl('select', {id: id, 'aria-labelledby': w.labelId});
  if (o.multi) { select.multiple = true; select.size = 4; }
  if (o.required) { select.required = true; }
  if (!o.multi) { select.appendChild(zooEl('option', {value: ''}, 'Select…')); }
  var groups = {};
  choices.forEach(function (c) {
    var opt = zooEl('option', {}, typeof c === 'string' ? c : c.text);
    if (c.disabled) { opt.disabled = true; }
    if (c.group) {
      if (!groups[c.group]) {
        groups[c.group] = zooEl('optgroup', {label: c.group});
        select.appendChild(groups[c.group]);
      }
      groups[c.group].appendChild(opt);
    } else { select.appendChild(opt); }
    if (o.existing && (typeof c === 'string' ? c : c.text) === o.existing) {
      opt.selected = true;
    }
  });
  w.wrap.appendChild(select);
  benchField(label, function () {
    return [].slice.call(select.selectedOptions)
      .map(function (x) { return x.text; })
      .filter(function (t) { return t && t !== 'Select…'; }).join(', ');
  });
  return select;
};
window.zooChoices = function (label, choices, o) {
  // radio/checkbox groups, yes/no button pairs, switches: o.kind decides
  o = o || {};
  var w = zooWrap(label, o.required);
  var group = zooEl('div', {role: o.kind === 'switch' ? 'group' : 'radiogroup',
    'aria-labelledby': w.labelId});
  w.wrap.appendChild(group);
  var value = o.existing || '';
  if (o.kind === 'switch') {
    var sw = zooEl('button', {type: 'button', role: 'switch',
      'aria-checked': value === 'Yes' ? 'true' : 'false',
      'aria-labelledby': w.labelId}, value || 'Off');
    sw.addEventListener('click', function () {
      value = value === 'Yes' ? 'No' : 'Yes';
      sw.setAttribute('aria-checked', String(value === 'Yes'));
      sw.textContent = value;
    });
    group.appendChild(sw);
  } else if (o.kind === 'buttons') {
    choices.forEach(function (c) {
      var b = zooEl('button', {type: 'button', 'aria-pressed': String(value === c)}, c);
      b.addEventListener('click', function () {
        value = c;
        [].slice.call(group.children).forEach(function (x) {
          x.setAttribute('aria-pressed', String(x === b)); });
      });
      group.appendChild(b);
    });
  } else {
    var name = zooId('zg');
    choices.forEach(function (c) {
      var lab = zooEl('label', {});
      var input = zooEl('input', {type: o.kind === 'checks' ? 'checkbox' : 'radio',
        name: name + (o.kind === 'checks' ? '[]' : '')});
      if (o.required && o.kind !== 'checks') { input.required = true; }
      lab.appendChild(input);
      lab.appendChild(document.createTextNode(' ' + c));
      group.appendChild(lab);
    });
    if (o.kind === 'checks') {
      // checkbox groups in a fieldset, as the reader groups them
      var fs = zooEl('fieldset', {});
      var legend = zooEl('legend', {}, label + (o.required ? ' *' : ''));
      fs.appendChild(legend);
      while (group.firstChild) { fs.appendChild(group.firstChild); }
      w.wrap.replaceChild(fs, group);
      group = fs;
    }
  }
  benchField(label, function () {
    if (o.kind === 'checks') {
      return [].slice.call(group.querySelectorAll('input:checked'))
        .map(function (x) { return x.parentNode.textContent.trim(); }).join(', ');
    }
    if (o.kind === 'buttons' || o.kind === 'switch') { return value; }
    var on = group.querySelector('input:checked');
    return on ? on.parentNode.textContent.trim() : '';
  });
  return group;
};
// A calendar popup datepicker (MUI/Ant/Prime style): readonly or typed input,
// a button opens a month grid; only a pressed day sets state.
window.zooCalendar = function (label, o) {
  o = o || {};
  var id = zooId('zd'), w = zooWrap(label, o.required);
  var input = zooEl('input', {id: id, 'aria-labelledby': w.labelId,
    placeholder: o.placeholder || 'DD/MM/YYYY', autocomplete: 'off'});
  if (o.readonly) { input.readOnly = true; }
  if (o.required) { input.required = true; }
  var open = zooEl('button', {type: 'button', 'aria-label': 'Choose date for ' + label}, '📅');
  w.wrap.appendChild(input); w.wrap.appendChild(open);
  var value = '', panel = null;
  var months = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
    'August', 'September', 'October', 'November', 'December'];
  var view = {year: o.year || 2027, month: o.month != null ? o.month : 1};
  function fmt(y, m, d) {
    var p = function (n) { return ('0' + n).slice(-2); };
    return o.format === 'mdy' ? p(m + 1) + '/' + p(d) + '/' + y
      : p(d) + '/' + p(m + 1) + '/' + y;
  }
  input.addEventListener('input', function () { value = input.value; });
  function draw() {
    panel.innerHTML = '';
    var head = zooEl('div', {});
    var prev = zooEl('button', {type: 'button', 'aria-label': 'Previous month'}, '‹');
    var next = zooEl('button', {type: 'button', 'aria-label': 'Next month'}, '›');
    prev.addEventListener('click', function () {
      view.month -= 1; if (view.month < 0) { view.month = 11; view.year -= 1; } draw(); });
    next.addEventListener('click', function () {
      view.month += 1; if (view.month > 11) { view.month = 0; view.year += 1; } draw(); });
    head.appendChild(prev);
    head.appendChild(zooEl('span', {}, months[view.month] + ' ' + view.year));
    head.appendChild(next);
    panel.appendChild(head);
    var grid = zooEl('div', {role: 'grid', 'aria-label': months[view.month] + ' ' + view.year});
    var days = new Date(view.year, view.month + 1, 0).getDate();
    for (var d = 1; d <= days; d += 1) {
      (function (day) {
        var b = zooEl('button', {type: 'button',
          'aria-label': day + ' ' + months[view.month] + ' ' + view.year}, String(day));
        b.addEventListener('click', function () {
          value = fmt(view.year, view.month, day);
          input.value = value;
          input.dispatchEvent(new Event('input', {bubbles: true}));
          input.dispatchEvent(new Event('change', {bubbles: true}));
          panel.remove(); panel = null;
        });
        grid.appendChild(b);
      })(d);
    }
    panel.appendChild(grid);
  }
  open.addEventListener('click', function () {
    if (panel) { panel.remove(); panel = null; return; }
    panel = zooEl('div', {role: 'dialog', 'aria-label': 'Choose a date',
      style: 'border:1px solid #999;background:#fff;width:300px'});
    document.body.appendChild(panel);
    draw();
  });
  benchField(label, function () { return value; });
  return input;
};
window.zooSegmentedDate = function (label, o) {
  o = o || {};
  var form = document.getElementById('form');
  var fs = zooEl('fieldset', {});
  fs.appendChild(zooEl('legend', {}, label + (o.required ? ' *' : '')));
  var parts = {};
  [['Day', 'DD', 2], ['Month', 'MM', 2], ['Year', 'YYYY', 4]].forEach(function (p) {
    var input = zooEl('input', {'aria-label': p[0], placeholder: p[1],
      maxlength: String(p[2]), inputmode: 'numeric', style: 'width:60px'});
    if (o.required) { input.required = true; }
    parts[p[0]] = input;
    fs.appendChild(input);
  });
  form.appendChild(fs);
  benchField(label, function () {
    var d = parts.Day.value, m = parts.Month.value, y = parts.Year.value;
    return d && m && y ? y + '-' + ('0' + m).slice(-2) + '-' + ('0' + d).slice(-2) : '';
  });
  return fs;
};
// intl-tel-input style: a flag button opens a searchable country list; the
// dial code is state beside the number, not part of the typed value.
window.zooIntlTel = function (label, o) {
  o = o || {};
  var id = zooId('zp'), w = zooWrap(label, o.required);
  var countries = [['United Kingdom', '+44'], ['Ireland', '+353'],
    ['United States', '+1'], ['Germany', '+49'], ['France', '+33'],
    ['United Arab Emirates', '+971'], ['Pakistan', '+92'], ['India', '+91']];
  var code = o.code || '+44', panel = null;
  var flag = zooEl('button', {type: 'button',
    'aria-label': 'Country code, currently ' + code, 'aria-haspopup': 'listbox'}, code);
  var input = zooEl('input', {id: id, type: 'tel', 'aria-labelledby': w.labelId,
    autocomplete: 'tel'});
  if (o.required) { input.required = true; }
  w.wrap.appendChild(flag); w.wrap.appendChild(input);
  var number = '';
  input.addEventListener('input', function () { number = input.value; });
  flag.addEventListener('click', function () {
    if (panel) { panel.remove(); panel = null; return; }
    panel = zooEl('div', {style: 'border:1px solid #999;width:300px;background:#fff'});
    var search = zooEl('input', {'aria-label': 'Search country', placeholder: 'Search'});
    var list = zooEl('ul', {role: 'listbox', 'aria-label': 'Country',
      style: 'list-style:none;margin:0;padding:0'});
    function draw(q) {
      list.innerHTML = '';
      countries.filter(function (c) {
        return c[0].toLowerCase().indexOf(q.toLowerCase()) >= 0;
      }).forEach(function (c) {
        var li = zooEl('li', {role: 'option', style: 'padding:5px;cursor:pointer'},
          c[0] + ' ' + c[1]);
        li.addEventListener('click', function () {
          code = c[1]; flag.textContent = code;
          flag.setAttribute('aria-label', 'Country code, currently ' + code);
          panel.remove(); panel = null;
        });
        list.appendChild(li);
      });
    }
    search.addEventListener('input', function () { draw(search.value); });
    draw('');
    panel.appendChild(search); panel.appendChild(list);
    document.body.appendChild(panel);
    setTimeout(function () { search.focus(); }, 0);
  });
  benchField(label, function () {
    var n = number.replace(/[\s-]/g, '');
    if (!n) { return ''; }
    if (n.charAt(0) === '+') { return n; }
    return code + n.replace(/^0/, '');
  });
  return input;
};
window.zooRich = function (label, o) {
  o = o || {};
  var w = zooWrap(label, o.required);
  var bar = zooEl('div', {role: 'toolbar', 'aria-label': 'Formatting'});
  ['Bold', 'Italic', 'Bulleted list'].forEach(function (name) {
    var b = zooEl('button', {type: 'button', 'aria-label': name, tabindex: '-1'}, name[0]);
    b.addEventListener('mousedown', function (e) { e.preventDefault(); });
    bar.appendChild(b);
  });
  var editor = zooEl('div', {contenteditable: 'true', role: 'textbox',
    'aria-multiline': 'true', 'aria-labelledby': w.labelId,
    style: 'border:1px solid #999;min-height:60px;width:340px'});
  if (o.required) { editor.setAttribute('aria-required', 'true'); }
  w.wrap.appendChild(bar); w.wrap.appendChild(editor);
  var text = '';
  editor.addEventListener('input', function () { text = editor.innerText.trim(); });
  benchField(label, function () { return text; });
  return editor;
};
window.zooUpload = function (label, o) {
  o = o || {};
  var id = zooId('zu'), w = zooWrap(label, o.required);
  var input = zooEl('input', {id: id, type: 'file', 'aria-labelledby': w.labelId,
    accept: '.pdf,.doc,.docx', style: 'display:none'});
  var name = zooEl('span', {'class': 'zoo-file-name'});
  var zone = zooEl('div', {style: 'border:2px dashed #999;padding:16px;width:340px'},
    o.dropzone ? 'Drop your file here or browse' : '');
  var button = zooEl('button', {type: 'button'}, o.button || 'Attach');
  button.addEventListener('click', function () { input.click(); });
  zone.appendChild(button); zone.appendChild(name);
  w.wrap.appendChild(zone); w.wrap.appendChild(input);
  var file = '';
  function took(f) {
    file = f ? f.name : '';
    name.textContent = file;
    if (f && o.onFile) { o.onFile(f); }
  }
  input.addEventListener('change', function () { took(input.files[0]); });
  zone.addEventListener('dragover', function (e) { e.preventDefault(); });
  zone.addEventListener('drop', function (e) {
    e.preventDefault(); took(e.dataTransfer.files[0]);
  });
  benchField(label, function () { return file; });
  return input;
};
window.zooSignature = function (label) {
  var w = zooWrap(label, true);
  var canvas = zooEl('canvas', {width: '340', height: '90', tabindex: '0',
    role: 'img', 'aria-label': label + ' signature pad', 'aria-required': 'true',
    'class': 'signature-pad', style: 'border:1px solid #999'});
  w.wrap.appendChild(canvas);
  var clear = zooEl('button', {type: 'button'}, 'Clear signature');
  w.wrap.appendChild(clear);
  benchField(label, function () { return ''; });  // only the candidate can sign
  return canvas;
};
window.zooSlider = function (label, o) {
  o = o || {};
  var id = zooId('zr'), w = zooWrap(label, o.required);
  var input = zooEl('input', {id: id, type: 'range', min: String(o.min || 0),
    max: String(o.max || 20), step: '1', value: String(o.min || 0),
    'aria-labelledby': w.labelId});
  var out = zooEl('output', {}, String(o.min || 0));
  input.addEventListener('input', function () { out.textContent = input.value; });
  w.wrap.appendChild(input); w.wrap.appendChild(out);
  benchField(label, function () {
    return input.value === String(o.min || 0) && !input.dataset.touched
      ? '' : input.value;
  });
  input.addEventListener('input', function () { input.dataset.touched = '1'; });
  input.addEventListener('change', function () { input.dataset.touched = '1'; });
  return input;
};
window.zooSubmit = function (text) {
  var b = zooEl('button', {}, text || 'Submit application');
  document.getElementById('form').appendChild(b);
  return b;
};
