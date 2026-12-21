'use strict';

const concepts = {
  a: { letter: 'А', name: 'Сводка', description: 'Светлый экран и быстрые действия' },
  b: { letter: 'Б', name: 'Фокус', description: 'Тёмный интерфейс с акцентом на статус' },
  c: { letter: 'В', name: 'Активность', description: 'Устройства и история на первом плане' },
};
const starter = [
  { id: 'phone', name: 'Телефон', owner: 'Александр', state: 'active', ago: '2 мин назад', term: 'Бессрочно', rx: '2,38', tx: '34,10', color: 0 },
  { id: 'laptop', name: 'Рабочий ноутбук', owner: 'Александр', state: 'active', ago: '4 мин назад', term: '30 дней', rx: '0,84', tx: '13,80', color: 1 },
  { id: 'tablet', name: 'Планшет', owner: 'Мария', state: 'paused', ago: 'Вчера', term: 'Бессрочно', rx: '1,09', tx: '3,92', color: 2 },
  { id: 'pc', name: 'Домашний ПК', owner: 'Дмитрий', state: 'active', ago: 'Вчера', term: 'Бессрочно', rx: '0,50', tx: '8,01', color: 1 },
  { id: 'spare', name: 'Запасной телефон', owner: 'Дмитрий', state: 'revoked', ago: 'Нет данных', term: 'Отозван', rx: '0', tx: '0', color: 2 },
];
const stateLabels = { active: 'Разрешён', paused: 'На паузе', revoked: 'Отозван' };
const filterLabels = { all: 'Все', active: 'Активные', paused: 'На паузе', revoked: 'Отозванные' };
const notices = { dns: 'Проблемы с DNS', service: 'Недоступность VPN', expiry: 'Окончание доступа' };
const views = { overview: 'Обзор', devices: 'Устройства', diagnostics: 'Диагностика' };
const icons = { overview: 'home', devices: 'devices', diagnostics: 'diagnostics' };
const gallery = document.getElementById('gallery');

function demoState() {
  return {
    tab: 'overview', profile: '', filter: 'all', query: '', flash: '', checkTime: '09:41',
    vpn: starter.map(item => ({ ...item })), history: [], next: 1,
    notices: { dns: true, service: true, expiry: false },
  };
}
const demos = Object.fromEntries(Object.keys(concepts).map(key => [key, demoState()]));

function escape(value) {
  return String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);
}
const icon = kind => `<i class="icon ${kind}" aria-hidden="true"></i>`;
const brand = '<span class="brand-mark" aria-hidden="true"><i></i></span>';
const chevron = '<i class="chevron" aria-hidden="true"></i>';

function button(text, action, css = 'secondary', glyph = '') {
  return `<button type="button" class="${css}" data-action="${escape(action)}">${glyph ? icon(glyph) : ''}${escape(text)}</button>`;
}

function newDevice(css = 'primary') {
  return button('Добавить устройство', 'create', css, 'plus');
}

function section(title, more = '') {
  return `<div class="section-title"><h3>${escape(title)}</h3>${more}</div>`;
}

function stats(demo) {
  const active = demo.vpn.filter(item => item.state === 'active');
  const recent = active.filter(item => /^(2|4) мин/.test(item.ago));
  return `<div class="stat-pair"><div class="stat"><strong>${active.length}</strong><small>Разрешено устройств</small></div>
    <div class="stat"><strong>${recent.length}</strong><small>Связь за 5 минут</small></div></div>`;
}

function initials(device) {
  return device.name.split(' ').slice(0, 2).map(word => word[0]).join('').toLocaleUpperCase('ru');
}

function avatar(device) {
  return `<span class="avatar type-${device.color}" aria-hidden="true">${escape(initials(device))}</span>`;
}

function deviceRow(device, secondary = '') {
  return `<button type="button" class="device-row" data-action="profile:${escape(device.id)}">
    ${avatar(device)}<span class="device-text"><strong>${escape(device.name)}</strong>
    <small>${escape(secondary || `${device.owner} · ${stateLabels[device.state]}`)}</small></span>${chevron}</button>`;
}

function warning() {
  return `<button type="button" class="alert" data-action="tab:diagnostics"><span class="tone-icon" aria-hidden="true">!</span>
    <span><strong>DNS требует внимания</strong><small>Один домен вернул ошибку</small></span>${chevron}</button>`;
}

