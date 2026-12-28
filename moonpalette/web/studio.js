'use strict';
const $ = (id) => document.getElementById(id);
const icons = {
  sidebar: 'M3 4h18v16H3zM14 4v16m3.5-12v8',
  tray: 'M3 4h18v16H3zM3 14h18M7 17h1m3 0h2m3 0h1',
  down: 'M6 9l6 6 6-6',
  hist: 'M2 20h20M4 17v-6m4 6V7m4 10V3m4 14V9m4 8v-4',
  sort: 'M7 21V3L3 7m4-4 4 4m6-4v18l-4-4m4 4 4-4',
  rows: 'M3 4h18v6H3ZM3 14h18v6H3Z',
  grid: 'M3 4h7v6H3zm11 0h7v6h-7zM3 14h7v6H3zm11 0h7v6h-7z',
  left90: 'M3 3v6h6M3 9a9 9 0 1 1 .5 7',
  right90: 'M21 3v6h-6M21 9a9 9 0 1 0-.5 7',
  flipX: 'M12 2v3m0 5v4m0 5v3M8 5 2 18h6ZM16 5l6 13h-6Z',
  flipY: 'M2 12h3m5 0h4m5 0h3M5 8 18 2v6ZM5 16l13 6v-6Z',
  grip: 'M9 5h.8m4.5 0h.8M9 12h.8m4.5 0h.8M9 19h.8m4.5 0h.8',
  enlarge: 'M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7',
  shrink: 'M20 10h-6V4M14 10l7-7M4 14h6v6M10 14l-7 7',
  compare: 'M2 5h8v14H2zM14 5h8v14h-8z',
  stacked: 'M5 2h14v8H5zM5 14h14v8H5z',
  flag: 'M5 21V3c5-4 9 4 15 0v10c-6 4-10-4-15 0',
  expand: 'M4 10V4h6m4 0h6v6m0 4v6h-6m-4 0H4v-6',
  photos: 'M7 3h14v14H7zM3 7v14h14M7 15l6-6 4 4 2-2 2 2M17 7h.1',
  lab: 'M9 3h6m-5 0v7l-6 9q-.7 2 1 2h14q2 0 1-2l-6-9V3M8 14h8',
  bookmark: 'M6 3h12v18l-6-4-6 4Z',
  undo: 'M9 5L3 11l6 6M3 11h12a5 5 0 0 1 5 5v3',
  redo: 'M15 5l6 6-6 6m6-6H9a5 5 0 0 0-5 5v3',
  open: 'M3 18V5q0-1 1-1h5l2 3h8q2 0 2 2v1M3 19l3-8h16l-3 9H4q-1 0-1-1Z',
  up: 'M6 15l6-6 6 6',
  tune: 'M3 6h4m4 0h10M3 12h10m4 0h4M3 18h6m4 0h8M11 6a2 2 0 1 1-4 0 2 2 0 0 1 4 0ZM17 12a2 2 0 1 1-4 0 2 2 0 0 1 4 0ZM13 18a2 2 0 1 1-4 0 2 2 0 0 1 4 0Z',
  rotate:
    'M3 19h18M3 19 15 3M10.2 9.4A12 12 0 0 1 15 19M17.5 4.5a1.8 1.8 0 1 0 3.6 0 1.8 1.8 0 1 0-3.6 0Z',
  info: 'M22 12a10 10 0 1 0-20 0 10 10 0 0 0 20 0M12 11v6M12 7h.01',
  download: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  picture:
    'M4 3h16q1 0 1 1v16H3V4q0-1 1-1ZM3 17l6-6 4 4 3-3 5 5M17 8a1.5 1.5 0 1 0-3 0 1.5 1.5 0 0 0 3 0',
  split: 'M8 5H3v14h5M16 5h5v14h-5M12 2v20',
  arrows: 'M8 7l-5 5 5 5M16 7l5 5-5 5',
  minus: 'M5 12h14',
  plus: 'M5 12h14M12 5v14',
  fit: 'M2 8V4h5m10 0h5v4m0 8v4h-5m-10 0H2v-4M7 8h10v8H7z',
  reset: 'M3 5v6h6M3 11a9 9 0 1 1 2 7',
  layers: 'M2 8l10-5 10 5-10 5ZM2 12l10 5 10-5M2 16l10 5 10-5',

  clock: 'M22 12a10 10 0 1 0-20 0 10 10 0 0 0 20 0M12 6v6l4 2',
  external: 'M14 4h6v6M20 4l-9 9M10 5H4v15h15v-6',
  right: 'M9 6l6 6-6 6',
  close: 'M5 5l14 14M19 5 5 19',
  spark: 'M10 4Q11 12 19 13Q11 14 10 22Q9 14 1 13Q9 12 10 4ZM19 2v6M16 5h6',
  wand: 'M3 18 16 5l3 3L6 21ZM12 9l3 3M6 3v5M3.5 5.5h5M19 14v6M16 17h6',
};

const directions = {
  original: ['compass', '原始'],
  north: ['north', '北极朝上'],
  south: ['south', '南极朝上'],
  zenith: ['zenith', '天顶朝上'],
  celestial: ['celestial', '北天极朝上'],
};
const lunarPole =
  '<path d="M3.3 11a8.8 8.8 0 1 0 17.4 0"/><path d="M12 1 5 8.9 12 6.2 19 8.9Z" fill="currentColor" stroke="none"/>';
const directionGlyphs = {
  compass:
    '<circle cx="12" cy="12" r="9.6"/><path d="M12 5.56 14.4 12 12 18.44 9.6 12Z" stroke-width="1.5"/><path d="M12 5.56 14.4 12H9.6Z" fill="currentColor" stroke="none"/>',
  north: lunarPole + '<path d="M9.3 17.3V10l5.4 7.3V10" stroke-width="1.95"/>',
  south:
    lunarPole +
    '<path d="M14.5 10.8C13.2 9.5 9.45 9.65 9.45 11.75C9.45 14.25 14.55 13.05 14.55 15.55C14.55 17.65 10.8 17.8 9.4 16.4" stroke-width="1.95"/>',
  zenith:
    '<path d="M2 19h20M3 16a9.2 9.2 0 0 1 5-7.8M16 8.2a9.2 9.2 0 0 1 5 7.8M12 16V3m-3 3 3-3 3 3"/>',
  celestial:
    '<path d="M6.4 6.1a8.6 8.6 0 1 0 11.2 0M3.55 12.5c2.4 4.2 14.5 4.2 16.9 0M12 11V1.9m-3 3 3-3 3 3"/>',
};
function icon(name) {
  const shape = directionGlyphs[name] || '<path d="' + icons[name] + '"/>';
  return (
    '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' +
    shape +
    '</svg>'
  );
}
for (const e of document.querySelectorAll('[data-i]')) e.innerHTML = icon(e.dataset.i);
for (const b of document.querySelectorAll('button.icon')) b.setAttribute('aria-label', b.title);

let inputMode = 'auto',
  calibration = null,
  calName = '';
const postOnly = () => inputMode === 'post';
const methods = {
  lroc: 'LROC 地貌匹配',
  standard: '亮区统计标准化',
  landmarks: '共同地貌匹配',
  distribution: '整体分布匹配',
  post: '仅后期 · 跳过校色',
  unanchored: '局部 · 有限校正',
  transferred: '已复用整月参数',
};
let photos = [],
  index = 0,
  token = '',
  joint = null,
  referencePhoto = null,
  model = 'surface',
  look = 'neutral',
  invert = 'none',
  order = 'RGB';
const paletteNames = {
  neutral: '标准色',
  pearl: '低饱和',
  copper: '暖色增强',
  ocean: '冷色增强',
  mineral: '冷暖对比',
  jade: '青橙',
  iris: '紫金',
  amber: '琥珀',
  classic: '经典彩月',
};
const inversions = {
  none: '不反相',
  chroma: '色度反相',
  negative: '全图负片',
  negative_black: '黑底负片',
};
function validLook(value) {
  return (
    typeof value?.palette === 'string' &&
    Object.hasOwn(paletteNames, value.palette) &&
    typeof value.invert === 'string' &&
    Object.hasOwn(inversions, value.invert) &&
    ['RGB', 'RBG', 'GRB', 'GBR', 'BRG', 'BGR'].includes(value.order)
  );
}
const active = () => photos[index],
  multi = () => photos.length > 1,
  ready = () => !!token;
// Framing belongs to a photo. The only group-wide choice is bypassing calibration.
const isCrop = (photo = active()) => photo?.framing === 'partial';
const partial = () => !postOnly() && isCrop();
const discs = () => photos.filter((p) => !isCrop(p));
const canCombine = () => !postOnly() && discs().length >= 2;
const joined = (i = index) =>
  !!joint && (joint.indices ? joint.indices.includes(i) : !isCrop(photos[i]));
const frameName = (p) => (isCrop(p) ? '局部' : '整月');
const select = (id, field, value) => {
  for (const button of $(id).children)
    button.setAttribute('aria-pressed', button.dataset[field] === value);
};
const models = {
  surface: '基础彩月 · 0.12',
  mixture: '跨日期统一 · 0.16',
  contrast: '近色保护 · 0.17',
  robust: '稳健校正 · 0.11',
  directional: '方向保护 · 0.10',
  balanced: '分区保护 · 0.9',
  local: '局部保护 · 0.8',
  adaptive: '两阶段校正 · 0.7',
  protected: '区分度保护 · 0.6',
  single: '单图校色',
};
const purpose = {
  surface: '保留自然色差，适合继续手动调色。',
  mixture: '优先统一不同日期的月面色彩。',
  contrast: '优先保留相近月海之间的细微色差。',
};
const limbModes = {
  adaptive: '综合光学补偿与地形特征，平衡去色边和保留月面颜色',
  optical: '只补偿通道间的光学偏移，尽量保留细微色差',
  local: '使用内侧相近颜色修复残边，适合光学估计不足时',
};
const limbNames = { adaptive: '自适应保色', optical: '仅光学补偿', local: '仅邻色修复' };
const algorithmSelect = $('limbAlgorithm');
for (const [key, label] of Object.entries(limbNames)) {
  const item = new Option(label, key);
  item.title = limbModes[key];
  algorithmSelect.add(item);
}
const limbDefaults = { defringe: $('defringe').defaultChecked, limb_mode: 'adaptive' };
let limbMode = limbDefaults.limb_mode;
algorithmSelect.onchange = () => {
  limbMode = algorithmSelect.value;
  $('defringe').checked = true;
  edit();
};
const defaults = { moon_only: false, stretch: true, saturation: 6, strength: 1, sigma: 2.5 };
const sliders = ['saturation', 'strength', 'sigma'];
const timed = (mode) => ['zenith', 'celestial'].includes(mode);
const pressed = (id) => $(id).getAttribute('aria-pressed') === 'true';
const angleSlider = $('rotationSlider'),
  angleField = $('rotation');
let autoDirection = 'original';
const direction = () => ({
  orientation: autoDirection,
  rotation: angleSlider.valueAsNumber,
  flip_x: pressed('flipX'),
  flip_y: pressed('flipY'),
});
function setRotation(degrees, typing = false) {
  angleSlider.value = degrees;
  const angle = angleSlider.valueAsNumber;
  if (!typing) angleField.value = angle;
  angleSlider.style.setProperty('--pos', 50 + (angle / 720) * 100 + '%');
  const label = angle < 0 ? '逆时针' : angle > 0 ? '顺时针' : '';
  angleSlider.setAttribute('aria-valuetext', label + Math.abs(angle) + '°');
}
function setDirection({ orientation = 'original', rotation = 0, flip_x = false, flip_y = false } = {}) {
  autoDirection = orientation;
  setRotation(rotation);
  $('flipX').setAttribute('aria-pressed', flip_x);
  $('flipY').setAttribute('aria-pressed', flip_y);
}
function turnDescription(d) {
  return [d.rotation && d.rotation + '°', d.flip_x && '左右镜像', d.flip_y && '上下镜像']
    .filter(Boolean)
    .join(' · ');
}
function rotationLabel(t) {
  if (t.warning) return '自动定向已跳过';
  return (
    (t.auto_mirror ? '已纠正镜像 · ' : '') +
    (t.auto_clockwise < 0 ? '逆时针' : '顺时针') +
    Math.abs(t.auto_clockwise).toFixed(2) +
    '°'
  );
}
const compass = $('orientation');
const compassItems = Object.keys(directions);
function chooseDirection(mode) {
  if (mode === autoDirection && !angleSlider.valueAsNumber) return;
  if (ready() && photos.some((p) => needsTime(p, model, mode) && !p.time)) {
    observation(true, mode);
    return;
  }
  autoDirection = mode;
  setRotation(0);
  turnEdit();
}
for (const [mode, [symbol, label]] of Object.entries(directions)) {
  const button = document.createElement('button');
  button.dataset.orientation = mode;
  button.title = label;
  button.setAttribute('aria-label', label);
  button.setAttribute('role', 'radio');
  button.innerHTML = icon(symbol) + label;
  button.onclick = () => chooseDirection(mode);
  compass.append(button);
}
compass.onkeydown = (event) => {
  const keys = ['ArrowLeft', 'ArrowUp', 'ArrowRight', 'ArrowDown', 'Home', 'End'];
  if (!keys.includes(event.key)) return;
  event.preventDefault();
  const items = [...compass.children].filter((b) => !b.disabled);
  if (!items.length) return;
  const delta = keys.indexOf(event.key) < 2 ? -1 : 1;
  const next =
    event.key === 'Home'
      ? items[0]
      : event.key === 'End'
        ? items.at(-1)
        : items[(items.indexOf(event.target) + delta + items.length) % items.length];
  next.focus({ preventScroll: true });
  next.click();
};
function orientationControls(blocked) {
  const p = active();
  const unavailable = postOnly() || (!!calibration && !discs().length);
  compass.parentElement.hidden = unavailable;
  for (const button of compass.children) {
    const mode = button.dataset.orientation,
      current = mode === autoDirection;
    button.disabled = busy || unavailable || (timed(mode) && blocked);
    button.setAttribute('aria-checked', current);
    button.tabIndex = current ? 0 : -1;
  }
  compass.style.setProperty('--selected', compassItems.indexOf(autoDirection));
  for (const b of document.querySelectorAll(
    '#turn button,#manualRotation button,#manualRotation input',
  ))
    b.disabled = busy || !p;
  const d = direction(),
    manual = !!(d.rotation || d.flip_x || d.flip_y);
  const main = $('direction'),
    [symbol, label] = directions[autoDirection];
  const glyph = unavailable ? 'rotate' : symbol;
  if (main.firstElementChild.dataset.i !== glyph) {
    main.firstElementChild.dataset.i = glyph;
    main.firstElementChild.innerHTML = icon(glyph);
  }
  main.title = [unavailable ? '旋转角度' : label, turnDescription(d)].filter(Boolean).join(' · ');
  main.setAttribute('aria-label', '方向设置 · ' + main.title);
  main.classList.toggle('selected', autoDirection !== 'original' || manual);
}
function turnEdit(input) {
  if (!ready()) orientationControls(busy || updating || !!timer);
  edit(input);
  draw();
}
for (const id of ['flipX', 'flipY'])
  $(id).onclick = () => {
    $(id).setAttribute('aria-pressed', !pressed(id));
    turnEdit();
  };
