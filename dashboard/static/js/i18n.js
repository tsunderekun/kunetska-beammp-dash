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
      [/^(.+) свободно$/, '{value} свободно'],
      [/^Ошибка запуска: (.+)$/, 'Ошибка запуска: {value}'],
      [/^Ошибка остановки: (.+)$/, 'Ошибка остановки: {value}'],
      [/^Ошибка перезапуска: (.+)$/, 'Ошибка перезапуска: {value}'],
      [/^Не удалось загрузить пул машин: (.+)$/, 'Не удалось загрузить пул машин: {value}'],
      [/^Не удалось загрузить трассы: (.+)$/, 'Не удалось загрузить трассы: {value}'],
      [/^Не удалось изменить трассу: (.+)$/, 'Не удалось изменить трассу: {value}'],
      [/^Не удалось удалить трассу: (.+)$/, 'Не удалось удалить трассу: {value}'],
      [/^Не удалось очистить трассы: (.+)$/, 'Не удалось очистить трассы: {value}'],
      [/^Не удалось запустить трассу: (.+)$/, 'Не удалось запустить трассу: {value}'],
      [/^Пул сохранён\. Активно машин: (.+)$/, 'Пул сохранён. Активно машин: {value}'],
      [/^Ошибка сохранения пула: (.+)$/, 'Ошибка сохранения пула: {value}'],
      [/^Ошибка команды: (.+)$/, 'Ошибка команды: {value}'],
      [/^Ошибка снятия участника: (.+)$/, 'Ошибка снятия участника: {value}'],
      [/^Ошибка отправки: (.+)$/, 'Ошибка отправки: {value}'],
      [/^Команда "(.+)" отправлена$/, 'Команда "{value}" отправлена'],
      [/^Ошибка отправки команды: (.+)$/, 'Ошибка отправки команды: {value}'],
      [/^Ошибка сохранения: (.+)$/, 'Ошибка сохранения: {value}'],
      [/^Не удалось загрузить конфигурацию: (.+)$/, 'Не удалось загрузить конфигурацию: {value}'],
      [/^Мод (.+): включен\. Отсчёт перезапуска запущен\.$/, 'Мод {value}: включен. Отсчёт перезапуска запущен.'],
      [/^Мод (.+): отключен\. Отсчёт перезапуска запущен\.$/, 'Мод {value}: отключен. Отсчёт перезапуска запущен.'],
      [/^Мод (.+): включен$/, 'Мод {value}: включен'],
      [/^Мод (.+): отключен$/, 'Мод {value}: отключен'],
      [/^Ошибка переключения мода: (.+)$/, 'Ошибка переключения мода: {value}'],
      [/^Обработка (\d+) модов\.\.\.$/, 'Обработка {value} модов...'],
      [/^Успешно обработано: (\d+) модов\. Отсчёт перезапуска запущен\.$/, 'Успешно обработано: {value} модов. Отсчёт перезапуска запущен.'],
      [/^Успешно обработано: (\d+) модов!$/, 'Успешно обработано: {value} модов!'],
      [/^Бэкап (.+) удален\. Отсчёт перезапуска запущен\.$/, 'Бэкап {value} удален. Отсчёт перезапуска запущен.'],
      [/^Бэкап (.+) удален$/, 'Бэкап {value} удален'],
      [/^Мод (.+) удален\. Отсчёт перезапуска запущен\.$/, 'Мод {value} удален. Отсчёт перезапуска запущен.'],
      [/^Мод (.+) удален$/, 'Мод {value} удален'],
      [/^Ошибка удаления: (.+)$/, 'Ошибка удаления: {value}'],
      [/^(.+) восстановлен\. Отсчёт перезапуска запущен\.$/, '{value} восстановлен. Отсчёт перезапуска запущен.'],
      [/^(.+) восстановлен!$/, '{value} восстановлен!'],
      [/^Ошибка восстановления: (.+)$/, 'Ошибка восстановления: {value}'],
      [/^Мод (.+) загружен\. Отсчёт перезапуска запущен\.$/, 'Мод {value} загружен. Отсчёт перезапуска запущен.'],
      [/^Мод (.+) загружен!$/, 'Мод {value} загружен!'],
      [/^Ошибка загрузки: (.+)$/, 'Ошибка загрузки: {value}'],
      [/^Сравнение (\d+) модов\.\.\.$/, 'Сравнение {value} модов...'],
      [/^Загружено (\d+) из (\d+); ошибок: (\d+)\. Перезапуск не подтверждён: (.+)\. Проверьте состояние сервера\.$/, 'Загружено {value} из {size}; ошибок: {count}. Перезапуск не подтверждён: {extra}. Проверьте состояние сервера.'],
      [/^Загружено (\d+) из (\d+); ошибок: (\d+)\. Перезапуск уже был запланирован\.$/, 'Загружено {value} из {size}; ошибок: {count}. Перезапуск уже был запланирован.'],
      [/^Загружено (\d+) из (\d+); ошибок: (\d+)\.$/, 'Загружено {value} из {size}; ошибок: {count}.'],
      [/^Плагин (.+): включен\. Отсчёт перезапуска запущен\.$/, 'Плагин {value}: включен. Отсчёт перезапуска запущен.'],
      [/^Плагин (.+): отключен\. Отсчёт перезапуска запущен\.$/, 'Плагин {value}: отключен. Отсчёт перезапуска запущен.'],
      [/^Плагин (.+): включен$/, 'Плагин {value}: включен'],
      [/^Плагин (.+): отключен$/, 'Плагин {value}: отключен'],
      [/^Плагин (.+) удален\. Отсчёт перезапуска запущен\.$/, 'Плагин {value} удален. Отсчёт перезапуска запущен.'],
      [/^Плагин (.+) удален$/, 'Плагин {value} удален'],
      [/^Загрузка плагина (.+)\.\.\.$/, 'Загрузка плагина {value}...'],
      [/^Плагин (.+) установлен\. Отсчёт перезапуска запущен\.$/, 'Плагин {value} установлен. Отсчёт перезапуска запущен.'],
      [/^Плагин (.+) установлен!$/, 'Плагин {value} установлен!'],
      [/^Ошибка загрузки плагина: (.+)$/, 'Ошибка загрузки плагина: {value}'],
      [/^Ошибка загрузки файла плагина: (.+)$/, 'Ошибка загрузки файла плагина: {value}'],
      [/^Файл (.+) сохранен и применен!$/, 'Файл {value} сохранен и применен!'],
      [/^Файл (.+) сохранен\. Отсчёт перезапуска запущен\.$/, 'Файл {value} сохранен. Отсчёт перезапуска запущен.'],
      [/^Перезапуск не выполнен: (.+)$/, 'Перезапуск не выполнен: {value}'],
      [/^Не удалось отменить перезапуск: (.+)$/, 'Не удалось отменить перезапуск: {value}'],
      [/^Установка времени: (.+)\.\.\.$/, 'Установка времени: {value}...'],
      [/^Время установлено: (.+)$/, 'Время установлено: {value}'],
      [/^Ошибка установки времени: (.+)$/, 'Ошибка установки времени: {value}'],
      [/^Ошибка управления временем: (.+)$/, 'Ошибка управления временем: {value}'],
      [/^Длина суток: (.+)$/, 'Длина суток: {value}'],
      [/^Ошибка длины суток: (.+)$/, 'Ошибка длины суток: {value}'],
      [/^Не удалось установить карту \((\d+)\)$/, 'Не удалось установить карту ({value})'],
      [/^Ошибка применения карты: (.+)$/, 'Ошибка применения карты: {value}'],
      [/^Роль обновлена: (.+)$/, 'Роль обновлена: {value}'],
      [/^Бэкап создан: (.+)$/, 'Бэкап создан: {value}'],
      [/^Манифест пересчитан: (\d+) модов$/, 'Манифест пересчитан: {value} модов']
    ];
    for (var i = 0; i < patterns.length; i++) {
      var match = text.match(patterns[i][0]);
      if (match) {
        var result = t(patterns[i][1]);
        result = result.replace(/\{(\d+|value|size|count|extra)\}/g, function (token, name) {
          var index = name === 'value' ? 1 : name === 'size' ? 2 : name === 'count' ? 3 : name === 'extra' ? 4 : Number(name);
          return index > 0 && index < match.length ? t(match[index]) : token;
        });
        return result;
      }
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
        if (node.tagName === 'OPTGROUP' && node.hasAttribute('label')) translate(node, 'label');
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