function overview(key, demo) {
  const connected = demo.vpn.filter(item => item.state === 'active' && item.ago !== 'Нет данных').slice(0, 2);
  const latest = connected.map(item => deviceRow(item, `${item.owner} · ${item.ago.toLocaleLowerCase('ru')}`)).join('');
  const lastList = latest || '<p class="empty">Недавних подключений пока нет.</p>';
  const allDevices = button('Все устройства', 'tab:devices', 'text-button');
  if (key === 'a') {
    return `<h2>Обзор</h2><section class="status-a"><span class="pill">Служба активна</span><h3>VPN запущен</h3>
      <p class="label">AmneziaWG · awg0</p>${stats(demo)}</section>
      <div class="shortcuts">${newDevice()}${button('Диагностика', 'tab:diagnostics', 'secondary', 'diagnostics')}</div>
      ${warning()}${section('Недавние подключения', allDevices)}<div class="device-list">${lastList}</div>`;
  }
  if (key === 'b') {
    return `<section class="status-b"><span class="pill">Служба активна</span><h2>VPN запущен</h2>
      <p class="label">AmneziaWG · awg0<br>Последняя проверка в ${escape(demo.checkTime)}</p>${stats(demo)}</section>
      ${warning()}${section('Недавние подключения', allDevices)}<div class="device-list">${lastList}</div>
      ${newDevice('primary wide')}`;
  }
  const recents = demo.vpn.filter(item => item.state !== 'revoked').slice(0, 3).map(item =>
    `<button type="button" data-action="profile:${escape(item.id)}"><span class="ring">${avatar(item)}</span>
       <strong>${escape(item.name)}</strong><small>${escape(item.state === 'paused' ? 'На паузе' : item.ago)}</small></button>`).join('');
  const log = demo.history[0] || 'Рабочий ноутбук · 4 мин назад';
  return `${section('Недавние подключения')}
    <div class="recent-strip">${recents || '<p class="empty">Устройств пока нет.</p>'}</div>
    <section class="status-c"><span class="pill">AmneziaWG · awg0</span><h3>VPN запущен</h3>${stats(demo)}</section>
    ${warning()}${section('Последняя активность', allDevices)}
    <p class="label">${escape(log)}</p><div class="spaced">${newDevice('primary wide')}</div>`;
}

function deviceList(demo) {
  const query = demo.query.trim().toLocaleLowerCase('ru');
  const matches = demo.vpn.filter(item =>
    (demo.filter === 'all' || demo.filter === item.state) && `${item.name} ${item.owner}`.toLocaleLowerCase('ru').includes(query));
  return matches.length ? matches.map(item => deviceRow(item)).join('') : '<p class="empty">Устройства не найдены. Проверьте поиск и фильтр.</p>';
}

function fact(label, value, css = '') {
  return `<div class="fact"><span>${escape(label)}</span><strong class="${css}">${escape(value)}</strong></div>`;
}

function devices(key, demo) {
  const item = demo.vpn.find(entry => entry.id === demo.profile);
  if (item) {
    const tone = { active: 'state-ok', paused: 'state-warn', revoked: 'state-revoked' }[item.state];
    const change = [item.state === 'active' ? 'Поставить на паузу' : 'Возобновить доступ', `confirm:${item.state === 'active' ? 'pause' : 'resume'}:${item.id}`];
    const basic = fact('Доступ', stateLabels[item.state], tone) + fact('Срок', item.term) + fact('Последняя связь', item.ago);
    const traffic = fact('Получено сервером', `${item.rx} ГБ`) + fact('Отправлено сервером', `${item.tx} ГБ`);
    const revoked = item.state === 'revoked';
    const edit = ['Изменить подпись', `label:${item.id}`];
    const expiry = ['Изменить срок', `term:${item.id}`];
    const configuration = ['Файл .conf', `export:${item.id}`];
    const revoke = ['Отозвать доступ', `confirm:revoke:${item.id}`];
    const back = button('‹ Все устройства', 'tab:devices', 'text-button back');
    const revokedNote = '<p class="fine">Для повторной выдачи создайте новый профиль.</p>';
    if (key === 'b') {
      const actions = (revoked ? [edit] : [edit, expiry, change, configuration, revoke]);
      return `${back}<h2>${escape(item.name)}</h2><p class="label">${escape(item.owner)}</p>
        <div class="profile-lines">${basic}${traffic}</div>${section('Действия')}
        <div class="settings-list">${actions.map(([label, action]) =>
          `<button type="button" class="settings-row ${action.includes('revoke') ? 'state-revoked' : ''}" data-action="${escape(action)}">${escape(label)}${chevron}</button>`).join('')}</div>${revoked ? revokedNote : ''}`;
    }
    if (key === 'c') {
      return `${back}<div class="profile-spotlight"><span class="ring">${avatar(item)}</span>
        <h2>${escape(item.name)}</h2><p class="label">${escape(item.owner)}</p><span class="profile-badge ${tone}">${stateLabels[item.state]}</span></div>
        <div class="profile-traffic"><div><strong>${escape(item.rx)} ГБ</strong><small>Получено сервером</small></div>
        <div><strong>${escape(item.tx)} ГБ</strong><small>Отправлено сервером</small></div></div>
        <div class="profile-lines">${fact('Срок', item.term)}${fact('Последняя связь', item.ago)}</div>
        <div class="action-pair">${button(...edit)}${revoked ? '' : button(...expiry)}</div>
        ${revoked ? revokedNote : `${button(...change, 'primary wide')}<div class="action-pair">${button(...configuration)}${button(...revoke, 'danger')}</div>`}`;
    }
    return `${back}
      <h2>${escape(item.name)}</h2><p class="label">${escape(item.owner)}</p>
      <div class="detail-box">${basic}${traffic}</div>
      <div class="action-pair">${button(...edit)}${revoked ? '' : button(...expiry)}</div>
      ${revoked ? revokedNote : `<div class="action-pair">${button(...change)}${button(...configuration)}</div>${button(...revoke, 'danger wide')}`}`;
  }
  const filters = Object.entries(filterLabels).map(([id, name]) =>
    `<button type="button" class="secondary" data-action="filter:${id}" aria-pressed="${id === demo.filter}">${name}</button>`).join('');
  return `<h2>Устройства</h2><input class="search" type="search" aria-label="Поиск устройств" placeholder="Устройство или владелец" value="${escape(demo.query)}">
    <div class="filters" aria-label="Фильтры">${filters}</div>${newDevice('primary wide')}
    <div class="device-list spaced" data-results>${deviceList(demo)}</div>`;
}