// All manual angles are absolute relative to the input, including quarter turns.
function rotateOriginal(degrees, input) {
  autoDirection = 'original';
  setRotation(degrees, input === angleField);
  turnEdit(input);
}
function turnBy(angle) {
  const deg = (direction().rotation + angle) % 360;
  rotateOriginal(+deg.toFixed(8));
}
$('left90').onclick = () => turnBy(-90);
$('right90').onclick = () => turnBy(90);
angleSlider.oninput = () => {
  rotateOriginal(+angleSlider.valueAsNumber.toFixed(1), angleSlider);
};
angleSlider.ondblclick = () => rotateOriginal(0);
angleSlider.onkeydown = (e) => {
  const sign = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[e.key];
  if (!sign) return;
  e.preventDefault();
  rotateOriginal(+(angleSlider.valueAsNumber + sign * (e.shiftKey ? 1 : 0.1)).toFixed(8), angleSlider);
};
let initialAngle;
angleField.onfocus = () => {
  initialAngle = direction();
  angleField.select();
};
angleField.oninput = () => {
  if (angleField.value === '' || !angleField.validity.valid) return;
  rotateOriginal(angleField.valueAsNumber, angleField);
};
angleField.onblur = () => {
  if (!angleField.validity.valid) {
    notify('旋转角度须在 −360° 到 360° 之间');
    setDirection(initialAngle);
    turnEdit();
  }
  angleField.value = angleSlider.value;
};
angleField.onkeydown = (e) => {
  if (e.key !== 'Enter' && e.key !== 'Escape') return;
  e.preventDefault();
  e.stopPropagation();
  if (e.key === 'Escape') {
    setDirection(initialAngle);
    turnEdit();
  }
  angleField.blur();
};
$('turnReset').onclick = () => {
  setDirection();
  turnEdit();
};

let lunarOnly = false, sigmaBase = defaults.sigma;
const renderControls = () => ({
  palette: look,
  limb_mode: limbMode,
  defringe: !postOnly() && $('defringe').checked,
  invert,
  order,
  moon_only: lunarOnly,
  stretch: $('stretch').checked,
  saturation: +$('saturation').value,
  strength: $('strength').value / 100,
  sigma: sigmaBase,
  auto_sigma: $('autoSigma').checked,
});
const appearance = () => ({
  ...direction(),
  ...renderControls(),
  // The request format is shared with the specialist pages. The studio resolves
  // the effective settings per file on the server and returns them in each report.
  mode: postOnly() ? 'post' : calibration || !discs().length ? 'partial' : 'full',
  calibration: postOnly() ? null : calibration,
  grade: post.value(),
});
const geo = (p) => ({
  when: p.time ? p.time + p.tz : '',
  lat: p.lat,
  lon: p.lon,
  ...(p.elevation ? { elevation: p.elevation } : {}),
});
const singleDisc = () => !!active() && !multi() && !postOnly() && !isCrop();
// Ordinary photos keep their synchronized controls. Individual lunar discs
// each own a look, including the paused grade and its undo/redo stacks.
const sharedLook = new Map();
function discBank(photo) {
  photo.discBanks ??= {};
  return (photo.discBanks[inputMode] ??= {});
}
function currentLook() {
  const look = discLook({ ...discAnalysis, ...active()?.setup?.settings, ...renderControls() });
  look.grade = post.value();
  return { look, history: post.snapshot() };
}
function saveTarget() {
  const p = active();
  if (p?.moon_index > 0) discBank(p)[p.moon_index] = currentLook();
  else sharedLook.set(inputMode, currentLook());
}
function restoreTarget() {
  const p = active();
  if (!p) return;
  if (!sharedLook.has(inputMode)) sharedLook.set(inputMode, currentLook());
  const common = sharedLook.get(inputMode);
  const state = p.moon_index > 0 ? discBank(p)[p.moon_index] ?? common : common;
  if (p.moon_index >= 0 && p.setup) {
    for (const key of Object.keys(discAnalysis)) p.setup.settings[key] = state.look[key];
  }
  restore(state.look);
  post.resume(state.history);
}
function discOptions() {
  if (!multi()) {
    const p = active();
    return p?.moon_index > 0 ? { moon_edits: inactiveDiscs(discBank(p), p.moon_index) } : {};
  }
  const edits = {};
  const common = sharedLook.get(inputMode)?.look;
  if (active()?.moon_index > 0 && common) {
    edits.shared = { ...common };
    for (const key of Object.keys(discAnalysis)) delete edits.shared[key];
  }
  photos.forEach((p, j) => {
    if (!(p.moon_index > 0)) return;
    const bank = discBank(p);
    // Live controls (including momentary previews) apply to the active ID.
    const look = j === index ? discLook(p.setup?.settings ?? {}) : bank[p.moon_index]?.look ?? common;
    edits[j] = { ...look, moon_edits: inactiveDiscs(bank, p.moon_index) };
  });
  return Object.keys(edits).length ? { disc_settings: edits } : {};
}
const options = () => ({
  ...appearance(),
  ...(active()?.reportOptions ?? {}),
  ...discOptions(),
  ...(!multi() && active()?.moon_index >= 0 ? { moon_index: active().moon_index } : {}),
  ...(!multi() && active() ? geo(active()) : {}),
  ...(singleDisc() ? active().setup?.settings : {}),
});
function labels() {
  for (const key of sliders) {
    const s = $(key);
    s.style.setProperty('--pos', (100 * s.value) / s.max + '%');
    const field = $(key + 'Out');
    if (document.activeElement !== field) field.value = s.value;
    s.setAttribute('aria-valuetext', s.value + field.parentElement.textContent.trim());
  }
  $('resetChannels').hidden = invert === 'none' && order === 'RGB';
}
function restore(values = postOnly() ? { ...defaults, stretch: false, saturation: 1 } : defaults) {
  if (values.orientation) setDirection(values);
  if (values.grade) post.restore(values.grade);
  if (values.order) order = values.order;
  if (values.invert) invert = values.invert;
  // Post-only requests bypass the limb correction without changing its controls.
  if (!postOnly()) {
    if (values.limb_mode)
      limbMode = Object.hasOwn(limbNames, values.limb_mode) ? values.limb_mode : limbDefaults.limb_mode;
    if ('defringe' in values) $('defringe').checked = values.defringe;
  }
  if (values.palette) look = values.palette;
  if ('moon_only' in values && !(values.moon_index >= 0)) lunarOnly = values.moon_only;
  $('moonOnly').checked = lunarOnly || active()?.moon_index >= 0;
  $('stretch').checked = values.stretch;
  $('autoSigma').checked = values.auto_sigma ?? true;
  sigmaBase = values.sigma;
  for (const key of sliders) $(key).value = values[key] * (key === 'strength' ? 100 : 1);
  labels();
}

// The canvas always compares one observation with its own calibrated result.
let view = 'after',
  split = 0.5,
  zoom = 1,
  previousFit = 0,
  dx = 0,
  dy = 0;
const stage = $('stage'),
  photo = $('photo'),
  divider = $('divider');
const picker = new DiscPicker(stage, selectMoon, draw);
function selectMoon(number) {
  const p = active();
  if (number === p?.moon_index || !p?.report?.detected_moons || !ready()) return;
  const previous = p.moon_index;
  return task(number ? '正在处理月盘 ' + number : '正在统一处理月盘', async () => {
    if (setupWindow.open) closeSetup();
    saveTarget();
    p.moon_index = number;
    restoreTarget();
    try {
      // Batch fits carry one independent target per file. Rebuild them
      // together so no other photograph inherits the selected ID.
      await render(multi(), changed);
      if (multi()) modeState.clear();
    } catch (error) {
      p.moon_index = previous;
      restoreTarget();
      throw error;
    }
  });
}
// Floating menus stay inside the current window, even with the inspector below the canvas.
let trigger;
function closePopup(focus = false) {
  if (!trigger) return;
  $(trigger.dataset.popup).hidden = true;
  trigger.setAttribute('aria-expanded', 'false');
  if (focus) trigger.focus({ preventScroll: true });
  trigger = null;
}
function placePopup() {
  if (!trigger) return;
  const menu = $(trigger.dataset.popup),
    r = trigger.getBoundingClientRect();
  const anchor = trigger.id === 'direction' ? $('turn').getBoundingClientRect() : r;
  const left =
    trigger.id === 'direction' ? anchor.left + anchor.width / 2 - menu.offsetWidth / 2 : r.left;
  const top =
    trigger.id === 'direction' || r.bottom + menu.offsetHeight + 10 > innerHeight
      ? r.top - menu.offsetHeight - 6
      : r.bottom + 6;
  menu.style.left = Math.max(6, Math.min(left, innerWidth - menu.offsetWidth - 6)) + 'px';
  menu.style.top = Math.max(6, Math.min(top, innerHeight - menu.offsetHeight - 6)) + 'px';
}
for (const button of document.querySelectorAll('[data-popup]')) {
  button.setAttribute('aria-expanded', 'false');
  button.setAttribute('aria-controls', button.dataset.popup);
  const menu = $(button.dataset.popup);
  new ResizeObserver(placePopup).observe(menu);
  button.onclick = () => {
    const active = trigger === button;
    closePopup();
    if (active) return;
    trigger = button;
    menu.hidden = false;
    button.setAttribute('aria-expanded', 'true');
    placePopup();
    const first = [...menu.querySelectorAll('button:enabled,select:enabled,input:enabled')].find(
      (item) => item.tabIndex >= 0 && !item.closest('[hidden]') && item.type !== 'file',
    );
    first?.focus({ preventScroll: true });
  };
  if (button.id !== 'direction')
    menu.addEventListener('click', (e) => {
      if (e.target.closest('button,a')) closePopup();
    });
}
function dismissOutside(e) {
  if (trigger?.id === 'direction' && $('turn').contains(e.target)) return;
  if (trigger && !trigger.contains(e.target) && !$(trigger.dataset.popup).contains(e.target))
    closePopup();
}
document.addEventListener('pointerdown', dismissOutside);
document.addEventListener('focusin', dismissOutside);
window.addEventListener('resize', placePopup);

// A single saved reading order becomes two independent stacks when space permits.
function arrangePanels() {
  const list = $('adjustments'),
    original = [...list.children],
    editButton = $('editPanels');
  const storageKey = 'moonpalette.inspector.v1';
  const originalSplit = original.findIndex((p) => p.id === 'mixerPanel');
  const dualTools = ['curvePanel', 'mixerPanel'];
  const defaultClosed = [...dualTools, 'wheelPanel', 'hslPanel', 'balancePanel'];
  const manualFolds = new Set();
  const columns = [0, 1].map(() => {
    const stack = document.createElement('div');
    stack.className = 'toolColumn';
    return stack;
  });
  const panels = () => [...list.querySelectorAll('section')];
  const visible = (box) => [...box.children].filter((p) => !p.hidden);
  let splitAt = originalSplit,
    wide = false,
    drag;
  function saveLayout() {
    const order = panels().map((p) => p.id);
    const collapsed = original
      .filter((p) => p.querySelector('.fold').getAttribute('aria-expanded') === 'false')
      .map((p) => p.id);
    try {
      localStorage.setItem(
        storageKey,
        JSON.stringify({ version: 2, order, collapsed, splitAt, manual: [...manualFolds] }),
      );
    } catch {
      /* Private browsing. */
    }
  }
  function layout(two, items = panels()) {
    if (drag) stop(false);
    wide = two;
    list.classList.toggle('twoColumns', wide);
    if (wide) {
      columns[0].replaceChildren(...items.slice(0, splitAt));
      columns[1].replaceChildren(...items.slice(splitAt));
      list.replaceChildren(...columns);
    } else list.replaceChildren(...items);
    for (const id of dualTools) if (!manualFolds.has(id)) fold($(id), !wide);
  }
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const animations = new WeakMap();
  function fold(panel, closed, animate = false) {
    const body = panel.lastElementChild,
      button = panel.querySelector('.fold');
    const viewport = panel.parentElement;
    const start = panel.getBoundingClientRect().height;
    const current = animations.get(body);
    if (current) {
      current.cancel();
      animations.delete(body);
      panel.classList.remove('folding');
    }
    body.inert = closed;
    button.setAttribute('aria-expanded', !closed);
    if (!closed) body.hidden = false;
    const end = closed
      ? panel.querySelector('h2').offsetHeight + 1
      : panel.getBoundingClientRect().height;
    if (!animate || motion.matches || start === end) {
      body.hidden = closed;
      return;
    }
    panel.classList.add('folding');
    // Clip the whole panel instead of rescaling the graph or its input fields.
    const transition = panel.animate([{ height: start + 'px' }, { height: end + 'px' }], {
      duration: 220,
      easing: 'cubic-bezier(.35,0,.24,1)',
      fill: 'both',
    });
    animations.set(body, transition);
    const done = () => {
      if (animations.get(body) !== transition) return;
      animations.delete(body);
      panel.classList.remove('folding');
      body.hidden = closed;
      transition.cancel();
    };
    transition.onfinish = transition.oncancel = done;
    if (!closed) {
      const room = viewport.getBoundingClientRect().bottom - panel.getBoundingClientRect().top;
      // Track the expanding bottom edge only if controls would otherwise end up clipped.
      if (room < end) {
        const top = viewport.scrollTop;
        const overflow = Math.max(0, Math.min(end, viewport.clientHeight) - room);
        const reveal = () => {
          if (animations.get(body) !== transition) return;
          viewport.scrollTop = top + overflow * (transition.effect.getComputedTiming().progress ?? 0);
          requestAnimationFrame(reveal);
        };
        requestAnimationFrame(reveal);
      }
    }
  }
  function restoreLayout({
    version,
    order = [],
    collapsed = defaultClosed,
    splitAt: saved,
    manual,
  } = {}) {
    manualFolds.clear();
    for (const id of manual || dualTools.filter((id) => !collapsed.includes(id))) manualFolds.add(id);
    const extra = defaultClosed.filter((id) => !order.includes(id) && !dualTools.includes(id));
    collapsed = [...collapsed, ...extra];
    const known = new Map(original.map((panel) => [panel.id, panel]));
    if (!version) {
      // Only migrate known factory orders. Later manual moves can match a
      // previous default and must survive the next launch.
      if (Number.isInteger(saved) && order.slice(0, saved).includes('histogram')) saved--;
      const prior = order.filter((id) => id !== 'histogram').join();
      const base = 'sourcePanel,effects,edgePanel,colorPanel,tonePanel,curvePanel,mixerPanel';
      if (
        prior === 'sourcePanel,effects,colorPanel,edgePanel,tonePanel,curvePanel,mixerPanel' &&
        !Number.isInteger(saved)
      )
        order = [];
      if (prior === base || prior === base + ',wheelPanel,hslPanel,balancePanel')
        order = original.map((panel) => panel.id);
      if (order.join() === original.map((panel) => panel.id).join() && saved === originalSplit - 1)
        saved = originalSplit;
    }
    const items = [...new Set([...order, ...known.keys()])]
      .filter((id) => known.has(id))
      .map((id) => known.get(id));
    splitAt = Number.isInteger(saved) && saved > 0 && saved < items.length ? saved : originalSplit;
    layout(wide, items);
    for (const panel of original)
      if (!dualTools.includes(panel.id) || manualFolds.has(panel.id))
        fold(panel, collapsed.includes(panel.id));
    list.scrollTop = 0;
    for (const column of columns) column.scrollTop = 0;
  }
  function editing(on) {
    if (drag) stop(false);
    editButton.setAttribute('aria-pressed', on);
    editButton.title = on ? '完成排序' : '编辑工具顺序';
    editButton.setAttribute('aria-label', editButton.title);
    for (const handle of list.querySelectorAll('.grip')) handle.hidden = !on;
  }
  editButton.onclick = () => editing(!pressed('editPanels'));
  $('resetLayout').onclick = () => {
    editing(false);
    setHistogram('auto');
    panes.reset();
    restoreLayout();
    saveLayout();
  };
  function mark() {
    const { panel, x, y, line, label } = drag;
    const box = list.getBoundingClientRect();
    const velocity = Math.max(
      -14,
      Math.min(14, Math.min(0, y - box.top - 32) + Math.max(0, y - box.bottom + 32)),
    );
    const target = wide ? columns[+(x >= columns[1].getBoundingClientRect().left)] : list;
    if (velocity) target.scrollTop += velocity;
    const bounds = target.getBoundingClientRect(),
      rest = visible(target).filter((p) => p !== panel);
    drag.target = target;
    drag.before = rest.find((p) => {
      const r = p.getBoundingClientRect();
      return y < r.top + r.height / 2;
    });
    const edge =
      drag.before?.getBoundingClientRect().top ??
      rest.at(-1)?.getBoundingClientRect().bottom ??
      box.top;
    line.style.left = bounds.left + 'px';
    line.style.width = bounds.width + 'px';
    line.style.top = Math.max(box.top, Math.min(box.bottom - 2, edge)) + 'px';
    label.style.left = bounds.left + 12 + 'px';
    label.style.top = Math.max(box.top, Math.min(box.bottom - 28, y - 14)) + 'px';
    drag.raf = requestAnimationFrame(mark);
  }
  function move(panel, target, before, handle) {
    if (target !== panel.parentNode && visible(panel.parentNode).length < 2) return;
    target.insertBefore(panel, before || null);
    if (wide) splitAt = columns[0].children.length;
    handle.focus({ preventScroll: true });
    handle.scrollIntoView({ block: 'nearest' });
    saveLayout();
  }
  function stop(commit) {
    if (!drag) return;
    const { panel, before, target, handle, line, label, raf } = drag;
    drag = null;
    cancelAnimationFrame(raf);
    panel.classList.remove('moving');
    line.remove();
    label.remove();
    if (commit) move(panel, target, before, handle);
  }
  for (const panel of original) {
    const title = panel.querySelector('.fold');
    title.onclick = () => {
      if (dualTools.includes(panel.id)) manualFolds.add(panel.id);
      fold(panel, title.getAttribute('aria-expanded') === 'true', true);
      saveLayout();
    };
    const handle = document.createElement('button');
    handle.className = 'grip icon';
    handle.hidden = true;
    handle.title = '拖动或按 ↑ ↓ 排序，双列时可按 ← → 换列';
    handle.setAttribute('aria-label', '移动' + title.textContent.trim());
    handle.setAttribute('aria-keyshortcuts', 'ArrowUp ArrowDown ArrowLeft ArrowRight');
    handle.innerHTML = icon('grip');
    title.parentNode.append(handle);
    handle.onkeydown = (event) => {
      const dx = { ArrowLeft: -1, ArrowRight: 1 }[event.key],
        dy = { ArrowUp: -1, ArrowDown: 1 }[event.key];
      if (!dy && !(dx && wide)) return;
      event.preventDefault();
      const parent = panel.parentNode,
        items = visible(parent),
        i = items.indexOf(panel);
      if (dx) {
        const target = columns[columns.indexOf(parent) + dx];
        if (target) move(panel, target, visible(target)[i], handle);
      } else if (items[i + dy])
        move(panel, parent, dy < 0 ? items[i - 1] : items[i + 1].nextSibling, handle);
    };
    handle.onpointerdown = (event) => {
      if (!event.isPrimary || event.button !== 0 || drag) return;
      handle.setPointerCapture(event.pointerId);
      const line = document.createElement('div'),
        label = document.createElement('div');
      line.className = 'insertion';
      label.className = 'movingTitle';
      label.textContent = title.textContent.trim();
      document.body.append(line, label);
      panel.classList.add('moving');
      const x = event.clientX,
        y = event.clientY;
      drag = { panel, handle, line, label, x, y, startX: x, startY: y };
      mark();
    };
    handle.onpointermove = (event) => {
      if (drag?.handle !== handle) return;
      drag.x = event.clientX;
      drag.y = event.clientY;
    };
    handle.onpointerup = (event) => {
      if (drag?.handle !== handle) return;
      handle.onpointermove(event);
      cancelAnimationFrame(drag.raf);
      mark();
      stop(Math.hypot(drag.x - drag.startX, drag.y - drag.startY) > 4);
    };
    handle.onlostpointercapture = handle.onpointercancel = () => {
      if (drag?.handle === handle) stop(false);
    };
  }
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape' || !pressed('editPanels') || dialog.open || trigger) return;
    if (drag) stop(false);
    else editing(false);
    event.preventDefault();
  });
  try {
    restoreLayout(JSON.parse(localStorage.getItem(storageKey)) || {});
  } catch {
    restoreLayout();
  }
  return {
    resize: (two) => {
      if (wide !== two) layout(two);
    },
  };
}

