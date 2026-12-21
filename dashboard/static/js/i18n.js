(function () {
  'use strict';
  var supported = ['en', 'ru', 'de', 'es', 'pt-br', 'fr', 'pl'];
  var dictionaries = {};
  var source = new WeakMap();
  var active = 'en';
  var request = 0;
  var script = document.currentScript;
  var base = new URL('../i18n/', script.src);

  function normalize(value) {
    value = String(value || '').toLowerCase();
    if (value.indexOf('pt') === 0) return 'pt-br';
    var short = value.split('-')[0];
    return supported.indexOf(value) >= 0 ? value : (supported.indexOf(short) >= 0 ? short : 'en');
  }
  function load(code) {
    if (!dictionaries[code]) {
      dictionaries[code] = fetch(new URL(code + '.json', base)).then(function (r) {
        if (!r.ok) throw new Error('Dictionary unavailable');
        return r.json();
      }).catch(function () { return {}; });
    }
    return dictionaries[code];
  }
  var english = {}, current = {};
  function t(text) {
    if (active === 'ru') return text;
    return Object.prototype.hasOwnProperty.call(current, text) ? current[text] :
      (Object.prototype.hasOwnProperty.call(english, text) ? english[text] : text);
  }
  function translateText(text) {
    var exact = t(text);
    if (exact !== text || active === 'ru') return exact;
    var patterns = [
      [/^порт (\d+)$/, 'порт {value}'],
      [/^обновлено в ([\d:]+)$/, 'обновлено в {value}'],
      [/^Сервер не в сети · обновлено в ([\d:]+)$/, 'Сервер не в сети · обновлено в {value}'],
      [/^Состояние: (undefined|true|false|\d+)$/, 'Состояние: {value}'],
      [/^(\d+) модов · ([\d.]+) МБ$/, '{value} модов · {size} МБ'],
      [/^Слишком много попыток\. Повторите через (\d+) сек\.$/, 'Слишком много попыток. Повторите через {value} сек.'],
      [/^Выбраны все игроки \((\d+)\)\.$/, 'Выбраны все игроки ({value}).'],
      [/^Выбрано (\d+) из (\d+)\.$/, 'Выбрано {value} из {size}.'],
      [/^Список игроков загружается — старт применится ко всем игрокам \((\d+)\)\.$/, 'Список игроков загружается — старт применится ко всем игрокам ({value}).'],
      [/^(.+) свободно$/, '{value} свободно']
    ];
    for (var i = 0; i < patterns.length; i++) {
      var match = text.match(patterns[i][0]);
      if (match) return t(patterns[i][1]).replace('{value}', match[1]).replace('{size}', match[2] || '');
    }
    return text;
  }
  function translate(node, name) {
    var value = name ? node.getAttribute(name) : node.nodeValue;
    if (!value || !value.trim()) return;
    var stored = source.get(node) || {};
    var key = name || '#text';
    if (!stored[key] || value !== stored[key].output) stored[key] = { original: value };
    var original = stored[key].original;
    var translated = original.replace(/^(\s*)([\s\S]*?)(\s*)$/, function (_, before, text, after) {
      return before + translateText(text) + after;
    });
    stored[key].output = translated;
    source.set(node, stored);
    if (value !== translated) {
      if (name) node.setAttribute(name, translated); else node.nodeValue = translated;
    }
  }
  function applyTranslations(root) {
    root = root || document.body;
    if (!root || (root.nodeType === 1 && root.closest('[data-i18n-skip]'))) return;
    function visit(node) {
      if (node.nodeType === 3) { translate(node); return; }
      if (node.nodeType !== 1 && node.nodeType !== 9 && node.nodeType !== 11) return;
      if (node.nodeType === 1) {
        if (node.matches('[data-i18n-skip], script, style, textarea')) return;
        ['placeholder', 'title', 'aria-label'].forEach(function (name) {
          if (node.hasAttribute(name)) translate(node, name);
        });
        if (node.matches('input[type=button], input[type=submit], input[type=reset]') && node.hasAttribute('value')) translate(node, 'value');
      }
      Array.from(node.childNodes).forEach(visit);
    }
    visit(root);
  }
  function refreshNav() {
    document.querySelectorAll('.nav-item[data-tab]').forEach(function (el) {
      var label = el.querySelector('[data-i18n]');
      if (label) { el.title = label.textContent.trim(); el.setAttribute('aria-label', label.textContent.trim()); }
    });
  }
  function setLanguage(code) {
    code = normalize(code);
    var sequence = ++request;
    try { localStorage.setItem('dashboard_lang', code); } catch (e) {}
    return Promise.all([load('en'), code === 'ru' ? Promise.resolve({}) : load(code)]).then(function (dicts) {
      if (sequence !== request) return;
      english = dicts[0]; current = dicts[1]; active = code;
      document.documentElement.lang = code;
      var selector = document.getElementById('dashboard-language');
      if (selector) selector.value = code;
      applyTranslations(document.body);
      var title = document.body.getAttribute('data-i18n-title');
      if (title) document.title = t(title);
      refreshNav();
      document.dispatchEvent(new CustomEvent('ki18n:change', { detail: { language: code } }));
    });
  }
  window.ki18n = { t: t, applyTranslations: applyTranslations, setLanguage: setLanguage };
  window.applyTranslations = applyTranslations;
  var saved;
  try { saved = localStorage.getItem('dashboard_lang'); } catch (e) {}
  var selector = document.getElementById('dashboard-language');
  if (selector) selector.addEventListener('change', function () { setLanguage(selector.value); });
  setLanguage(saved || navigator.language || 'en');
  var observer = new MutationObserver(function (changes) {
    changes.forEach(function (change) {
      if (change.type === 'characterData') applyTranslations(change.target.parentNode);
      else change.addedNodes.forEach(function (node) {
        if (node.nodeType === 3) applyTranslations(node.parentNode);
        else applyTranslations(node);
      });
    });
  });
  observer.observe(document.body, { childList: true, subtree: true, characterData: true });
}());