function diagnostics(demo) {
  const logs = demo.history.length ? demo.history.slice(0, 4) : ['Телефон · 2 мин назад', 'Рабочий ноутбук · 4 мин назад'];
  return `<h2>Диагностика</h2><p class="label">Демонстрационная проверка в ${escape(demo.checkTime)}</p>
    <div class="detail-box">${fact('VPN-служба', 'Активна', 'state-ok')}${fact('Интерфейс', 'awg0')}${fact('example.com', 'Разрешается', 'state-ok')}
    ${fact('github.com', 'SERVFAIL', 'state-warn')}${fact('cloudflare.com', 'Разрешается', 'state-ok')}${fact('Внешний VPN-тест', 'Не настроен')}
    ${fact('Диск занят', '26%')}${fact('Свободно памяти', '984 МиБ')}</div>${button('Обновить проверку', 'refresh', 'primary wide')}
    ${section('История')}${logs.map(log => `<p class="fine">${escape(log)}</p>`).join('')}`;
}

function access(demo) {
  const controls = Object.entries(notices).map(([key, title]) =>
    `<button type="button" class="secondary setting-switch spaced" data-action="notice:${key}" aria-pressed="${demo.notices[key]}">${title}<span class="toggle-track" aria-hidden="true"></span></button>`).join('');
  return `<h2>Доступ</h2><p class="label">Настройки личной панели</p>
    <div class="detail-box">${fact('Привязка телефона', 'Демо')}${fact('Проверка входа', 'Блокировка Android')}
      ${fact('Управление', 'Один владелец')}</div>${section('Уведомления в Telegram')}${controls}`;
}

function render(key) {
  const host = gallery.querySelector(`[data-key="${key}"]`);
  const demo = demos[key];
  const content = host.querySelector('.phone-content');
  const page = { overview: () => overview(key, demo), devices: () => devices(key, demo), diagnostics: () => diagnostics(demo), access: () => access(demo) }[demo.tab];
  content.innerHTML = `${demo.flash ? `<p class="flash" role="status">${escape(demo.flash)}</p>` : ''}${page()}`;
  for (const nav of host.querySelectorAll('.nav button')) {
    if (nav.dataset.action === `tab:${demo.tab}`) nav.setAttribute('aria-current', 'page');
    else nav.removeAttribute('aria-current');
  }
}

function navigate(key, view, profile = '') {
  Object.assign(demos[key], { tab: view, profile, flash: '' });
  render(key);
  gallery.querySelector(`[data-key="${key}"] .phone-content`).scrollTop = 0;
}

let modal = null;

function closeSheet(restoreFocus = true) {
  if (!modal) return;
  const { host, previous } = modal;
  for (const sibling of host.querySelector('.phone').children) sibling.inert = false;
  host.querySelector('.shade').remove();
  modal = null;
  if (restoreFocus && document.contains(previous)) previous.focus();
}