// Pane geometry is independent of both the current image and its processing state.
function setupPanes() {
  const storageKey = 'moonpalette.panes.v1';
  const main = document.querySelector('main');
  const inspector = $('inspector');
  const handle = $('inspectorResize');
  const tray = $('tray');
  const stacked = matchMedia('(max-width: 680px)');
  let prefs = {},
    drag = null;
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey));
    if (saved && typeof saved === 'object') prefs = saved;
  } catch {
    /* Use the default layout if local storage is unavailable. */
  }
  function save() {
    try {
      localStorage.setItem(storageKey, JSON.stringify(prefs));
    } catch {
      /* The layout still works for this window. */
    }
  }
  function describe(button, shown, name) {
    button.setAttribute('aria-expanded', shown);
    button.title = (shown ? '收起' : '展开') + name;
    button.setAttribute('aria-label', button.title);
  }
  function showInspector(show) {
    inspector.hidden = !show;
    describe($('toggleInspector'), show, '调整栏');
  }
  function showTray(show) {
    const toggle = $('toggleTray');
    toggle.hidden = !active();
    tray.hidden = !show || !active();
    describe(toggle, !tray.hidden, '照片栏');
    // Only the add action moves. The two information buttons stay together.
    if (tray.hidden && active()) {
      $('addSlot').append($('add'));
    } else {
      tray.insertBefore($('add'), tray.querySelector('.photoStatus'));
    }
    $('info').hidden = !active();
    if (!tray.hidden) revealPhoto();
  }
  $('toggleTray').onclick = () => showTray(tray.hidden);
  $('toggleInspector').onclick = () => {
    showInspector(inspector.hidden);
    prefs.hidden = inspector.hidden;
    save();
  };

  const dimension = () => (stacked.matches ? 'height' : 'width');
  const coordinate = (e) => (stacked.matches ? e.clientY : e.clientX);
  let min, max, normal, size;
  function setSize(value) {
    size = Math.round(Math.min(max, Math.max(min, value)));
    main.style.setProperty('--inspector-size', size + 'px');
    stacks.resize(!stacked.matches && size >= 560);
    handle.setAttribute('aria-valuenow', size);
    handle.setAttribute(
      'aria-valuetext',
      size + ' 像素' + (!stacked.matches && size >= 560 ? ' · 双列' : ''),
    );
  }
  function measure() {
    const vertical = !stacked.matches;
    const span = vertical ? main.clientWidth : main.clientHeight;
    min = vertical ? 260 : Math.min(140, Math.floor(span * 0.3));
    max = Math.max(
      min,
      vertical ? Math.min(860, span - 360) : span - Math.min(260, Math.round(span * 0.52)),
    );
    normal = vertical ? Math.min(318, Math.max(282, span * 0.3)) : span * (span <= 530 ? 0.3 : 0.42);
    handle.setAttribute('aria-orientation', vertical ? 'vertical' : 'horizontal');
    handle.setAttribute('aria-label', vertical ? '调整栏宽度' : '调整栏高度');
    handle.title = (vertical ? '拖宽至 560 像素自动分为两列' : '拖动调整高度') + '，双击恢复默认';
    handle.setAttribute('aria-valuemin', min);
    handle.setAttribute('aria-valuemax', max);
    const preferred = prefs[dimension()];
    // Clamp for this window only. Restore the preferred size when room becomes available.
    setSize(Number.isFinite(preferred) ? preferred : normal);
  }
  function commit() {
    prefs[dimension()] = size;
    save();
  }
  function finish(apply) {
    if (!drag) return;
    const { id, start } = drag;
    drag = null;
    main.classList.remove('resizing');
    if (handle.hasPointerCapture(id)) handle.releasePointerCapture(id);
    if (apply && size !== start) commit();
    else setSize(start);
  }
  handle.onpointerdown = (e) => {
    if (drag || e.button !== 0 || !e.isPrimary) return;
    drag = { id: e.pointerId, origin: coordinate(e), start: size };
    handle.setPointerCapture(e.pointerId);
    main.classList.add('resizing');
  };
  handle.onpointermove = (e) => {
    if (drag?.id === e.pointerId) setSize(drag.start + drag.origin - coordinate(e));
  };
  handle.onpointerup = (e) => {
    if (drag?.id === e.pointerId) finish(true);
  };
  handle.onpointercancel = handle.onlostpointercapture = () => finish(false);
  window.addEventListener('blur', () => finish(false));
  window.addEventListener('resize', () => {
    finish(false);
    measure();
  });
  function resetSize() {
    delete prefs[dimension()];
    measure();
    save();
  }
  handle.ondblclick = resetSize;
  handle.onkeydown = (e) => {
    if (e.key === 'Escape' && drag) {
      e.preventDefault();
      finish(false);
      return;
    }
    if (e.key === 'Enter') return resetSize();
    const keys = stacked.matches ? ['ArrowUp', 'ArrowDown'] : ['ArrowLeft', 'ArrowRight'];
    const step = e.shiftKey ? 32 : 8;
    const target = { [keys[0]]: size + step, [keys[1]]: size - step, Home: min, End: max }[e.key];
    if (!Number.isFinite(target)) return;
    e.preventDefault();
    setSize(target);
    commit();
  };
  function restore() {
    measure();
    showInspector(!prefs.hidden);
    showTray(multi());
  }
  restore();
  return {
    showTray,
    reset() {
      prefs = {};
      restore();
      save();
    },
  };
}
const expandPreview = $('expandPreview');
const expanded = () => expandPreview.getAttribute('aria-expanded') === 'true';
function resizePreview(wide) {
  closePopup();
  expandPreview.setAttribute('aria-expanded', wide);
  expandPreview.setAttribute('aria-label', wide ? '收起预览' : '展开预览');
  expandPreview.title = wide ? '收起预览 (Esc)' : '展开预览';
  expandPreview.querySelector('i').innerHTML = icon(wide ? 'shrink' : 'enlarge');
  document.body.classList.toggle('preview-wide', wide);
  draw();
}
expandPreview.onclick = () => resizePreview(!expanded());
document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing || dialog.open) return;
  if (trigger) closePopup(true);
  else if (setupWindow.open) closeSetup();
  else if (expanded()) {
    resizePreview(false);
    expandPreview.focus({ preventScroll: true });
  }
});
function frameSize() {
  const w = stage.clientWidth,
    h = stage.clientHeight;
  const pair = ['pair', 'stacked'].includes(view) && !!active()?.after;
  const vertical = pair && view === 'stacked';
  return { w, h, pair, vertical, width: pair && !vertical ? w / 2 : w, height: vertical ? h / 2 : h };
}
function fitScale({ width, height }, image) {
  return 0.98 * Math.min(width / image.width, height / image.height);
}
// During a drag, rotate the last decoded frame while the precise render is pending.
// Measure the target bounds on the original preview, without the previous black corners.
function rotationPreview({ before, original = before, report }) {
  const settings = report?.settings;
  const manual = angleSlider.valueAsNumber;
  if (
    !settings ||
    autoDirection !== 'original' ||
    (settings.orientation === 'original' && settings.rotation === manual)
  )
    return { bounds: before, radians: 0 };
  // Undo the old sky rotation (and its possible mirror) during a drag, even
  // before the backend has rendered the new orientation.
  const t = report.orientation;
  const unrotate = (t.auto_clockwise + settings.rotation) * (t.auto_mirror ? 1 : -1);
  const radians =
    (((manual + unrotate) * Math.PI) / 180) * (settings.flip_x !== settings.flip_y ? -1 : 1);
  const angle = (manual * Math.PI) / 180;
  const c = Math.abs(Math.cos(angle)),
    s = Math.abs(Math.sin(angle));
  return {
    bounds: {
      width: Math.ceil(original.width * c + original.height * s - 1e-9),
      height: Math.ceil(original.width * s + original.height * c - 1e-9),
    },
    radians,
    reflect: t.auto_mirror,
  };
}
let painting = false;
function draw() {
  if (painting) return;
  painting = true;
  requestAnimationFrame(() => {
    painting = false;
    paint();
  });
}
function paint(wheelPreview) {
  picker.panels = [];
  if (!active()) return;
  const { before } = active();
  const after = wheelPreview || active().after;
  const dims = frameSize(),
    { w, h, width, height, pair, vertical } = dims;
  if (!w || !h) return;
  const dpr = window.devicePixelRatio || 1;
  if (photo.width !== Math.round(w * dpr)) photo.width = Math.round(w * dpr);
  if (photo.height !== Math.round(h * dpr)) photo.height = Math.round(h * dpr);
  const ctx = photo.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  const { bounds, radians, reflect } = rotationPreview(active());
  const base = fitScale(dims, bounds);
  // Keep the same lunar feature centered as the canvas or comparison panels resize.
  if (previousFit && previousFit !== base) {
    dx *= base / previousFit;
    dy *= base / previousFit;
  }
  previousFit = base;
  const scale = zoom * base;
  const iw = before.width * scale,
    ih = before.height * scale;
  const maxX = (bounds.width * scale) / 2,
    maxY = (bounds.height * scale) / 2;
  dx = Math.max(-maxX, Math.min(maxX, dx));
  dy = Math.max(-maxY, Math.min(maxY, dy));
  function panel(img, x, y, clip = 0) {
    ctx.save();
    ctx.beginPath();
    ctx.rect(x + clip, y, width - clip, height);
    ctx.clip();
    ctx.translate(x + width / 2 + dx, y + height / 2 + dy);
    if (radians) ctx.rotate(radians);
    if (reflect) ctx.scale(-1, 1);
    ctx.drawImage(img, -iw / 2, -ih / 2, iw, ih);
    picker.draw(ctx, [-iw / 2, -ih / 2, iw, ih], x + clip, y, x + width, y + height);
    ctx.restore();
  }
  if (!after || view !== 'after') panel(before, 0, 0);
  if (pair) {
    panel(after, w - width, h - height);
    ctx.fillStyle = '#414141';
    if (vertical) ctx.fillRect(0, height, w, 1);
    else ctx.fillRect(width, 0, 1, h);
  } else if (after && view !== 'before') panel(after, 0, 0, view === 'split' ? w * split : 0);
  $('percent').textContent = Math.round(100 * scale) + '%';
  divider.style.left = 100 * split + '%';
  divider.setAttribute('aria-valuenow', Math.round(100 * split));
  divider.hidden = view !== 'split';
  $('compare').hidden = !pair && view !== 'split';
  $('compare').classList.toggle('stacked', vertical);
  updateViews();
}
function fit() {
  zoom = 1;
  previousFit = 0;
  dx = dy = 0;
  draw();
}
function scaleBy(factor, x = 0, y = 0) {
  const z = Math.min(16, Math.max(0.35, zoom * factor));
  dx = x + ((dx - x) * z) / zoom;
  dy = y + ((dy - y) * z) / zoom;
  zoom = z;
  draw();
}
$('fit').onclick = fit;
$('minus').onclick = () => scaleBy(0.8);
$('plus').onclick = () => scaleBy(1.25);
$('percent').onclick = () => {
  const before = active()?.before;
  if (before) {
    dx = dy = 0;
    scaleBy(1 / (zoom * fitScale(frameSize(), before)));
  }
};
let lastSingle = 'after';
function updateViews() {
  const comparing = ['split', 'pair', 'stacked'].includes(view);
  if (!comparing) lastSingle = view;
  const currentCompare = comparing ? view : 'split';
  const single = $('singleView'),
    compare = $('compareView');
  const label = {
    after: '效果',
    before: '原图',
    split: '滑动对比',
    pair: '左右对比',
    stacked: '上下对比',
  };
  function describe(button, active, key, next) {
    button.dataset.view = key;
    button.setAttribute('aria-pressed', active);
    button.title = (active ? '当前为' + label[key] + '，点击切换到' : '查看') + label[next];
    button.setAttribute('aria-label', button.title);
  }
  describe(
    single,
    !comparing,
    lastSingle,
    comparing ? lastSingle : view === 'before' ? 'after' : 'before',
  );
  if (compare.dataset.view !== currentCompare)
    compare.innerHTML = icon(currentCompare === 'pair' ? 'compare' : currentCompare);
  describe(compare, comparing, currentCompare, nextCompare());
}
$('singleView').onclick = () => {
  view = view === 'before' ? 'after' : view === 'after' ? 'before' : lastSingle;
  updateViews();
  draw();
};
function nextCompare() {
  return { split: 'pair', pair: 'stacked', stacked: lastSingle }[view] || 'split';
}
$('compareView').onclick = () => {
  view = nextCompare();
  if (view === 'split') split = 0.5;
  updateViews();
  draw();
};
function zoomAt(factor, clientX, clientY, other) {
  const r = stage.getBoundingClientRect();
  const { width, height, pair, vertical } = frameSize();
  function anchor(a, b, origin, span, divided) {
    const local = (v) => v - origin - span / 2 - (divided && v >= origin + span ? span : 0);
    if (!other) return local(a);
    // Two fingers along the divider should zoom both views about their shared center.
    if (divided && Math.abs(a - origin - span) < 1 && Math.abs(b - origin - span) < 1) return 0;
    return (local(a) + local(b)) / 2;
  }
  scaleBy(
    factor,
    anchor(clientX, other?.x, r.left, width, pair && !vertical),
    anchor(clientY, other?.y, r.top, height, vertical),
  );
}
stage.onwheel = (e) => {
  e.preventDefault();
  zoomAt(Math.exp(-e.deltaY * 0.002), e.clientX, e.clientY);
};
divider.onkeydown = (e) => {
  if (['ArrowLeft', 'ArrowRight'].includes(e.key)) {
    split = Math.max(0.01, Math.min(0.99, split + (e.key === 'ArrowLeft' ? -0.02 : 0.02)));
    draw();
  }
};
const contacts = new Map();
stage.onpointerdown = (e) => {
  if (e.button !== 0 || e.target.closest('button') || contacts.size >= 2) return;
  stage.setPointerCapture(e.pointerId);
  contacts.set(e.pointerId, { x: e.clientX, y: e.clientY, divider: divider.contains(e.target) });
};
stage.onpointermove = (e) => {
  const p = contacts.get(e.pointerId);
  if (!p) return;
  if (contacts.size === 2) {
    const other = [...contacts.values()].find((point) => point !== p);
    const start = Math.hypot(p.x - other.x, p.y - other.y);
    const end = Math.hypot(e.clientX - other.x, e.clientY - other.y);
    if (start > 1 && end > 1) {
      // Pinch around the previous midpoint, then follow its movement.
      zoomAt(end / start, p.x, p.y, other);
      dx += (e.clientX - p.x) / 2;
      dy += (e.clientY - p.y) / 2;
    }
    p.divider = other.divider = false;
  } else if (p.divider) {
    const r = stage.getBoundingClientRect();
    split = Math.max(0.01, Math.min(0.99, (e.clientX - r.left) / r.width));
  } else {
    dx += e.clientX - p.x;
    dy += e.clientY - p.y;
  }
  p.x = e.clientX;
  p.y = e.clientY;
  draw();
};
stage.onlostpointercapture = (e) => contacts.delete(e.pointerId);
new ResizeObserver(draw).observe(stage);
stage.ondblclick = fit;
let busy = false,
  updating = false,
  timer,
  noticeTimer,
  changed = 0;