function sheet(key, title, detail, fields, action, label = 'Подтвердить', destructive = false) {
  closeSheet();
  const host = gallery.querySelector(`[data-key="${key}"]`);
  const layer = document.createElement('div');
  const heading = `sheet-${key}`;
  layer.className = 'shade';
  layer.innerHTML = `<form class="sheet" role="dialog" aria-modal="true" aria-labelledby="${heading}">
    <h3 id="${heading}">${escape(title)}</h3><p>${escape(detail)}</p>${fields}
    <div class="sheet-foot"><button type="button" class="secondary" data-action="close">Отмена</button>
    ${action ? `<button type="submit" class="${destructive ? 'danger' : 'primary'}">${escape(label)}</button>` : ''}</div></form>`;
  modal = { host, previous: document.activeElement };
  const phone = host.querySelector('.phone');
  for (const sibling of phone.children) sibling.inert = true;
  phone.append(layer);
  layer.querySelector('input,select,[data-action="close"]').focus();
  layer.addEventListener('click', event => { if (event.target === layer) closeSheet(); });
  layer.querySelector('form').addEventListener('submit', event => {
    event.preventDefault();
    if (!action) return;
    const data = Object.fromEntries(new FormData(event.currentTarget));
    if (Object.values(data).some(value => !value.trim())) {
      const empty = Array.from(event.currentTarget.querySelectorAll('input')).find(input => !input.value.trim());
      empty.setCustomValidity('Введите название без пустых пробелов.');
      empty.reportValidity();
      return;
    }
    closeSheet(false);
    action(data);
    host.querySelector('.phone-content').focus({ preventScroll: true });
  });
  for (const input of layer.querySelectorAll('input')) input.addEventListener('input', () => input.setCustomValidity(''));
}

function field(name, label, value = '') {
  return `<label class="form-field">${escape(label)}<input name="${name}" required maxlength="64" value="${escape(value)}"></label>`;
}

function termField(current = '') {
  const terms = ['Бессрочно', '7 дней', '30 дней', '90 дней'];
  return `<label class="form-field">Срок доступа<select name="term">${terms.map(term => `<option ${term === current ? 'selected' : ''}>${term}</option>`).join('')}</select></label>`;
}

function outcome(key, message, record = true) {
  const demo = demos[key];
  demo.flash = message;
  if (record) demo.history.unshift(message);
  render(key);
}

function runAction(key, action) {
  const demo = demos[key];
  const [type, arg, id] = action.split(':');
  const item = demo.vpn.find(entry => entry.id === (id || arg));
  if (type === 'tab') navigate(key, arg);
  else if (type === 'profile') navigate(key, 'devices', arg);
  else if (type === 'access') navigate(key, 'access');
  else if (type === 'filter') { demo.filter = arg; render(key); gallery.querySelector(`[data-key="${key}"] [data-action="${action}"]`).focus(); }
  else if (type === 'close') closeSheet();
  else if (type === 'notice') { demo.notices[arg] = !demo.notices[arg]; render(key); gallery.querySelector(`[data-key="${key}"] [data-action="${action}"]`).focus(); }
  else if (type === 'refresh') {
    demo.checkTime = new Date().toLocaleTimeString('ru', { hour: '2-digit', minute: '2-digit' });
    outcome(key, 'Демонстрационная проверка обновлена', false);
  } else if (type === 'create') {
    sheet(key, 'Новое устройство', 'Укажите владельца, устройство и срок доступа.', field('owner', 'Владелец') + field('name', 'Устройство') + termField('30 дней'), data => {
      const device = { ...data, id: `new-${demo.next++}`, owner: data.owner.trim(), name: data.name.trim(), state: 'active', ago: 'Нет данных', rx: '0', tx: '0', color: 0, created: true };
      demo.vpn.unshift(device);
      navigate(key, 'devices', device.id);
      outcome(key, `Создан профиль «${device.name}»`);
    }, 'Выдать доступ');
  } else if (type === 'confirm' && item && item.state !== 'revoked') {
    const choices = { pause: ['Приостановить доступ?', 'Приостановить', 'paused'], resume: ['Возобновить доступ?', 'Возобновить', 'active'], revoke: ['Отозвать доступ?', 'Отозвать', 'revoked'] };
    const [question, label, state] = choices[arg];
    const message = arg === 'revoke' ? `Устройство «${item.name}» потеряет доступ. Для повторного подключения понадобится новый профиль.` : `Действие применяется к устройству «${item.name}».`;
    sheet(key, question, message, '', () => {
      item.state = state;
      if (state === 'revoked') item.term = 'Отозван';
      outcome(key, `${item.name} · ${stateLabels[state]}`);
    }, label, arg === 'revoke');
  } else if (type === 'label' && item) {
    sheet(key, 'Изменить подпись', 'Название поможет найти устройство в списке.', field('name', 'Устройство', item.name), data => {
      item.name = data.name.trim();
      outcome(key, `Название сохранено: «${item.name}»`);
    }, 'Сохранить');
  } else if (type === 'term' && item) {
    sheet(key, 'Срок доступа', item.name, termField(item.term), data => {
      item.term = data.term;
      outcome(key, `${item.name} · срок ${item.term.toLocaleLowerCase('ru')}`);
    }, 'Сохранить');
  } else if (type === 'export' && item) {
    sheet(key, 'Конфигурация .conf', item.created ? 'В макете клиентский файл не содержит ключей.' : 'Для старого профиля клиентский файл не сохранён. Создайте новый профиль, если нужно выдать конфигурацию.', '');
  }
}