function notify(text, duration = 8500) {
  clearTimeout(noticeTimer);
  $('toast').textContent = text;
  $('toast').hidden = !text;
  if (text) noticeTimer = setTimeout(() => ($('toast').hidden = true), duration);
}
$('toast').onclick = () => notify('');
let feedbackTimer;
function downloaded(message) {
  const text = $('downloadStatus');
  clearTimeout(feedbackTimer);
  text.textContent = message;
  text.hidden = false;
  feedbackTimer = setTimeout(() => (text.hidden = true), 2300);
}
function controls() {
  post.controls(ready(), busy);
  const blocked = busy || updating || !!timer || post.auditioning();
  picker.sync(active()?.report, active()?.discMap, blocked);
  $('moonOnly').disabled = active()?.moon_index >= 0;
  $('moonOnly').checked = lunarOnly || active()?.moon_index >= 0;
  orientationControls(blocked);
  for (const b of document.querySelectorAll(
    '#import,#add,#addParent,#quick,#geo,#sourceDisc,#modes button,.thumb button',
  ))
    b.disabled = blocked || (!photos.length && !['import', 'add'].includes(b.id));
  $('edgePanel').hidden = postOnly();
  $('welcome').hidden = !!active() || busy;
  document.querySelector('.bar').hidden = !active();
  syncHistogram();
  if (setupWindow.open) {
    if (!singleDisc() || setupOwner !== active()) closeSetup();
    else $('applySetup').disabled = blocked;
  }
  select('inputMode', 'mode', inputMode);
  $('expandDeck').disabled = blocked || !ready();
  $('geo').hidden = !active() || postOnly() || (!!calibration && !discs().length);
  $('setupSingle').hidden = !singleDisc();
  $('setupSingle').disabled = blocked;
  const ref = singleDisc() && active().setup?.ref;
  $('referenceName').hidden = !ref;
  $('referenceName').textContent = ref ? '参考图 · ' + ref.name : '';
  for (const b of document.querySelectorAll('#inputMode button,#loadCal,#forgetCal,#saveCal'))
    b.disabled = blocked;
  $('saveCal').hidden =
    !singleDisc() || !ready() || active()?.report?.method !== 'lroc' || !active()?.report?.geodetic;
  $('strength').parentElement.hidden =
    $('sigma').parentElement.hidden =
    $('stretch').parentElement.hidden =
      postOnly();
  const smoothing = active()?.report?.smoothing;
  const auto = !postOnly() && !!smoothing && $('autoSigma').checked;
  $('autoSigma').parentElement.hidden = postOnly() || !smoothing;
  $('sigma').disabled = $('sigmaOut').disabled = auto;
  $('sigma').value = auto ? Math.min(12, sigmaBase * smoothing.scale).toFixed(1) : sigmaBase;
  $('sigmaHint').hidden = !auto;
  if (auto) $('sigmaHint').textContent =
    '月盘约 ' + Math.round(smoothing.diameter_px) + ' px · 高频补偿 ×' +
    smoothing.sharpening_gain.toFixed(2) + ' · 关闭自适应可手动调整';
  labels();
  $('export').disabled = blocked || !ready();
  $('info').disabled = !active() || blocked;
  $('checkEdge').disabled = $('resetChannels').disabled = blocked || !ready();
  $('compareMixers').disabled = blocked || !ready() || !$('gradeEnabled').checked;
  $('defringe').disabled = algorithmSelect.disabled = busy || !ready();
  algorithmSelect.value = limbMode;
  algorithmSelect.title = limbModes[limbMode];
  const optics = active()?.report?.optics;
  const edgeReport = active()?.report;
  const count = edgeReport?.selected_moons;
  const lunar = [];
  if (edgeReport?.monochrome) lunar.push('黑白素材');
  if (edgeReport?.eclipse) lunar.push(edgeReport.eclipse === 'blood' ? '疑似血月' : '疑似月偏食');
  if (edgeReport?.detected_moons && active()?.moon_index)
    lunar.push('当前月盘 ' + active().moon_index + ' · 已处理 ' + count + ' / ' + edgeReport.detected_moons);
  else if ($('moonOnly').checked && count != null)
    lunar.push(count ? '已识别 ' + count + ' 个月盘' : '无法确认月面，保留原图');
  $('moonStatus').hidden = !lunar.length;
  $('moonStatus').textContent = lunar.join(' · ');
  $('limbHint').textContent =
    edgeReport?.settings?.defringe && !edgeReport.limb_arc
      ? '未确认受光外月缘，本张已跳过修复。'
      : limbMode === 'optical' && optics && !optics.active
        ? '光学采样不足或未检出可靠差异，本张已跳过修复。'
        : '';
  $('limbHint').hidden = postOnly() || !$('defringe').checked || !$('limbHint').textContent;
  $('checkEdge').title = ready() ? '按原图分辨率对比修复前后，选择修复方式' : '校色后可对比';
  $('manual').disabled = $('reset').disabled = !ready() || busy;
  $('manualHint').hidden = ready() || busy || !active();
  $('sourcePanel').hidden = !active() || ![...$('sourcePanelBody').children].some((el) => !el.hidden);
  $('singleView').disabled = $('compareView').disabled = !ready();
}
function locationLabel({ lon, lat }) {
  return (
    Math.abs(lon).toFixed(2) +
    '°' +
    (lon < 0 ? 'W' : 'E') +
    '　' +
    Math.abs(lat).toFixed(2) +
    '°' +
    (lat < 0 ? 'S' : 'N')
  );
}
function position(pose, match) {
  const loc = pose?.location;
  $('position').hidden = !loc;
  if (!loc) return;
  const x = (loc.lon * Math.PI) / 180,
    y = (loc.lat * Math.PI) / 180;
  $('pin').style.left = 50 + 47.7 * Math.sin(x) * Math.cos(y) + '%';
  $('pin').style.top = 50 - 47.7 * Math.sin(y) + '%';
  $('coordinates').textContent = locationLabel(loc);
  if (match) {
    $('sourceLocation').textContent = '画面中心 · 整月定位';
    $('matchQuality').textContent = '左上角 ' + match.origin.join(', ') + ' px';
    return;
  }
  $('sourceLocation').textContent =
    (loc.center ? '画面中心' : '地标中心') +
    ' · ' +
    { matrix: '区域校色', offset: '区域偏色校正', none: '无色度信号' }[pose.color_solution];
  $('matchQuality').textContent =
    pose.inliers +
    ' 个地标 · ' +
    (pose.branch === 'patch'
      ? '纹理相关 ' + pose.fine_correlation.toFixed(2)
      : '残差 ' + pose.median_px.toFixed(2) + ' px');
}
function status() {
  const p = active();
  if (!p) return;
  post.image(p.after || p.before);
  for (const [i, t] of [...$('strip').children].entries()) {
    const pin = t.querySelector('.referencePin');
    if (!pin) continue;
    const chosen = joint?.reference === i;
    pin.hidden = postOnly() || !joint?.indices?.includes(i);
    pin.setAttribute('aria-pressed', chosen);
    pin.querySelector('span').textContent = chosen ? '参考图' : '设为参考图';
    pin.title = chosen ? '取消参考图，恢复共同求解' : '设为参考图 · 其他整月匹配这张照片的校色结果';
    pin.setAttribute('aria-label', (chosen ? '取消参考图 ' : '设为参考图 ') + photos[i].name);
    t.classList.toggle('pinned', chosen);
  }
  $('state').classList.toggle('done', ready());
  $('size').textContent =
    p.size.join('×') + ' · ' + { uint16: 16, uint8: 8, float32: 32 }[p.dtype] + ' bit';
  $('importVerb').textContent = p.sample ? '导入' : '更换';
  $('importTarget').textContent = multi() ? '整组' : '照片';
  $('import').title = p.sample ? '导入一张或多张照片' : '用新照片替换当前组并清空调整';
  $('add').hidden = !!p.sample;
  $('drop').textContent = p.sample ? '松开以导入照片' : '松开后选择追加照片或更换整组';
  const match = p.report?.source_match;
  const source = match && photos[match.index];
  position(p.report?.pose, match);
  const trust = p.report?.confidence;
  $('confidence').hidden = !partial() || !!calibration || !trust;
  if (trust) {
    for (const [id, level] of [
      ['locTrust', trust.location],
      ['colorTrust', trust.color],
    ]) {
      $(id).textContent = level;
      $(id).dataset.level = level;
    }
    $('trustReason').textContent = trust.reason;
  }
  $('sourceDisc').hidden = !source;
  $('sourceName').textContent = source?.name || '';
  $('sourceDisc').title = source ? '查看第 ' + (match.index + 1) + ' 张原片 · ' + source.name : '';
  $('calTools').hidden = !partial() || !!source;
  $('forgetCal').hidden = !calibration;
  $('calName').hidden = !calibration || !partial();
  $('calName').textContent = calName;
  const suggestParent = partial() && p.report?.method === 'unanchored' && !calibration;
  $('addParent').hidden = !suggestParent;
  $('calAction').textContent = calibration
    ? '更换整月参数'
    : suggestParent
      ? '载入参数'
      : '载入整月参数';
  $('loadCal').classList.toggle('sub', suggestParent);
  $('loadCal').classList.toggle('border', !suggestParent);
  updateAction();
  $('multi').hidden = !canCombine() || partial() || (!!joint && !joined());
  $('purpose').hidden = !ready();
  const count = joint?.indices?.length ?? (joint ? discs().length : 0);
  const reused = photos.filter((photo) => photo.report?.method === 'transferred').length;
  const independent = photos.length - count - reused;
  $('purpose').textContent =
    count === photos.length
      ? purpose[model]
      : [
          count ? count + ' 张整月联合校色' : '整月未能联合校色',
          reused && reused + ' 张局部复用参数',
          independent && independent + ' 张独立校色',
        ]
          .filter(Boolean)
          .join('，') + '。';
  select('modes', 'model', model);
  const reason =
    joined() && joint.applied !== joint.algorithm
      ? '整月照片已回退至' + models[joint.applied] + '。'
      : '';
  const warnings = p.report?.warnings || (p.warning ? [p.warning] : []);
  $('fallback').textContent = [...new Set([reason, ...warnings].filter(Boolean))].join(' ');
  $('fallback').hidden = !$('fallback').textContent;
  $('trustReason').hidden = suggestParent && !$('fallback').hidden;
  let state = busy ? '正在处理' : '原图 · 待处理';
  if (ready()) {
    if (joined()) state = models[joint.applied].split(' · ')[0];
    else if (source) state = '已复用第 ' + (match.index + 1) + ' 张整月参数';
    else if (p.report.method === 'transferred')
      state = p.report.crop_origin ? '整月参数 · 全局与空间' : '整月参数 · 仅全局';
    else if (partial())
      state =
        p.report.method === 'unanchored'
          ? methods.unanchored
          : discs().length
            ? '局部 · 独立校色'
            : '局部 · 自动定位';
    else if (postOnly() || p.setup?.ref) state = methods[p.report.method];
    else state = '已校色';
  }
  $('state').textContent = state;
  $('fileName').textContent = p.name;
  $('info').title = [p.name, $('size').textContent, state, '查看处理信息'].join(' · ');
  const linked = photos.filter((photo) => !(photo.moon_index > 0)).length;
  $('adjustScope').hidden = !ready() || (linked < 2 && !(p.moon_index > 0));
  $('adjustScope').textContent = p.moon_index > 0 ? '月盘 ' + p.moon_index : '同步 ' + linked + ' 张';
  $('manualHint').textContent = '校色后可调整，成片可选「仅后期」';
  controls();
  effects.sync();
  draw();
}
function needsTime(p, algorithm = model, orientation = autoDirection) {
  if (postOnly()) return false;
  if (timed(orientation) && !(isCrop(p) && calibration)) return true;
  return (
    algorithm !== 'surface' &&
    canCombine() &&
    !isCrop(p) &&
    (!joint?.indices || joined(photos.indexOf(p)))
  );
}
const missingTimes = (algorithm = model) => photos.some((p) => needsTime(p, algorithm) && !p.time);
for (const button of $('modes').children) button.title = purpose[button.dataset.model];
function updateAction() {
  $('geo').title = missingTimes()
    ? '观测信息设置 · 请填写拍摄时间与地点'
    : '观测信息设置 · 拍摄时间与地点（可选）';
  $('quick').hidden = ready() || busy;
  $('quick').textContent = missingTimes() ? '填写时间并校色' : postOnly() ? '进入后期调整' : '重试校色';
}
function caption(p) {
  if (p.sample) return p.time ? '实拍示例 · ' + p.time.slice(11, 16) : '实拍示例';
  if (p.report?.source_match) return '局部 · 来自第 ' + (p.report.source_match.index + 1) + ' 张';
  const kind = p.report && !postOnly() ? frameName(p) : '原片';
  return p.time
    ? kind + ' · ' + p.time.slice(11, 16)
    : kind + ' · ' + p.name.split('.').pop().toUpperCase();
}
$('sourceDisc').onclick = () => {
  const match = active()?.report?.source_match;
  if (match) $('strip').children[match.index].firstElementChild.click();
};
function thumbnail(canvas, img) {
  const scale = 104 / Math.max(img.width, img.height);
  const width = img.width * scale,
    height = img.height * scale;
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, 104, 104);
  ctx.drawImage(img, (104 - width) / 2, (104 - height) / 2, width, height);
}
function film() {
  $('strip').replaceChildren();
  photos.forEach((p, i) => {
    const t = document.createElement('div');
    t.className = 'thumb';
    t.innerHTML =
      '<button><canvas width="104" height="104"></canvas><span><b></b><small></small></span></button>';
    const button = t.firstChild;
    button.title = button.querySelector('b').textContent = p.name;
    button.setAttribute('aria-label', p.name);
    button.setAttribute('aria-pressed', i === index);
    thumbnail(button.querySelector('canvas'), p.after || p.before);
    button.querySelector('small').textContent = caption(p);
    button.onclick = () => {
      closePopup();
      const choosePhoto = () => {
        const separate = active()?.moon_index > 0 || p.moon_index > 0;
        if (separate) saveTarget();
        index = i;
        if (separate) restoreTarget();
        for (const [j, c] of [...$('strip').children].entries())
          c.firstChild.setAttribute('aria-pressed', j === index);
        status();
        revealPhoto();
        fit();
      };
      if (!ready() || !p.proxy) return choosePhoto();
      task('正在载入清晰预览', async () => {
        await render(false, changed, i);
        choosePhoto();
      });
    };
    if (multi()) {
      const pin = document.createElement('button');
      pin.className = 'referencePin';
      pin.hidden = true;
      pin.innerHTML = icon('flag') + '<span></span>';
      pin.onclick = () =>
        task('正在更新联合参考图', async () => {
          const selected = joint.reference === i ? -1 : i;
          await render(true, changed, index, selected);
          modeState.delete('auto');
        });
      t.append(pin);
      const remove = document.createElement('button');
      remove.className = 'remove';
      remove.title = '移除 ' + p.name;
      remove.setAttribute('aria-label', remove.title);
      remove.innerHTML = icon('close');
      remove.onclick = () => {
        saveTarget();
        photos.splice(i, 1);
        index = Math.min(index - (i < index ? 1 : 0), photos.length - 1);
        restoreTarget();
        if (!multi()) panes.showTray(false);
        invalidate(false);
        quick();
      };
      t.append(remove);
    }
    $('strip').append(t);
  });
  revealPhoto();
}
function revealPhoto() {
  const card = $('strip').children[index];
  if (card) card.scrollIntoView({ block: 'nearest', inline: 'nearest' });
}
new ResizeObserver(revealPhoto).observe($('strip'));
$('strip').onwheel = (e) => {
  const strip = $('strip');
  if (strip.scrollWidth <= strip.clientWidth || Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
  e.preventDefault();
  strip.scrollLeft += e.deltaY;
};
function invalidate(resetBasic = true) {
  modeState.clear();
  if (!photos.some(isCrop)) {
    calibration = null;
    calName = '';
  }
  if (postOnly() || (calibration && !discs().length)) autoDirection = 'original';
  token = '';
  framesCache.clear();
  joint = null;
  view = 'before';
  split = 0.5;
  for (const p of photos) {
    if (p.original) p.before = p.original;
    delete p.after;
    delete p.proxy;
    delete p.report;
  }
  if (!photos.includes(referencePhoto) || discs().length < 2) referencePhoto = null;
  if (!canCombine()) model = 'surface';
  if (resetBasic) restore();
  if (!sharedLook.has(inputMode)) sharedLook.set(inputMode, currentLook());
  film();
  status();
  fit();
}
async function task(text, fn) {
  if (busy || updating || timer) return;
  notify('');
  busy = true;
  controls();
  $('progress').textContent = text;
  $('busy').hidden = false;
  try {
    await fn();
  } catch (err) {
    notify(err.message);
  } finally {
    busy = false;
    $('busy').hidden = true;
    controls();
    if (active()) status();
  }
}
async function request(path, cfg = {}, body = null, rows) {
  const headers = { 'X-Token': token, 'X-Settings': JSON.stringify(cfg) };
  if (rows) headers['X-Observations'] = JSON.stringify(rows);
  const query = cfg.mode === 'post' ? 'studio=1&bypass=1' : 'studio=1';
  const res = await fetch('/' + path + (path.includes('?') ? '&' : '?') + query, {
    method: 'POST',
    headers,
    body,
  });
  if (!res.ok) throw Error((await res.json()).error || '处理失败，请重新导入照片');
  return res;
}
async function image(src) {
  const img = new Image();
  img.src = src;
  await img.decode();
  return img;
}
const local = { time: '', tz: '+08:00', lat: 31.23, lon: 121.47, elevation: 0 };
function resetPhotoGroup() {
  sharedLook.clear();
  setDirection();
  post.clear();
  look = 'neutral';
  invert = 'none';
  order = 'RGB';
  limbMode = limbDefaults.limb_mode;
  $('defringe').checked = limbDefaults.defringe;
  calibration = null;
  calName = '';
  model = 'surface';
}
function example() {
  return task('正在载入示例', async () => {
    const data = await (
      await request('demo', { ...defaults, ...limbDefaults, ...geo(demoCapture), palette: 'neutral' })
    ).json();
    const { size, dtype } = data.report;
    const [before, after] = await Promise.all([image(data.before), image(data.after)]);
    photos = [
      {
        ...demoCapture,
        name: '2026-11-24 · 实拍示例.png',
        sample: true,
        framing: 'full',
        before,
        after,
        size,
        dtype,
        report: data.report,
      },
    ];
    index = 0;
    view = 'after';
    inputMode = 'auto';
    resetPhotoGroup();
    token = data.token;
    joint = null;
    framesCache.clear();
    modeState.clear();
    restore();
    remember(frameKey(options()), [{ before: null, after, report: data.report }]);
    panes.showTray(false);
    film();
    fit();
  });
}
function openFiles(files, append, keepActive = false) {
  if (!files.length) return;
  return task('正在读取照片', async () => {
    const next = append && !active()?.sample ? [...photos] : [];
    const start = next.length;
    let postRequested = postOnly();
    if ([...next.map((p) => p.file), ...files].reduce((s, f) => s + f.size, 0) > 640 * 1024 ** 2)
      throw Error('照片合计超过 640 MiB，请分批导入');
    for (const file of files) {
      $('progress').textContent = '读取照片 ' + (next.length - start + 1) + ' / ' + files.length;
      const data = await (await request('inspect', {}, file)).json();
      if (!(await confirmEclipse(file, data))) return;
      const choice = await processingChoice(file, data, postRequested, start + files.length > 1);
      if (!choice) return;
      postRequested = choice.post;
      next.push({
        ...local,
        ...data,
        moon_index: choice.moon_index,
        ...(data.capture || captureTime(file.name, local.tz)),
        framing: data.framing ?? (data.suggest_partial ? 'partial' : 'full'),
        legacy: !data.framing,
        before: await image(data.before),
        file,
        name: file.name,
      });
    }
    if (!start) resetPhotoGroup();
    else saveTarget();
    if (postRequested && !postOnly()) useMode('post');
    photos = next;
    if (!keepActive) index = start;
    if (start) restoreTarget();
    closePopup();
    if (start < 2) panes.showTray(multi());
    invalidate(!start);
    if (!missingTimes()) {
      $('progress').textContent = processingLabel();
      await processPhotos();
    }
  });
}
function choose(append, keepActive = false) {
  $('files').value = '';
  $('files').onchange = () => openFiles([...$('files').files], append, keepActive);
  $('files').click();
}
$('startImport').onclick = $('import').onclick = () => choose(false);
$('sample').onclick = example;
$('add').onclick = () => choose(true);
$('addParent').onclick = () => choose(true, true);
window.ondragover = (e) => {
  e.preventDefault();
  if (e.dataTransfer.types.includes('Files') && !$('modal').open && !busy && !updating && !timer)
    $('drop').hidden = false;
};
window.ondragleave = (e) => {
  if (!e.relatedTarget) $('drop').hidden = true;
};
window.ondrop = (e) => {
  e.preventDefault();
  $('drop').hidden = true;
  const files = [...e.dataTransfer.files];
  if ($('modal').open || busy || updating || timer || !files.length) return;
  if (files.some((f) => /\.json$/i.test(f.name))) {
    if (files.length !== 1) return notify('请先打开原片，再单独拖入一份处理报告 JSON');
    return importReport(files[0]);
  }
  if (!active() || active().sample) return openFiles(files, false);
  modal('导入 ' + files.length + ' 张照片', '追加照片', () => openFiles(files, true));
  note('追加会保留当前 ' + photos.length + ' 张照片和调整。更换整组会清空当前编辑。');
  const replace = document.createElement('button');
  replace.type = 'button';
  replace.className = 'border';
  replace.textContent = '更换整组';
  replace.onclick = () => {
    dialog.close();
    openFiles(files, false);
  };
  details.append(replace);
};

// Keep a small, pixel-bounded history of fully decoded previews for A/B changes.
const framesCache = new Map();
function remember(key, frames) {
  const pixels = (items) =>
    items.reduce(
      (sum, { after, before, discMap }) =>
        sum + after.width * after.height + (before ? before.width * before.height : 0) +
        (discMap ? discMap.width * discMap.height : 0),
      0,
    );
  framesCache.delete(key);
  framesCache.set(key, frames);
  let size = 0;
  let count = 0;
  for (const [k, v] of [...framesCache].reverse()) {
    size += pixels(v);
    if (size > 12_500_000 || ++count > 12) framesCache.delete(k);
  }
}
function frameKey(cfg, chosen = index) {
  return JSON.stringify([token, chosen, cfg]);
}
async function render(first, revision, chosen = index, pin = null, restored = null) {
  const cfg = options();
  const drag = !first && post.wheelDrag();
  if (!first && post.auditioning()) cfg.grade = post.value(true);
  let path, body, rows;
  if (multi()) {
    path = 'joint/preview?film=1&index=' + chosen;
    if (pin !== null) {
      path = 'joint/reference?film=1&index=' + chosen + '&reference=' + pin;
    } else if (first) {
      if (!postOnly() && photos.some((p) => p.legacy) && photos.some(isCrop) && discs().length)
        throw Error('当前服务版本无法逐张识别混合取景，请重启 MoonPalette 后重新导入。');
      path = 'joint/fit?film=1&algorithm=' + (canCombine() ? model : 'surface') + '&index=' + chosen;
      body = new Blob(photos.map((p) => p.file));
      if (!postOnly() && referencePhoto) path += '&reference=' + photos.indexOf(referencePhoto);
      rows = photos.map((p) => ({ ...geo(p), size: p.file.size, moon_index: p.moon_index }));
    }
  } else {
    path = first ? (active().sample ? 'demo' : 'open') : 'preview';
    if (path === 'open') body = active().file;
    const ref = singleDisc() && active().setup?.ref;
    if (first && ref) {
      if (!ref.size || ref.size + (body?.size || 0) > 640 * 1024 ** 2)
        throw Error('请选择有效的参考图，原图与参考图合计不能超过 640 MiB');
      path += '?ref_size=' + ref.size;
      body = body ? new Blob([body, ref]) : ref;
    }
  }
  let frames = !first && framesCache.get(frameKey(cfg, chosen));
  if (!frames) {
    const data = restored ?? await (await request(path, cfg, body, rows)).json();
    if (!first && revision !== changed && !(drag && drag === post.wheelDrag())) return;
    frames = await Promise.all(
      (multi() ? data.photos : [data]).map(async (r) => ({
        after: await image(r.after),
        proxy: r.proxy,
        before: r.before ? await image(r.before) : null,
        discMap: r.disc_map ? await image(r.disc_map) : null,
        report: r.report,
      })),
    );
    if (!first && revision !== changed) {
      // Only show intermediate frames from this same uninterrupted drag.
      // The export, filmstrip and reports always use a completed revision.
      if (drag && drag === post.wheelDrag() && chosen === index) paint(frames[chosen].after);
      return;
    }
    if (restored) restoreEditors(data.restored, frames);
    if (postOnly() && frames.some((f) => f.report.method !== 'post'))
      throw Error('当前服务版本不支持免校色切换，请重新启动 MoonPalette。');
    if (first) framesCache.clear();
    token = data.token;
    joint = data.joint || null;
    if (!postOnly()) referencePhoto = photos[joint?.reference] || null;
  }
  photos.forEach((p, i) => {
    p.original ||= p.before;
    p.before = frames[i].before || p.original;
    p.proxy = frames[i].proxy;
    p.after = frames[i].after;
    p.report = frames[i].report;
    p.discMap = frames[i].discMap;
    if (first && !postOnly()) p.framing = p.report.settings.mode;
    const thumb = $('strip').children[i].firstElementChild;
    thumb.querySelector('small').textContent = caption(p);
    thumb.title = p.name + ' · ' + caption(p);
    thumbnail(thumb.querySelector('canvas'), p.after);
  });
  remember(frameKey(first ? options() : cfg, chosen), frames);
  if (((first && pin === null) || updating) && chosen === index && view === 'before') view = 'after';
}
function reportEditor(photo) {
  const states = { 0: sharedLook.get(inputMode), ...discBank(photo) };
  const editor = {};
  for (const [key, state] of Object.entries(states)) {
    if (!state) continue;
    const { data, enabled } = state.history;
    if (enabled && (+key > 0) === (photo.moon_index > 0)) continue;
    editor[key] = { look: { ...state.look, grade: data }, enabled };
  }
  return editor;
}

function restoreEditors(session, frames) {
  const rows = frames.map((f) => f.report.settings);
  const current = rows[index];
  inputMode = current.mode === 'post' ? 'post' : 'auto';
  model = session.algorithm;
  calibration = session.calibration;
  calName = calibration ? '处理报告' : '';
  modeState.clear();
  sharedLook.clear();
  post.clear();
  lunarOnly = rows.some((c) => c.moon_index < 0 && c.moon_only);
  const entry = ({ look, enabled }) => ({
    look: { ...look, grade: enabled ? look.grade : post.neutral() },
    history: { data: look.grade, undo: [], redo: [], enabled },
  });
  const shared = session.editors[rows.findIndex((c) => c.moon_index <= 0)]?.[0]
    ?? session.editors[0][0];
  if (shared) sharedLook.set(inputMode, entry(shared));
  else {
    restore({ ...defaults, ...limbDefaults, palette: 'neutral', order: 'RGB', invert: 'none',
      ...(postOnly() ? { stretch: false, saturation: 1 } : {}) });
    sharedLook.set(inputMode, currentLook());
  }
  photos.forEach((p, i) => {
    const c = rows[i];
    const tz = c.when.match(/[+-]\d\d:\d\d$/)?.[0];
    p.time = tz ? c.when.slice(0, -6) : c.when.replace(/Z$/, '');
    p.tz = tz ?? (c.when.endsWith('Z') ? '+00:00' : local.tz);
    Object.assign(p, { lat: c.lat, lon: c.lon, elevation: c.elevation,
      timeSource: '处理报告', moon_index: c.moon_index, discBanks: {} });
    for (const [id, state] of Object.entries(session.editors[i]))
      if (+id > 0) discBank(p)[id] = entry(state);
    const settings = pickControls(c, ['encoding', ...Object.keys(discAnalysis)]);
    if (!multi() && c.mode === 'full') {
      Object.assign(settings, pickControls(c, ['ref_encoding', 'ref_when', 'ref_lat', 'ref_lon', 'ref_crop']));
      p.setup = { ref: frames[i].report.reference_profile ? p.setup?.ref : null, settings };
    } else delete p.setup;
    p.reportOptions = multi() || c.mode !== 'full' ? settings : null;
  });
  setDirection(current);
  restoreTarget();
  view = 'after';
}

function importReport(file) {
  if (!ready()) return notify('请先打开处理报告对应的原片');
  if (file.size > 64 * 1024 ** 2) return notify('处理报告超过 64 MiB');
  closePopup();
  if (setupWindow.open) closeSetup();
  return task('正在核对原片并恢复处理报告', async () => {
    const path = multi() ? 'joint/restore?index=' + index : 'restore';
    const data = await (await request(path, {}, file)).json();
    await render(true, undefined, index, null, data);
    fit();
    notify(data.restored.message);
  });
}
$('loadReport').onclick = () => {
  closePopup();
  $('reportFile').value = '';
  $('reportFile').click();
};
$('reportFile').onchange = (e) => {
  if (e.target.files[0]) importReport(e.target.files[0]);
};

function processingLabel() {
  if (postOnly()) return '正在打开后期调整';
  return multi() ? '正在逐张识别取景并校色' : '正在识别月面并校色';
}
async function processPhotos() {
  await render(true);
}
function quick() {
  closePopup();
  if (missingTimes()) return observation(true);
  return task(processingLabel(), processPhotos);
}
$('quick').onclick = quick;
// The two modes share a photo group, manual direction and grade history. Retain
// calibration-specific settings and the selected look separately for each mode.
const modeState = new Map();
function modeSnapshot() {
  const values = appearance();
  delete values.grade;
  return { values, joint, model };
}
function useMode(next, saved) {
  inputMode = next;
  joint = saved?.joint ?? null;
  model = saved?.model ?? 'surface';
  const values = saved?.values ?? {
    ...defaults,
    ...(postOnly() ? { stretch: false, saturation: 1 } : {}),
    palette: 'neutral',
    invert: 'none',
    order: 'RGB',
  };
  const manual = direction();
  restore({
    ...values,
    ...manual,
    orientation: manual.rotation ? 'original' : (values.orientation ?? 'original'),
  });
  select('inputMode', 'mode', inputMode);
}
$('inputMode').onclick = (e) => {
  const next = e.target.closest('button')?.dataset.mode;
  if (!next || next === inputMode || busy || updating || timer) return;
  const previous = inputMode,
    snapshot = modeSnapshot();
  const perDisc = photos.some((p) => p.moon_index > 0);
  if (perDisc) saveTarget();
  if (ready()) modeState.set(previous, snapshot);
  const saved = modeState.get(next);
  useMode(next, saved);
  if (perDisc) {
    if (!sharedLook.has(inputMode)) post.clear();
    restoreTarget();
  }
  if (!active()) {
    controls();
    return;
  }
  // Only an import opened directly in post-only mode lacks a fitted model.
  const first = !ready() || (!postOnly() && !saved);
  if (first && missingTimes()) {
    invalidate(false);
    quick();
    return;
  }
  task(first ? processingLabel() : '正在切换预览', async () => {
    try {
      await render(first, changed);
    } catch (err) {
      useMode(previous, snapshot);
      if (perDisc) restoreTarget();
      modeState.delete(previous);
      throw err;
    }
  });
};
$('saveCal').onclick = () =>
  task('正在提取整月参数', async () => {
    const result = await request('calibration', options());
    save(await result.blob(), active().name.replace(/\.[^.]+$/, '') + '_disc.json');
  });
async function applyCalibration(next, name) {
  const previous = { calibration, calName, orientation: autoDirection };
  calibration = next;
  calName = name;
  if (next && !discs().length) autoDirection = 'original';
  try {
    await render(true);
    closePopup();
  } catch (error) {
    calibration = previous.calibration;
    calName = previous.calName;
    autoDirection = previous.orientation;
    throw error;
  }
}
$('forgetCal').onclick = () => task('正在自动定位并校色', () => applyCalibration(null, ''));
$('loadCal').onclick = () => $('calFile').click();
$('calFile').onchange = (e) => {
  const file = e.target.files[0];
  e.target.value = '';
  if (!file) return;
  task('正在检查整月参数', async () => {
    if (file.size > 65536) throw Error('请选择整月校色参数 JSON');
    const result = await request('validate-calibration', {}, file);
    $('progress').textContent = '正在应用整月参数';
    await applyCalibration(await result.json(), file.name);
  });
};
$('modes').onclick = (e) => {
  const choice = e.target.closest('button')?.dataset.model;
  if (!choice || choice === model) return;
  if (missingTimes(choice)) return observation(true, undefined, choice);
  const previous = model;
  model = choice;
  closePopup();
  task('正在更新整月联合校色', async () => {
    try {
      await render(true);
    } catch (error) {
      model = previous;
      throw error;
    }
  });
};
// Coalesce slider input. Never show or export an older response as a newer edit.
function edit(input) {
  if (input?.target === $('moonOnly')) lunarOnly = $('moonOnly').checked;
  if (input?.target === $('sigma') || input === $('sigmaOut')) sigmaBase = +$('sigma').value;
  labels();
  if (!ready()) {
    updateAction();
    return;
  }
  ++changed;
  if (post.wheelDrag()) {
    if (!updating && !timer) {
      timer = setTimeout(refresh, 16);
      controls();
    }
    return;
  }
  clearTimeout(timer);
  const continuous = input instanceof HTMLElement || input?.target?.type === 'range';
  const delay = continuous && !framesCache.has(frameKey(options())) ? 48 : 0;
  timer = setTimeout(refresh, delay);
  controls();
}
async function refresh() {
  timer = null;
  if (updating) return;
  updating = true;
  controls();
  const indicator = setTimeout(() => {
    if (post.wheelDrag()) return;
    $('progress').textContent = '正在更新预览';
    $('busy').hidden = false;
  }, 300);
  let revision;
  try {
    do {
      revision = changed;
      clearTimeout(timer);
      timer = null;
      try {
        await render(false, revision);
      } catch (e) {
        if (revision === changed) {
          restore(active().report.settings);
          notify(e.message);
        }
      }
    } while (revision !== changed);
  } finally {
    clearTimeout(indicator);
    $('busy').hidden = true;
    updating = false;
    status();
  }
}
for (const key of [...sliders, 'stretch', 'defringe', 'autoSigma', 'moonOnly']) $(key).oninput = edit;
for (const key of sliders) {
  const range = $(key),
    field = $(key + 'Out');
  let original;
  function change(value) {
    const old = range.value;
    range.value = value;
    if (old !== range.value) edit(field);
  }
  range.ondblclick = () => change(postOnly() && key === 'saturation' ? 1 : range.defaultValue);
  field.onfocus = () => {
    original = range.value;
    field.select();
  };
  field.oninput = () => {
    if (field.value !== '' && field.validity.valid) change(field.value);
  };
  field.onblur = () => {
    if (field.value !== '') change(field.value);
    field.value = range.value;
  };
  field.onkeydown = (event) => {
    if (!['Enter', 'Escape'].includes(event.key)) return;
    event.preventDefault();
    event.stopPropagation();
    if (event.key === 'Escape') field.value = original;
    field.blur();
  };
}
$('reset').onclick = () => {
  restore();
  edit();
};

const dialog = $('modal'),
  details = $('details');
function modal(title, action, fn) {
  closePopup();
  dialog.classList.remove('visual', 'gallery', 'edgeCompare', 'observer', 'exporting', 'looksDialog');
  $('restoreDraft').onclick = null;
  $('galleryStatus').textContent = '';
  $('confirm').disabled = false;
  $('title').textContent = title;
  details.replaceChildren();
  $('cancel').hidden = !fn;
  $('confirm').textContent = action;
  $('form').onsubmit = (e) => {
    e.preventDefault();
    if (fn && fn() === false) return;
    dialog.close();
  };
  dialog.showModal();
}
$('close').onclick = $('cancel').onclick = () => dialog.close();
function note(text) {
  const p = document.createElement('p');
  p.textContent = text;
  details.append(p);
}
function row(name, value) {
  const p = document.createElement('div');
  p.className = 'hintrow';
  p.textContent = name;
  const b = document.createElement('b');
  b.textContent = value;
  p.append(b);
  details.append(p);
}
function timezone(text) {
  const match = /^([+-]?)([0-9]{1,2})(?::([0-5][0-9]))?$/.exec(text.trim());
  if (!match || +match[2] > 23) return null;
  return (match[1] === '-' ? '-' : '+') + match[2].padStart(2, '0') + ':' + (match[3] || '00');
}
function observation(run, requested, algorithm = model) {
  const entries = run ? photos.filter((p) => needsTime(p, algorithm, requested)) : photos;
  modal('观测信息', '保存并校色', () => {
    let dirty = false;
    [...details.querySelectorAll('fieldset')].forEach((box, i) => {
      const photo = entries[i];
      const originalTime = photo.time;
      const originalZone = photo.tz;
      for (const input of box.querySelectorAll('input')) {
        let value = input.value;
        if (input.disabled) value = entries[0][input.name];
        else if (input.name === 'tz') value = timezone(value);
        else if (input.type === 'number') value = +value;
        else if (input.name === 'time' && value.length === 16) value += ':00';
        if (photo[input.name] !== value) dirty = true;
        photo[input.name] = value;
      }
      // Changing the site can change both displayed fields without changing
      // the WinJUPOS instant. Keep its origin for future zone changes.
      if (photo.timeSource && (photo.time !== originalTime || photo.tz !== originalZone)) {
        const sameInstant =
          photo.timeSource.includes('UTC') &&
          photo.time &&
          Date.parse(originalTime + originalZone) === Date.parse(photo.time + photo.tz);
        if (!sameInstant) delete photo.timeSource;
      }
    });
    if (!dirty && !requested && algorithm === model && ready()) return;
    model = algorithm;
    if (requested) {
      autoDirection = requested;
      setRotation(0);
    }
    invalidate(false);
    quick();
  });
  dialog.classList.add('observer');
  $('title').insertAdjacentHTML('beforeend', ' <small>Observer</small>');
  note(
    run
      ? entries.length < photos.length
        ? '仅填写参与处理的照片，使用拍摄地的当地时间。'
        : '请填写每张照片的当地拍摄时间。'
      : '日期时间可留空。默认地点为上海。',
  );
  if (entries.length > 1) {
    const shared = document.createElement('label');
    shared.className = 'sharedSite';
    shared.innerHTML = '<input type="checkbox" id="sameSite">共用首张照片的地点与时区';
    details.append(shared);
  }
  for (const p of entries) {
    const box = document.createElement('fieldset');
    box.innerHTML =
      '<b></b><label class="dateField"><span>日期时间 <small>Date and time</small></span><input type="datetime-local" name="time" min="2000-01-01T00:00" max="2050-12-31T23:59:59" step="1"></label>' +
      '<label class="tzField"><span>时区 <small>Time zone</small></span><span class="timeOffset">UTC<input name="tz" title="例如 +8 或 +05:30，用上下键调整小时" required>h</span></label>' +
      '<button class="border now" type="button" title="填入所选时区的当前时间">此刻</button>' +
      '<label><span>纬度 °<em>N</em> <small>Latitude</small></span><input type="number" name="lat" title="正数北纬，负数南纬" required min="-90" max="90" step="any"></label>' +
      '<label><span>经度 °<em>E</em> <small>Longitude</small></span><input type="number" name="lon" title="正数东经，负数西经" required min="-180" max="180" step="any"></label>' +
      '<label><span>海拔 m <small>Elevation</small></span><input type="number" name="elevation" title="观测点海拔，单位为米" required min="-500" max="10000" step="any"></label>';
    box.firstChild.textContent = p.name;
    if (p.timeSource) {
      const label = document.createElement('small');
      label.className = 'captureSource';
      label.textContent = '来自 ' + p.timeSource;
      box.firstChild.append(label);
      box.addEventListener('input', (e) => {
        if (e.target.name === 'time' || (e.target.name === 'tz' && !p.timeSource.includes('UTC')))
          label.remove();
      });
    }
    const field = (k) => box.querySelector('[name="' + k + '"]');
    for (const input of box.querySelectorAll('input')) input.value = p[input.name];
    for (const k of ['lat', 'lon']) {
      const input = field(k);
      input.oninput = () => {
        input.closest('label').querySelector('em').textContent = (k === 'lat' ? 'NS' : 'EW')[
          +(+input.value < 0)
        ];
      };
      input.oninput();
    }
    const tz = field('tz');
    if (tz.value.endsWith(':00')) tz.value = tz.value.slice(0, 1) + Number(tz.value.slice(1, 3));
    tz.oninput = () =>
      tz.setCustomValidity(timezone(tz.value) ? '' : '请填写 UTC 偏移，例如 +8 或 +05:30');
    tz.onkeydown = (e) => {
      if (!['ArrowUp', 'ArrowDown'].includes(e.key)) return;
      e.preventDefault();
      const v = timezone(tz.value) || '+00:00';
      const n = Math.max(-23, Math.min(23, Number(v.slice(0, 3)) + (e.key === 'ArrowUp' ? 1 : -1)));
      tz.value = (n < 0 ? '-' : '+') + Math.abs(n) + (v.endsWith(':00') ? '' : v.slice(3));
      tz.dispatchEvent(new Event('input', { bubbles: true }));
    };
    // A UTC timestamp denotes an instant. If the site is shared, display
    // this instant in the first photo's offset before submitting the form.
    const time = field('time');
    const utcInstant = p.timeSource?.includes('UTC') ? Date.parse(p.time + p.tz) : null;
    let manual = false;
    time.addEventListener('input', () => {
      manual = true;
    });
    function showInstant() {
      if (utcInstant == null || manual) return;
      const v = timezone(tz.disabled ? details.querySelector('[name=tz]').value : tz.value);
      if (!v) return;
      const minutes = (v[0] === '-' ? -1 : 1) * (Number(v.slice(1, 3)) * 60 + Number(v.slice(4)));
      time.value = new Date(utcInstant + minutes * 60000).toISOString().slice(0, 19);
    }
    tz.addEventListener('input', showInstant);
    if (p !== entries[0]) details.querySelector('[name=tz]').addEventListener('input', showInstant);
    box.addEventListener('sitechange', showInstant);
    box.querySelector('.now').onclick = () => {
      const offset = tz.disabled ? details.querySelector('[name=tz]') : tz;
      if (!offset.reportValidity()) return;
      const v = timezone(offset.value);
      const minutes = (v[0] === '-' ? -1 : 1) * (Number(v.slice(1, 3)) * 60 + Number(v.slice(4)));
      field('time').value = new Date(Date.now() + minutes * 60000).toISOString().slice(0, 19);
      manual = true;
      box.querySelector('.captureSource')?.remove();
    };
    field('time').required = needsTime(p, algorithm, requested);
    details.append(box);
  }
  if (entries.length > 1) {
    const same = $('sameSite');
    same.checked = entries.every((p) =>
      ['tz', 'lat', 'lon', 'elevation'].every((key) => p[key] === entries[0][key]),
    );
    function syncSite() {
      for (const box of [...details.querySelectorAll('fieldset')].slice(1)) {
        box.classList.toggle('shared', same.checked);
        for (const input of box.querySelectorAll('input:not([name=time])')) {
          input.disabled = input.closest('label').hidden = same.checked;
        }
        box.dispatchEvent(new Event('sitechange'));
      }
    }
    same.onchange = syncSite;
    syncSite();
  }
  if (run) {
    const skip = document.createElement('button');
    skip.type = 'button';
    skip.className = 'border';
    const resetSky = timed(requested || autoDirection);
    skip.textContent = resetSky ? '时间未知，保留原方向并基础校色' : '时间未知，使用基础彩月';
    skip.onclick = () => {
      for (const el of details.querySelectorAll('[name=time]')) el.required = false;
      if (!$('form').reportValidity()) return;
      algorithm = 'surface';
      requested = null;
      if (resetSky) autoDirection = 'original';
      $('form').requestSubmit();
    };
    details.append(skip);
  }
}
$('geo').onclick = () => observation(missingTimes());
// The floating calibration form has its own draft and leaves the photo usable.
const setupWindow = $('setupWindow'),
  setupTitle = $('setupTitle');
let setupOwner, setupDrag;
function placeSetup(left = setupWindow.offsetLeft, top = setupWindow.offsetTop) {
  if (!setupWindow.open) return;
  setupWindow.style.left = Math.max(6, Math.min(left, innerWidth - setupWindow.offsetWidth - 6)) + 'px';
  setupWindow.style.top = Math.max(6, Math.min(top, innerHeight - setupWindow.offsetHeight - 6)) + 'px';
}
new ResizeObserver(() => placeSetup()).observe(setupWindow);
window.addEventListener('resize', () => placeSetup());
setupTitle.onpointerdown = (e) => {
  if (e.target.closest('button') || e.button !== 0 || !e.isPrimary) return;
  setupDrag = { x: e.clientX - setupWindow.offsetLeft, y: e.clientY - setupWindow.offsetTop };
  setupTitle.setPointerCapture(e.pointerId);
};
setupTitle.onpointermove = (e) => {
  if (setupDrag && setupTitle.hasPointerCapture(e.pointerId))
    placeSetup(e.clientX - setupDrag.x, e.clientY - setupDrag.y);
};
setupTitle.onlostpointercapture = () => {
  setupDrag = null;
};
function closeSetup() {
  setupWindow.close();
  setupOwner = null;
  $('setupForm').onsubmit = null;
  $('setupDetails').replaceChildren();
  $('setupSingle').setAttribute('aria-expanded', false);
}
$('closeSetup').onclick = $('cancelSetup').onclick = closeSetup;
$('setupSingle').onclick = () => {
  if (setupWindow.open) return closeSetup();
  closePopup();
  setupOwner = active();
  const details = $('setupDetails');
  $('applySetup').disabled = false;
  const p = active();
  let ref = p.setup?.ref;
  const saved = p.setup?.settings || {};
  $('setupForm').onsubmit = (e) => {
    e.preventDefault();
    if ($('applySetup').disabled || p !== active() || !singleDisc()) return;
    const settings = {};
    for (const el of fields) {
      if (el.matches(':disabled') || ['time', 'tz'].includes(el.name)) continue;
      settings[el.name] =
        el.type === 'checkbox' ? el.checked : el.type === 'number' ? el.valueAsNumber : el.value;
    }
    if (ref && field('time').value) settings.ref_when = field('time').value + field('tz').value;
    closeSetup();
    task(ref ? '正在匹配参考图' : '正在应用校准设置', async () => {
      const previous = p.setup;
      p.setup = { ref, settings };
      try {
        await render(true);
      } catch (error) {
        p.setup = previous;
        throw error;
      }
    });
  };
  details.append($('singleOptions').content.cloneNode(true));

  const fields = details.querySelectorAll('[name]');
  const field = (name) => details.querySelector('[name="' + name + '"]');
  for (const el of fields) {
    if (!(el.name in saved)) continue;
    if (el.type === 'checkbox') el.checked = saved[el.name];
    else el.value = saved[el.name];
  }
  if (saved.ref_when) {
    field('time').value = saved.ref_when.slice(0, -6);
    field('tz').value = saved.ref_when.slice(-6);
  }
  function showReference() {
    $('refOpen').textContent = ref ? '更换参考图' : '选择参考图';
    $('refDescription').textContent = ref
      ? ref.name
      : '优先匹配共同地貌，特征不足时按整体色彩分布匹配。';
    $('refDescription').title = ref ? ref.name : '';
    $('refOptions').hidden = $('refOptions').disabled = $('refRemove').hidden = !ref;
    field('use_anchor').disabled = field('use_anchor').parentElement.hidden = !!ref;
    field('gradient').disabled = !!ref;
  }
  $('refOpen').onclick = () => $('refFile').click();
  $('refFile').onchange = async () => {
    if ($('refFile').files.length) {
      const file = $('refFile').files[0];
      $('applySetup').disabled = true;
      let found;
      try {
        found = await fileCapture(file, local.tz);
      } catch (error) {
        if (fields[0].isConnected) {
          $('applySetup').disabled = false;
          $('refFile').value = '';
          notify(error.message);
        }
        return;
      }
      if (!fields[0].isConnected || file !== $('refFile').files[0]) return;
      $('applySetup').disabled = false;
      ref = file;
      field('time').value = found?.time || '';
      field('tz').value = found?.tz || local.tz;
      field('ref_lat').value = found?.lat ?? local.lat;
      field('ref_lon').value = found?.lon ?? local.lon;
      showReference();
    }
  };
  $('refRemove').onclick = () => {
    ref = null;
    $('applySetup').disabled = false;
    $('refFile').value = '';
    showReference();
  };
  $('resetSingle').onclick = () => {
    $('setupForm').reset();
    $('refRemove').click();
  };
  showReference();
  $('setupSingle').setAttribute('aria-expanded', true);
  setupWindow.show();
  const anchor = $('setupSingle').getBoundingClientRect();
  placeSetup(anchor.left + anchor.width / 2 - setupWindow.offsetWidth / 2, anchor.bottom + 10);
};
$('info').onclick = () => {
  modal('照片与处理信息', '关闭');
  const p = active(),
    r = p.report;
  row('照片', p.name);
  if (singleDisc() && p.setup?.ref) row('参考图', p.setup.ref.name);
  row('原始尺寸', $('size').textContent);
  if (r) {
    row('输出尺寸', r.orientation.output_size.join(' × '));
    row(
      '自动定向',
      directions[r.settings.orientation][1] +
        (r.settings.orientation === 'original' ? '' : ' · ' + rotationLabel(r.orientation)),
    );
    row('手动角度与镜像', turnDescription(r.settings) || '无');
  }
  row('输入配置', (r?.input_profile || p.profile).icc);
  row('解析曲线', (r?.input_profile || p.profile).applied);
  row('拍摄时间', geo(p).when || '未填写');
  if (p.timeSource) row('时间来源', p.timeSource);
  if (p.time) row('观测地点', locationLabel(p) + ' · ' + p.elevation + ' m');
  if (!r) return;
  if (r.monochrome) row('原片颜色', '黑白素材');
  if (r.detected_moons) row('选中月盘', p.moon_index ? '月盘 ' + p.moon_index : '全部统一处理');
  if (!postOnly() && r.settings.mode !== 'partial')
    row('色度平滑', r.chroma_sigma_px.toFixed(2) + ' px · ' +
      (r.smoothing && r.settings.auto_sigma ? '自适应' : '固定'));
  if (r.protected_footer_rows) row('自动遮罩', '已保护底部水印（' + r.protected_footer_rows + ' 行）');
  if (!postOnly()) row('自动识别', frameName(p));
  if (joined()) {
    row('选择的模式', models[joint.algorithm]);
    row('联合参考图', photos[joint.reference]?.name || '自动 · 共同求解');
    row('实际采用', models[joint.applied]);
    row('共同位置', joint.common + ' 个');
  } else row('校色方式', methods[r.method] || r.method);
  if (r.method === 'transferred') {
    if (r.source_match) {
      const { index, origin, joint } = r.source_match;
      row('来源整月', '第 ' + (index + 1) + ' 张 · ' + photos[index].name);
      row('复用参数', joint ? '联合校色结果' : '单张校色结果');
      row('裁片左上角', origin.join(', ') + ' px');
    } else row('整月参数', calName);
    row('校正范围', r.crop_origin ? '全局和空间校正' : '仅全局校正');
  }
  row(
    '月面定位',
    r.source_match
      ? '由来源整月映射'
      : r.pose
        ? r.pose.origin === 'ephemeris'
          ? '离线星历'
          : '地貌估计'
        : '未定位',
  );
  if (r.confidence) {
    row('定位可信度', r.confidence.location);
    row('校色可信度', r.confidence.color);
    note(r.confidence.reason + ' 评级依据地标覆盖、纹理和拟合残差，仅供判断参考。');
  }
  if (r.source_match && r.pose?.location) {
    row('画面中心', locationLabel(r.pose.location));
  } else if (r.pose?.location) {
    row(r.pose.location.center ? '画面中心' : '地标中心', locationLabel(r.pose.location));
    row(
      '定位方式',
      {
        direct: '常规地标',
        sparse: '多尺度地标与纹理核验',
        dense: '加密地标与纹理核验',
        fine: '高分辨率地标与纹理核验',
        patch: '地标对与整块纹理核验',
      }[r.pose.branch] || '地貌估计',
    );
    if (r.pose.fine_correlation != null) row('细节相关系数', r.pose.fine_correlation.toFixed(3));
    if (r.pose.branch === 'patch')
      note('地标较少，位置主要由区域纹理确认。地标残差不能代表绝对定位精度。');
    if (r.pose.limb_weighted) row('月缘校色', '按投影面积加权');
    if (r.pose.km_per_pixel) {
      row(
        '局部色差保护',
        !r.settings.auto_sigma || r.chroma_sigma_px <= 0.1 || !r.settings.strength
          ? '已关闭'
          : r.detail_cap > 0
            ? '补偿上限 ' + (100 * r.detail_cap).toFixed(1) + '%'
            : '未额外补偿',
      );
      row('月面投影采样', r.pose.km_per_pixel.toFixed(3) + ' km/px');
      if (r.settings.stretch) {
        row('拉伸基准', r.pose.exposure ? '地貌估计与局部峰值' : '局部峰值');
        row('局部峰值 / 采用值', r.peak.toFixed(3) + ' / ' + r.stretch_peak.toFixed(3));
      }
    }
    if (r.chroma_sigma_px != null)
      row(
        r.settings.auto_sigma && r.chroma_sigma_px > 0 ? '保边平滑基准' : '固定色彩平滑',
        r.chroma_sigma_px.toFixed(2) + ' px',
      );
    row('有效地标', r.pose.inliers + ' 个' + (r.pose.mirrored ? ' · 镜像' : ''));
    row('重投影残差中位数', r.pose.median_px.toFixed(2) + ' px');
    row('纹理相关系数', r.pose.texture_correlation.toFixed(3));
    row(
      '区域校色',
      { matrix: '色度矩阵', offset: '受限增益与偏色校正', none: '无色度信号' }[r.pose.color_solution],
    );
  }
  row('明度拉伸', r.settings.stretch ? '系数 ' + r.tone_gain.toFixed(3) : '关闭');
  row(
    '月缘色边修复',
    r.settings.defringe && r.settings.mode !== 'post'
      ? !r.limb_arc
        ? '未确认受光外月缘，已跳过'
        : r.settings.limb_mode === 'optical' && !r.optics?.active
          ? '光学证据不足，已跳过'
          : limbModes[r.settings.limb_mode] + ' · 最宽 ' + r.limb_width_px.toFixed(1) + ' px'
      : '关闭',
  );
  if (r.limb_arc)
    row(
      '外月缘识别',
      { disc: '完整轮廓', registered: '定位月盘与受光弧线', arc: '实拍弧线拟合' }[r.limb_arc.source],
    );
  if (r.limb_reference)
    row(
      '坑壁保色',
      r.limb_reference === 'svs_polar'
        ? '实拍为主，极区可参考 Clementine，低中纬可参考 NASA SVS'
        : r.limb_reference === 'svs_local'
          ? '实拍为主，南北纬 68° 以内可参考 NASA SVS 局部色差'
          : '月面定位不足，仅依据实拍',
    );
  if (r.ridge_depth_px) row('坑壁检测深度', r.ridge_depth_px.toFixed(1) + ' px 内，仅处理异常细节');
  if (r.optics?.active) {
    row(
      '光学补偿',
      r.optics.samples + ' 处采样 · 有效方位 ' + Math.round(100 * r.optics.coverage) + '%',
    );
    for (const [channel, label] of [
      ['red', '红'],
      ['blue', '蓝'],
    ]) {
      const describe = (values) => values[0].toFixed(2) + ' 至 ' + values[2].toFixed(2);
      row(label + '相对绿 · 径向位移', describe(r.optics[channel].shift_px) + ' px');
      row(label + '相对绿 · PSF 方差差', describe(r.optics[channel].variance_px2) + ' px²');
    }
    note(
      '数值为各有效方位补偿参数的第 10 至 90 百分位。位移正值表示向外校正，方差差正值表示该通道比绿色更模糊。参数包含前期锐化与叠加的影响。',
    );
  }
  row('颜色反相', inversions[r.settings.invert]);
  row('输出通道', r.settings.order);
  row('后期调整', post.summary());
  row('配色', paletteNames[look]);
  for (const warning of r.warnings) note(warning);
};
function save(blob, filename) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  const ext = filename.split('.').pop().toUpperCase();
  downloaded('已生成 ' + (ext === 'TIF' ? 'TIFF' : ext));
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
}
function exportExt(fmt, photo) {
  if (fmt === 'cutout' || fmt === 'original') fmt = photo.report.cutout_format;
  return fmt === 'jpg' ? 'jpg' : fmt === 'png' || fmt === 'mask' ? 'png' : 'tif';
}
function exportFile(fmt, group = false, scope = 'merged', bits = null) {
  const data = fmt === 'report' || fmt === 'csv';
  task(data ? '正在生成数据文件' : '正在渲染原始尺寸图像', async () => {
    const config = options();
    const chosen = index;
    const variant =
      (!group && active().moon_index > 0 ?
        (scope === 'current' ? '_moon' + active().moon_index : '_' + scope) : '') +
      (postOnly() ? '_post' : partial() ? '_partial' : '') +
      (post.modified() ? '_edit' : '') +
      (order === 'RGB' && invert === 'none' ? '' : '_' + order + '_' + invert) +
      (config.defringe ? '_limb' : '');
    const stem = active().name.replace(/\.[^.]+$/, '') + '_' + look + variant;
    if (fmt === 'report') {
      saveTarget();
      const report = await (await request(multi() ? 'joint/report' : 'report', config)).json();
      if (multi()) report.observations.forEach((o, i) => {
        o.source = photos[i].name;
        o.output.editor = reportEditor(photos[i]);
      });
      else Object.assign(report, { source: photos[chosen].name, editor: reportEditor(active()) });
      save(new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' }), stem + '.json');
    } else if (fmt === 'csv') {
      save(await (await request('joint/csv', config)).blob(), 'consensus.csv');
    } else {
      const path = group ? 'joint/archive' : multi() ? 'joint/export' : 'export';
      const query = new URLSearchParams({ index: chosen, fmt, scope });
      if (bits !== null) query.set('bits', bits);
      const blob = await (await request(path + '?' + query, config)).blob();
      save(
        blob,
        group
          ? 'MoonPalette_' + look + variant + '.zip'
          : scope === 'separate' ? stem + '_' + fmt + '.zip'
          : stem + (['png', 'tiff', 'jpg'].includes(fmt) ? '' : '_' + fmt) + '.' + exportExt(fmt, photos[chosen]),
      );
    }
  });
}
$('export').onclick = () => {
  const individual = active().moon_index > 0;
  let group = multi() && !individual;
  let selection = 'merged';
  const format = () => $('form').elements.namedItem('format').value;
  modal('导出图像', '导出', () =>
    exportFile(format(), group, group ? 'merged' : selection, format() === 'original' ? null : bits.value),
  );
  dialog.classList.add('exporting');
  details.append($('exportOptions').content.cloneNode(true));
  for (const el of details.querySelectorAll('[data-i]')) el.innerHTML = icon(el.dataset.i);
  const scope = $('exportScope');
  scope.hidden = !multi();
  $('allPhotos').textContent = '全部 ' + photos.length + ' 张 · ZIP';
  const bits = $('exportBits');
  let preferred = bits.value;
  bits.onchange = () => { preferred = bits.value; };
  const jpg = $('formats').querySelector('input[value=jpg]');
  const refresh = () => {
    const p = active();
    const separate = !group && selection === 'separate';
    jpg.disabled = separate;
    if (separate && jpg.checked) $('formats').querySelector('input[value=png]').checked = true;
    const fmt = format();
    $('depthRow').hidden = fmt === 'original';
    bits.disabled = fmt === 'jpg';
    bits.value = bits.disabled ? '8' : preferred;
    $('discExport').hidden = $('discExportHint').hidden = !individual || group;
    $('discExportHint').textContent = separate
      ? '每个月盘独立保存为透明图或蒙版，保留原尺寸与位置。未选过的月盘保留原样。'
      : selection === 'current'
        ? '只应用月盘 ' + p.moon_index + ' 的调整。其他月盘在成片中保留原样。'
        : '成片保留全部调整。蒙版和透明图包含已选过的月盘。';
    const sizes = new Set(photos.map((photo) => photo.report.orientation.output_size.join(' × ')));
    const size =
      group && sizes.size !== 1 ? '各自输出尺寸' : p.report.orientation.output_size.join(' × ') + ' px';
    $('outputName').textContent = (group ? '按导入顺序打包' : p.name) + ' · ' + size;
    const hint = $('exportHint');
    hint.hidden = !(fmt === 'linear' && ($('stretch').checked || post.modified()));
    hint.textContent = '线性输出仍包含已启用的明度拉伸和后期调整。';
    if (fmt === 'cutout' || fmt === 'original') {
      hint.hidden = false;
      hint.textContent = (fmt === 'original' ? '保留原片位深。' : '') +
        '保留画布和当前方向，TIFF 原片导出 TIFF，其他照片导出 PNG。';
    } else if (fmt === 'jpg') {
      hint.hidden = false;
      hint.textContent = 'JPG 仅支持 8 位有损压缩，不支持透明背景。';
    }
    const ext = exportExt(fmt, p);
    $('confirm').textContent = group || separate ? '导出 ZIP' : '导出 ' + (ext === 'tif' ? 'TIFF' : ext.toUpperCase());
  };
  for (const button of $('discExport').children) {
    button.onclick = () => {
      selection = button.value;
      for (const item of $('discExport').children) item.setAttribute('aria-pressed', item === button);
      refresh();
    };
  }
  for (const button of scope.children) {
    button.setAttribute('aria-pressed', (button.value === 'all') === group);
    button.onclick = () => {
      group = button.value === 'all';
      for (const item of scope.children) item.setAttribute('aria-pressed', item === button);
      refresh();
    };
  }
  $('formats').onchange = refresh;
  $('saveSites').hidden = !joint;
  if (joint && joint.indices?.length < photos.length)
    $('saveSites').lastChild.textContent = '整月共同位置 CSV';
  if (multi()) $('saveReport').lastChild.textContent = '整组报告 JSON';
  for (const [id, type] of [
    ['saveReport', 'report'],
    ['saveSites', 'csv'],
  ]) {
    $(id).onclick = () => {
      dialog.close();
      exportFile(type);
    };
  }
  refresh();
};

// On-demand thumbnails use the active calibrated observation, not demo swatches.
// A closed dialog must never receive a late response from an earlier request.
async function fetchDetail(path, body, cfg = options()) {
  const route = (multi() ? 'joint/' : '') + path + (path.includes('?') ? '&' : '?') + 'index=' + index;
  return (await request(route, cfg, body)).json();
}
function visual(title, apply) {
  modal(title, '应用到' + (multi() ? '整组' : '照片'), apply);
  dialog.classList.add('visual');
  $('confirm').disabled = true;
  const panel = document.createElement('div');
  panel.className = 'detail-panel';
  details.append(panel);
  return panel;
}
function choice(container, value, label, selectChoice) {
  const el = document.createElement('button');
  el.type = 'button';
  el.dataset.choice = value;
  el.textContent = label;
  el.onclick = () => selectChoice(value);
  container.append(el);
  return el;
}
$('resetChannels').onclick = () => {
  invert = 'none';
  order = 'RGB';
  edit();
};
$('checkEdge').onclick = createEdgeInspector();
const appearanceKey = 'moonpalette.display.v1';
const histWindow = $('histogram');
const histTitle = histWindow.querySelector('.histHead');
const defaultHist = { x: 1, y: 0, w: 0, h: 0 };
let histBox = defaultHist;
let histogramMode = 'auto';
function readHistogram(value) {
  try {
    const prefs = JSON.parse(value);
    const mode = prefs?.histogram;
    histogramMode = ['expanded', 'collapsed', 'hidden'].includes(mode) ? mode : 'auto';
    const box = prefs?.bounds;
    histBox = box && Object.keys(defaultHist).every((k) => Number.isFinite(box[k])) ? box : defaultHist;
  } catch {
    // Ignore unreadable preferences.
  }
}
try {
  readHistogram(localStorage.getItem(appearanceKey));
} catch {
  // Local storage can be disabled.
}
const histCompact = matchMedia('(max-height: 520px)');
const limitHist = (n, low, high) => Math.min(high, Math.max(low, n));
function histogramBounds() {
  const w = stage.clientWidth,
    h = stage.clientHeight;
  const pad = Math.min(10, Math.floor(Math.min(w, h) / 10));
  return { pad, w: w - 2 * pad, h: h - 2 * pad };
}
// Position is relative to the free area, so the same corner stays anchored
// when changing the split, collapsing the graph or opening the film strip.
function placeHistogram() {
  if (histWindow.hidden) return;
  const { pad, w, h } = histogramBounds();
  const compact = $('histogramBody').hidden;
  const width = compact ? 32 : limitHist(histBox.w || Math.min(240, stage.clientWidth * 0.26), 177, w);
  const height = compact
    ? 29
    : limitHist(histBox.h || 35 + limitHist(innerHeight * 0.08, 54, 96), 88, h);
  Object.assign(histWindow.style, {
    width: Math.round(width) + 'px',
    height: Math.round(height) + 'px',
    // Anchor from the right, including the frame before ResizeObserver fires
    // when the user narrows the window.
    right: Math.round(pad + (1 - limitHist(histBox.x, 0, 1)) * (w - width)) + 'px',
    top: Math.round(pad + limitHist(histBox.y, 0, 1) * (h - height)) + 'px',
  });
}
function syncHistogram() {
  const hidden = histogramMode === 'hidden';
  const compact =
    histogramMode === 'collapsed' ||
    (histogramMode === 'auto' &&
      (stage.clientWidth < 480 || stage.clientHeight < 380 || histCompact.matches));
  histWindow.hidden = !active() || hidden;
  $('histogramBody').hidden = $('histKeys').hidden = $('hideHist').hidden = compact;
  const toggle = $('foldHist');
  toggle.title = (compact ? '展开直方图' : '折叠直方图') + ' · 拖动可移动';
  toggle.setAttribute('aria-label', compact ? '展开直方图' : '折叠直方图');
  toggle.setAttribute('aria-expanded', !compact);
  $('toggleHist').querySelector('span').textContent = hidden ? '显示直方图' : '隐藏直方图';
  placeHistogram();
}
function setHistogram(value) {
  histogramMode = value;
  try {
    localStorage.setItem(appearanceKey, JSON.stringify({ histogram: value, bounds: histBox }));
  } catch {
    // Keep this session's selection in memory.
  }
  syncHistogram();
}
function adjustHistogram(element, edge) {
  const measure = () => ({
    x: histWindow.offsetLeft,
    y: histWindow.offsetTop,
    width: histWindow.offsetWidth,
    height: histWindow.offsetHeight,
  });
  function adjust(start, dx, dy) {
    const { pad, w, h } = histogramBounds();
    let { x, y, width, height } = start;
    if (edge) {
      const right = x + width;
      width = limitHist(width + edge * dx, 177, edge < 0 ? right - pad : w - x + pad);
      height = limitHist(height + dy, 88, h - y + pad);
      if (edge < 0) x = right - width;
    } else {
      x += dx;
      y += dy;
    }
    histBox = {
      x: w > width ? limitHist((x - pad) / (w - width), 0, 1) : histBox.x,
      y: h > height ? limitHist((y - pad) / (h - height), 0, 1) : histBox.y,
      w: edge ? width : histBox.w,
      h: edge ? height : histBox.h,
    };
    placeHistogram();
  }
  let drag,
    moved = false;
  element.onpointerdown = (e) => {
    if (e.button !== 0 || !e.isPrimary || e.target.closest('#histKeys,#hideHist')) return;
    moved = false;
    drag = { start: measure(), x: e.clientX, y: e.clientY, id: e.pointerId, original: histBox };
    (e.target.closest('button') || element).setPointerCapture(e.pointerId);
  };
  element.onpointermove = (e) => {
    if (e.pointerId !== drag?.id) return;
    const dx = e.clientX - drag.x,
      dy = e.clientY - drag.y;
    if (!moved && Math.hypot(dx, dy) < 4) return;
    moved = true;
    adjust(drag.start, dx, dy);
  };
  element.onlostpointercapture = (e) => {
    if (e.pointerId !== drag?.id) return;
    drag = null;
    if (moved) setHistogram(histogramMode);
  };
  element.onpointercancel = () => {
    if (drag) histBox = drag.original;
    drag = null;
    placeHistogram();
  };
  element.addEventListener(
    'click',
    (e) => {
      if (moved && e.detail) e.stopPropagation();
      moved = false;
    },
    true,
  );
  element.ondblclick = (e) => {
    if (!edge && e.target.closest('button')) return;
    histBox = defaultHist;
    setHistogram(histogramMode);
  };
  element.onkeydown = (e) => {
    if (e.target.closest('#histKeys,#hideHist')) return;
    const delta = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[
      e.key
    ];
    if (!delta) return;
    e.preventDefault();
    e.stopPropagation();
    adjust(measure(), ...delta.map((v) => v * (e.shiftKey ? 1 : 8)));
    setHistogram(histogramMode);
  };
}
adjustHistogram(histTitle, 0);
adjustHistogram($('resizeHistLeft'), -1);
adjustHistogram($('resizeHist'), 1);
$('foldHist').onclick = () => setHistogram($('histogramBody').hidden ? 'expanded' : 'collapsed');
$('hideHist').onclick = () => setHistogram('hidden');
$('toggleHist').onclick = () => setHistogram(histogramMode === 'hidden' ? 'expanded' : 'hidden');
new ResizeObserver(syncHistogram).observe(stage);
window.addEventListener('storage', (event) => {
  if (event.key !== appearanceKey) return;
  readHistogram(event.newValue);
  syncHistogram();
});

const stacks = arrangePanels();
const panes = setupPanes();
// Only transport controls that affect development. Never copy the source,
// capture details, calibration, orientation, or processing mode to another photo.
const postFields = ['palette', 'invert', 'order', 'saturation'];
const autoFields = [
  ...postFields,
  'stretch',
  'strength',
  'sigma',
  'auto_sigma',
  'defringe',
  'limb_mode',
];
const pickControls = (values, fields) => Object.fromEntries(fields.map((k) => [k, values[k]]));
const presetAppearance = () => pickControls(renderControls(), postOnly() ? postFields : autoFields);
function parseAppearance(values) {
  const exact = (fields) =>
    Object.keys(values).length === fields.length && fields.every((k) => Object.hasOwn(values, k));
  const slider = (n, max, steps) =>
    Number.isFinite(n) && n >= 0 && n <= max && Math.abs(n * steps - Math.round(n * steps)) < 1e-7;
  if (!validLook(values) || !slider(values.saturation, 12, 10)) throw Error();
  if (!exact(postFields)) {
    if (
      !exact(autoFields) ||
      !slider(values.strength, 1, 100) ||
      !slider(values.sigma, 12, 10) ||
      !['stretch', 'auto_sigma', 'defringe'].every((k) => typeof values[k] === 'boolean') ||
      typeof values.limb_mode !== 'string' ||
      !Object.hasOwn(limbNames, values.limb_mode)
    )
      throw Error();
  }
  return postOnly() ? pickControls(values, postFields) : values;
}
const post = createGrading(edit, notify, save, {
  preset: presetAppearance,
  parse: parseAppearance,
  current: (scope) => pickControls(renderControls(), Object.keys(scope)),
  apply: (cfg) => {
    look = cfg.palette;
    invert = cfg.invert;
    order = cfg.order;
    if (!postOnly() && 'stretch' in cfg) restore(cfg);
    else if ('saturation' in cfg) $('saturation').value = cfg.saturation;
  },
});
const effects = createEffects();
labels();
controls();