for (const [key, concept] of Object.entries(concepts)) {
  const entry = document.createElement('section');
  entry.className = `sample ${key}`;
  entry.dataset.key = key;
  entry.setAttribute('aria-label', `Вариант ${concept.letter}, ${concept.name}`);
  entry.innerHTML = `<div class="caption"><span class="letter">${concept.letter}</span><div><strong>${concept.name}</strong><small>${concept.description}</small></div></div>
    <div class="phone">
      <div class="statusbar" aria-hidden="true"><span>09:41</span><span class="sys"><i class="signal"></i><i class="battery"></i></span></div>
      <header class="appbar"><strong class="app-name">${brand}Guild VPN</strong>
        <button type="button" class="compact" aria-label="Доступ и уведомления" data-action="access">Доступ</button></header>
      <div class="phone-content" tabindex="-1"></div>
      <nav class="nav" aria-label="Разделы приложения">${Object.entries(views).map(([id, title]) =>
        `<button type="button" data-action="tab:${id}">${icon(icons[id])}${title}</button>`).join('')}</nav>
      <div class="gesture" aria-hidden="true"></div>
    </div>`;
  gallery.append(entry);
  render(key);
}

gallery.addEventListener('click', event => {
  const button = event.target.closest('button[data-action]');
  if (button) runAction(button.closest('[data-key]').dataset.key, button.dataset.action);
});

gallery.addEventListener('input', event => {
  if (!event.target.classList.contains('search')) return;
  const host = event.target.closest('[data-key]');
  const demo = demos[host.dataset.key];
  demo.query = event.target.value;
  host.querySelector('[data-results]').innerHTML = deviceList(demo);
});

function selectView(choice, updateUrl = true) {
  closeSheet();
  if (!Object.hasOwn(concepts, choice)) choice = 'all';
  gallery.classList.toggle('single', choice !== 'all');
  for (const sample of gallery.children) sample.hidden = choice !== 'all' && sample.dataset.key !== choice;
  for (const button of document.querySelectorAll('[data-selection]')) button.setAttribute('aria-pressed', String(button.dataset.selection === choice));
  if (updateUrl) {
    const url = new URL(location.href);
    url.searchParams.set('variant', choice);
    try { history.replaceState(null, '', url); } catch { /* Local browsers can restrict changing file URLs. */ }
  }
}

document.querySelector('.tabs').addEventListener('click', event => {
  const button = event.target.closest('[data-selection]');
  if (button) selectView(button.dataset.selection);
});

document.getElementById('reset').addEventListener('click', () => {
  closeSheet();
  for (const key of Object.keys(concepts)) {
    demos[key] = demoState();
    navigate(key, 'overview');
  }
});

document.addEventListener('keydown', event => {
  if (modal) {
    if (event.key === 'Escape') { event.preventDefault(); closeSheet(); }
    if (event.key === 'Tab') {
      const focusable = [...modal.host.querySelectorAll('.sheet button,.sheet input,.sheet select')];
      const first = focusable[0];
      const last = focusable.at(-1);
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    }
    return;
  }
  if (['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement.tagName) || event.altKey || event.ctrlKey || event.metaKey) return;
  const choice = { '0': 'all', '1': 'a', '2': 'b', '3': 'c' }[event.key];
  if (choice) selectView(choice);
});

selectView(new URLSearchParams(location.search).get('variant') || (innerWidth <= 850 ? 'a' : 'all'), false);
