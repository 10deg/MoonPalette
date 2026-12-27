'use strict';

// Opening the gallery is the only action that generates alternatives. Cache each
// family independently so changing a palette doesn't recompute the palette row.
function createEffects() {
  const cache = new Map();
  const presets = Object.keys(post.presets);
  const mixerName = (key) => $('mixPreset').querySelector('[value="' + key + '"]').textContent;
  const summary = (cfg, mix) =>
    [cfg.invert !== 'none' && inversions[cfg.invert], cfg.order, mix !== 'identity' && mixerName(mix)]
      .filter(Boolean)
      .join(' · ');

  // A named recipe replaces colour settings, never the source calibration,
  // luminance curve, levels, crop, orientation or per-photo exposure.
  const keyName = 'moonpalette.looks.v1';
  const colorKeys = ['mixer', 'wheels', 'blending', 'pivot', 'hsl', 'balance', 'preserve_luma'];
  function recipe(cfg) {
    const g = post.parse(cfg.grade);
    return {
      palette: cfg.palette,
      order: cfg.order,
      invert: cfg.invert,
      grade: Object.fromEntries(colorKeys.map((k) => [k, g[k]])),
      rgb: g.curves.slice(1),
    };
  }
  function applyRecipe(cfg, entry) {
    const g = post.parse(cfg.grade);
    return {
      palette: entry.palette,
      order: entry.order,
      invert: entry.invert,
      grade: { ...g, ...entry.grade, curves: [g.curves[0], ...entry.rgb] },
    };
  }
  function check(item) {
    if (
      typeof item?.name !== 'string' ||
      !item.name.trim() ||
      item.name.length > 32 ||
      !validLook(item)
    )
      throw Error();
    const safe = recipe(applyRecipe({ grade: post.neutral() }, item));
    return { name: item.name.trim(), ...safe };
  }
  let saved = [];
  try {
    saved = JSON.parse(localStorage.getItem(keyName) || '[]').map(check);
  } catch {
    /* storage may be unavailable */
  }
  function commit(list) {
    try {
      localStorage.setItem(keyName, JSON.stringify(list));
    } catch {
      notify('浏览器无法保存配色，请检查本地存储权限。');
      return false;
    }
    saved = list;
    sync();
    return true;
  }
  function match(cfg) {
    const current = JSON.stringify(recipe(cfg));
    return saved.find(({ name, ...entry }) => JSON.stringify(entry) === current);
  }
  function saveLook() {
    const snapshot = recipe(options());
    modal('存为我的配色', '保存', () => {
      const name = $('lookName').value.trim();
      if (!name || saved.some((entry) => entry.name === name)) {
        $('lookName').setCustomValidity('请输入未使用的配色名称');
        $('lookName').reportValidity();
        return false;
      }
      return commit([{ name, ...snapshot }, ...saved]);
    });
    dialog.classList.add('looksDialog');
    details.innerHTML =
      '<label>配色名称<input id="lookName" maxlength="32" required placeholder="例如  静海青蓝"></label>';
    note('保存基础配色、反相、通道、RGB 曲线及色彩调整。应用时保留明暗与校色参数。');
    $('lookName').oninput = (e) => e.target.setCustomValidity('');
    $('lookName').focus();
  }
  $('savePalette').onclick = $('saveLook').onclick = saveLook;
  $('manageLooks').onclick = () => {
    modal('管理我的配色', '完成', null);
    dialog.classList.add('looksDialog');
    const render = () => {
      details.replaceChildren();
      if (!saved.length) note('在右栏调好颜色后，点效果预览标题旁的「存为配色」。');
      for (const entry of saved) {
        const row = document.createElement('div');
        row.className = 'lookRow';
        const label = document.createElement('span');
        label.textContent = entry.name;
        const download = document.createElement('button');
        download.textContent = '导出';
        download.type = 'button';
        download.onclick = () =>
          save(
            new Blob([JSON.stringify({ format: 'MoonPalette-look-1', ...entry }, null, 2)], {
              type: 'application/json',
            }),
            entry.name + '.json',
          );
        const remove = document.createElement('button');
        remove.textContent = '删除';
        remove.type = 'button';
        remove.onclick = () => {
          if (remove.textContent === '删除') {
            remove.textContent = '确认删除';
            return;
          }
          if (commit(saved.filter((x) => x !== entry))) render();
        };
        remove.onblur = () => (remove.textContent = '删除');
        row.append(label, download, remove);
        details.append(row);
      }
      const load = document.createElement('input');
      load.type = 'file';
      load.hidden = true;
      load.accept = '.json';
      load.id = 'lookFile';
      load.onchange = async () => {
        try {
          const file = load.files[0];
          if (!file) return;
          if (file.size > 65536) throw Error();
          const item = JSON.parse(await file.text());
          if (item.format !== 'MoonPalette-look-1') throw Error();
          const entry = check(item);
          for (let i = 2; saved.some((x) => x.name === entry.name); i++)
            entry.name = item.name.slice(0, 24) + ' ' + i;
          if (commit([entry, ...saved])) render();
        } catch {
          note('无法载入，请选择有效的 MoonPalette 配色文件。');
        }
      };
      const add = document.createElement('button');
      add.type = 'button';
      add.className = 'border';
      add.textContent = '导入配色';
      add.onclick = () => load.click();
      details.append(load, add);
    };
    render();
  };
  function cards(type, cfg, looks = null) {
    const fixed = structuredClone(cfg);
    if (type === 'palettes') delete fixed.palette;
    if (type === 'variations') {
      delete fixed.invert;
      delete fixed.order;
    }
    if (type === 'mixers') delete fixed.grade.mixer;
    const key = JSON.stringify([token, index, type, fixed, looks]);
    if (!cache.has(key)) {
      const body =
        type === 'mixers'
          ? JSON.stringify(Object.values(post.presets))
          : looks
            ? JSON.stringify(looks)
            : null;
      const promise = fetchDetail(type, body, cfg).catch((error) => {
        if (cache.get(key) === promise) cache.delete(key);
        throw error;
      });
      cache.set(key, promise);
      if (cache.size > 12) cache.delete(cache.keys().next().value);
    }
    return cache.get(key);
  }

  let previous;
  function sync() {
    if (!ready()) cache.clear();
    const frame = active()?.after;
    if (frame && previous !== frame) thumbnail($('currentThumb'), frame);
    previous = frame;
    $('currentThumb').hidden = !frame;
    const enabled = $('gradeEnabled').checked;
    $('savePalette').disabled = $('saveLook').disabled = !frame || !enabled || busy;
    $('savePalette').title = enabled ? '保存当前配色与色彩调整' : '开启应用后期后可保存配色';
    $('currentLook').textContent = frame
      ? (enabled && match(options())?.name) || paletteNames[look]
      : '等待处理';
    $('recipe').textContent = frame
      ? summary(appearance(), $('gradeEnabled').checked ? $('mixPreset').value : 'identity') +
        ' · 查看全部'
      : '配色、反相、通道与混色';
  }

  function open(focusMixer = false) {
    const enabled = $('gradeEnabled').checked;
    let mix = enabled ? $('mixPreset').value : 'identity';
    const draft = options();
    const panel = visual('效果预览', () => {
      if ($('confirm').disabled) return false;
      if (enabled) post.applyColor(draft);
      else {
        look = draft.palette;
        order = draft.order;
        invert = draft.invert;
        edit();
      }
    });
    dialog.classList.add('gallery');
    const original = structuredClone(draft);
    const originalMix = mix;
    if (multi()) $('confirm').textContent = '应用到整组（' + photos.length + ' 张）';
    panel.innerHTML =
      '<div class="flowSteps" role="group" aria-label="选择要比较的效果"></div>' +
      '<figure id="combinedLook"><figcaption>组合效果</figcaption><canvas aria-label="配色、反相、通道与混色的组合预览"></canvas></figure>' +
      '<div class="globalSettings">' +
      '<div class="familyTitle">' +
      icon('tune') +
      '全局设置<small>配色和反相作用于全部通道与混色预览</small></div>' +
      '<section id="palettePage"><header><div class="seg" id="lookSource" role="group" aria-label="配色来源"></div></header><div id="palettes" role="group" aria-label="全局配色"></div><div id="savedLooks" role="group" aria-label="自定义配色" hidden></div></section>' +
      '<section><h3>反相</h3><div id="inversions" role="group" aria-label="全局反相"></div></section></div>' +
      '<div class="lookSettings">' +
      '<section><h3>通道交换<small>选择通道顺序后，混色预览随之更新</small></h3><div id="orders" role="group" aria-label="通道交换"></div></section>' +
      '<section><h3>混色预设<small id="mixDescription"></small></h3><div id="mixers" role="group" aria-label="混色预设"></div></section></div>';
    let revision = 0;
    const rows = { palettes: 'palette', inversions: 'invert', orders: 'order', mixers: 'mixer' };
    const combined = $('combinedLook').querySelector('canvas');
    const steps = panel.querySelector('.flowSteps');
    const groups = ['全局配色', '全局反相', '通道交换', '混色预设'];
    let group = focusMixer && enabled ? 'mixers' : 'palettes';
    panel.dataset.layout = 'steps';
    let personal = enabled && !!match(draft);
    function selectStep(id) {
      group = id;
      for (const button of steps.children)
        button.setAttribute('aria-pressed', button.dataset.choice === group);
      for (const key of Object.keys(rows)) $(key).parentElement.hidden = key !== group;
      panel.querySelector('.globalSettings').hidden = ['orders', 'mixers'].includes(id);
      panel.querySelector('.lookSettings').hidden = ['palettes', 'inversions'].includes(id);
      details.scrollTop = 0;
      preview(true);
    }
    function source(which) {
      personal = which === 'personal';
      $('palettes').hidden = personal;
      $('savedLooks').hidden = !personal;
      select('lookSource', 'choice', which);
    }
    for (const [which, name] of [
      ['basic', '基础配色'],
      ['personal', '我的配色'],
    ]) {
      const btn = choice($('lookSource'), which, name, (k) => {
        source(k);
        preview(true);
      });
      if (which === 'personal') {
        btn.disabled = !enabled;
        if (!enabled) btn.title = '开启应用后期后可选用我的配色';
      }
    }
    Object.keys(rows).forEach((key, i) => {
      const b = choice(steps, key, groups[i], selectStep);
      b.innerHTML = '<small>' + groups[i] + '</small><b></b>';
      if (key === 'mixers' && !enabled) b.disabled = true;
    });
    $('restoreDraft').onclick = () => {
      Object.assign(draft, structuredClone(original));
      mix = originalMix;
      source(enabled && match(draft) ? 'personal' : 'basic');
      preview();
    };
    function add(id, key, name, hint) {
      const button = choice($(id), key, name, () => {
        if (id === 'savedLooks') {
          Object.assign(draft, structuredClone(applyRecipe(draft, saved[Number(key)])));
          mix = post.mixerKey(draft.grade.mixer);
        } else if (id === 'mixers') {
          if (mix === key) return;
          mix = key;
          draft.grade.mixer = structuredClone(post.presets[key]);
        } else {
          if (draft[rows[id]] === key) return;
          draft[rows[id]] = key;
        }
        preview();
      });
      button.title = hint || name;
      const img = new Image();
      img.alt = '';
      const caption = document.createElement('span');
      caption.textContent = name;
      button.replaceChildren(img, caption);
      if (id === 'savedLooks') {
        const entry = saved[Number(key)];
        const label = document.createElement('b');
        label.textContent = name;
        const description = document.createElement('small');
        description.textContent = [
          paletteNames[entry.palette],
          entry.order,
          mixerName(post.mixerKey(entry.grade.mixer)),
          entry.grade.wheels.some((row) => row[1] || row[2]) && '颜色分级',
          entry.grade.hsl.flat().some(Boolean) && '分色',
          entry.grade.balance.flat().some(Boolean) && '色彩平衡',
        ]
          .filter(Boolean)
          .join(' · ');
        caption.replaceChildren(label, description);
      }
      if (id === 'orders')
        caption.innerHTML = [...key]
          .map((channel) => '<b class="channel' + channel + '">' + channel + '</b>')
          .join('');
      button.setAttribute('aria-label', name);
    }
    Object.entries(paletteNames).forEach(([key, name]) => add('palettes', key, name));
    saved.forEach((entry, i) => add('savedLooks', String(i), entry.name));
    if (!saved.length) {
      const empty = document.createElement('p');
      empty.className = 'emptyLooks';
      empty.textContent =
        '用通道混合器、颜色分级等工具调好颜色，点击右栏的「存为配色」。也可从「预设 → 管理我的配色」导入。';
      $('savedLooks').append(empty);
    }
    const hints = {
      none: '保留正常明暗',
      chroma: '反转月面色度，保留明暗和黑色天空',
      negative: '反转整幅图像，天空变白',
      negative_black: '只反转月面，天空保持纯黑。没有可分离天空的特写按全图负片处理。',
    };
    Object.entries(inversions).forEach(([key, name]) => add('inversions', key, name, hints[key]));
    for (const order of ['RGB', 'RBG', 'GRB', 'GBR', 'BRG', 'BGR']) add('orders', order, order);
    if (enabled)
      presets.forEach((key) =>
        add(
          'mixers',
          key,
          mixerName(key),
          post.presets[key].map((row, i) => 'RGB'[i] + '′ = ' + row.join(' / ') + ' %').join('\n'),
        ),
      );
    else {
      $('mixers').hidden = true;
      $('mixDescription').textContent = '开启「应用后期」可比较混色预设';
    }
    function show(id, sources) {
      [...$(id).children].forEach((button, i) => {
        const src = sources(button.dataset.choice, i);
        const image = button.firstChild;
        if (image.getAttribute('src') !== src) image.src = src;
      });
      $(id).removeAttribute('aria-busy');
    }
    let delay;
    function preview(immediate = false) {
      const rev = ++revision;
      const current = () => rev === revision && panel.isConnected && dialog.open;
      const cfg = structuredClone(draft);
      // Base colours feed the channel choices, which in turn feed the mixers.
      // Downstream picks never recolour or invalidate an earlier set of samples.
      const base = { ...cfg, order: 'RGB', grade: { ...cfg.grade, mixer: post.presets.identity } };
      const selectedMix = mix;
      combined.parentElement.setAttribute('aria-busy', 'true');
      $('confirm').disabled = true;
      $('galleryStatus').textContent = '正在生成预览…';
      $('restoreDraft').disabled = JSON.stringify(recipe(original)) === JSON.stringify(recipe(cfg));
      const named = enabled ? match(cfg) : null;
      select('savedLooks', 'choice', String(saved.indexOf(named)));
      const selections = [
        named?.name || paletteNames[cfg.palette],
        inversions[cfg.invert],
        cfg.order,
        enabled ? mixerName(mix) : '后期暂停',
      ];
      [...steps.children].forEach((el, i) => (el.querySelector('b').textContent = selections[i]));
      if (enabled)
        $('mixDescription').textContent =
          mix === 'custom' ? '当前使用自定义混色' : '基于 ' + cfg.order + ' 通道顺序预览';
      for (const [id, field] of Object.entries(rows)) {
        select(id, 'choice', field === 'mixer' ? mix : cfg[field]);
        $(id).setAttribute('aria-busy', 'true');
      }
      // Collapse a quick sequence of edits into one batch of requests.
      clearTimeout(delay);
      const refresh = async () => {
        if (!current()) return;
        try {
          // Compute only the active step. Derive the combined image from its
          // matching card when possible, otherwise render just one extra look.
          const page = group;
          const custom = page === 'palettes' && personal;
          const full = { palette: cfg.palette, invert: cfg.invert, order: cfg.order, grade: cfg.grade };
          const final = () => cards('looks', cfg, [full]).then((items) => items[0]);
          let src;
          if (custom) {
            const entries = saved.map((x) => applyRecipe(cfg, x));
            const batches = [];
            for (let i = 0; i < entries.length; i += 24)
              batches.push(cards('looks', cfg, entries.slice(i, i + 24)));
            const imgs = (await Promise.all(batches)).flat();
            if (!current()) return;
            if (imgs.length) show('savedLooks', (_, i) => imgs[i]);
            src = named ? imgs[saved.indexOf(named)] : await final();
          } else if (page === 'palettes') {
            const data = await cards('palettes', base);
            if (!current()) return;
            show(page, (k) => data[k]);
            src = selectedMix === 'identity' && cfg.order === 'RGB' ? data[cfg.palette] : await final();
          } else if (page === 'mixers') {
            const data = await cards('mixers', cfg);
            if (!current()) return;
            show(page, (_, i) => data[i]);
            src = data[presets.indexOf(selectedMix)] || (await final());
          } else {
            const data = await cards('variations', base);
            if (!current()) return;
            show('orders', (k) => data[cfg.invert][k]);
            show('inversions', (k) => data[k].RGB);
            src = selectedMix === 'identity' ? data[cfg.invert][cfg.order] : await final();
          }
          if (!current()) return;
          const result = await image(src);
          if (!current()) return;
          combined.width = result.naturalWidth;
          combined.height = result.naturalHeight;
          combined.getContext('2d').drawImage(result, 0, 0);
          combined.parentElement.removeAttribute('aria-busy');
          $('galleryStatus').textContent =
            (multi() ? '以第 ' + (index + 1) + ' 张预览 · ' : '') + selections.join('  /  ');
          $('confirm').disabled = false;
        } catch (error) {
          if (current()) $('galleryStatus').textContent = error.message;
        }
      };
      if (immediate) refresh();
      else delay = setTimeout(refresh, 70);
    }
    source(personal ? 'personal' : 'basic');
    selectStep(group);
  }
  $('expandDeck').onclick = () => open();
  $('compareMixers').onclick = () => open(true);
  return { sync };
}

// Compare actual native crops from the same observation, rectangle and settings.
// Retain at most one observation's previews while the user changes sides or modes.
function createEdgeInspector() {
  let signature;
  const cache = new Map();
  const names = {
    top: '上缘',
    right: '右缘',
    bottom: '下缘',
    left: '左缘',
    middle: '弧线中部',
    north: '北极侧',
    south: '南极侧',
  };
  return () => {
    const cfg = { ...options(), defringe: true, limb_mode: 'adaptive' };
    const key = JSON.stringify([token, index, cfg]);
    if (signature !== key) {
      cache.clear();
      signature = key;
    }
    let selected = limbMode;
    const panel = visual('月缘修复 · 对比预览', () => {
      if ($('confirm').disabled) return false;
      limbMode = selected;
      $('defringe').checked = true;
      edit();
    });
    dialog.classList.add('edgeCompare');
    $('confirm').textContent = multi() ? '应用到整组（' + photos.length + ' 张）' : '应用修复';
    panel.innerHTML =
      '<div class="edgeTools"><div class="seg" id="directions" role="group" aria-label="月缘方位"></div>' +
      '<div class="seg" id="edgeZoom" role="group" aria-label="同步放大"></div></div>' +
      '<div id="edgePosition" class="hint" role="status"></div><div class="seg" id="edgeModes" role="group" aria-label="修复方案"></div><div class="edge-pair" role="group" aria-label="同一位置的修复对比"></div>' +
      '<div id="edgeNote"></div><div class="hint" id="edgeTip"></div>';
    const pair = panel.querySelector('.edge-pair');
    const modes = Object.keys(limbNames);
    const cards = new Map();
    const position = $('edgePosition');
    const note = $('edgeNote');
    let revision = 0,
      info,
      zoom = 1,
      cx = 0.5,
      cy = 0.5,
      pan;
    function frame() {
      const bound = (value) => Math.min(1 - 0.5 / zoom, Math.max(0.5 / zoom, value));
      cx = bound(cx);
      cy = bound(cy);
      pair.style.setProperty('--shiftX', 50 - 100 * zoom * cx + '%');
      pair.style.setProperty('--shiftY', 50 - 100 * zoom * cy + '%');
      pair.style.setProperty('--scale', zoom);
      pair.classList.toggle('zoomed', zoom > 1);
      select('edgeZoom', 'choice', String(zoom));
    }
    for (const n of [1, 2, 4]) {
      choice($('edgeZoom'), String(n), n + '×', () => {
        zoom = n;
        frame();
      }).title = '同步放大至 ' + n + ' 倍';
    }
    function choose(mode) {
      selected = mode;
      selectChoice();
    }
    for (const mode of modes) choice($('edgeModes'), mode, limbNames[mode], choose);
    function selectChoice() {
      select('edgeModes', 'choice', selected);
      for (const [mode, el] of cards)
        if (mode !== 'off') el.setAttribute('aria-pressed', mode === selected);
      const data = info?.[selected];
      note.textContent = limbNames[selected] + ' · ' + limbModes[selected] + '。';
      if (data && selected !== 'local' && !data.optics?.active)
        note.textContent +=
          selected === 'optical'
            ? ' 光学证据不足，该方案保留原图。'
            : ' 光学证据不足，仅使用保色修复。';
    }
    for (const mode of ['off', ...modes]) {
      const el = mode === 'off' ? document.createElement('div') : choice(pair, mode, '', choose);
      if (mode === 'off') pair.append(el);
      const name = mode === 'off' ? '修复前' : limbNames[mode];
      el.className = 'edgeCard';
      el.innerHTML = '<span class="edgePhoto"></span><span class="edgeName">' + name + '</span>';
      if (mode !== 'off') el.title = limbModes[mode];
      cards.set(mode, el);
    }
    let dragged = false;
    pair.onpointerdown = (e) => {
      if (!e.isPrimary || e.button !== 0) return;
      dragged = false;
      const el = e.target.closest('.edgePhoto');
      if (!el || zoom === 1) return;
      // Capture the image, without focusing the button underneath the pan.
      e.preventDefault();
      pan = { x: e.clientX, y: e.clientY, cx, cy, w: el.offsetWidth, h: el.offsetHeight, el };
      el.setPointerCapture(e.pointerId);
    };
    pair.onpointermove = (e) => {
      if (!pan || !pan.el.hasPointerCapture(e.pointerId)) return;
      const dx = e.clientX - pan.x,
        dy = e.clientY - pan.y;
      if (!dragged && Math.hypot(dx, dy) < 3) return;
      if (!dragged) pair.classList.add('panning');
      dragged = true;
      cx = pan.cx - dx / (zoom * pan.w);
      cy = pan.cy - dy / (zoom * pan.h);
      frame();
    };
    pair.onlostpointercapture = pair.onpointercancel = () => {
      pair.classList.remove('panning');
      pan = null;
    };
    // A touch-generated click can be delayed until after pointer capture ends.
    // A new press always starts fresh. Keyboard activation has zero detail.
    pair.addEventListener(
      'click',
      (e) => {
        if (dragged && e.detail) {
          e.preventDefault();
          e.stopPropagation();
        }
      },
      true,
    );
    function load(side, mode) {
      const id = side + mode;
      if (!cache.has(id)) {
        const request = fetchDetail('edge?side=' + side, null, { ...cfg, limb_mode: mode })
          .then((data) => {
            if (signature === key && data.side) cache.set(data.side + mode, request);
            return data;
          })
          .catch((error) => {
            if (cache.get(id) === request) cache.delete(id);
            throw error;
          });
        cache.set(id, request);
      }
      return cache.get(id);
    }
    async function show(side) {
      const rev = ++revision;
      const current = () => panel.isConnected && dialog.open && revision === rev;
      $('confirm').disabled = true;
      $('edgeZoom').hidden = false;
      position.textContent = '正在读取原片…';
      select('directions', 'choice', side);
      info = {};
      cx = cy = 0.5;
      pair.setAttribute('aria-busy', 'true');
      for (const el of cards.values()) el.firstElementChild.replaceChildren();
      frame();
      selectChoice();
      function display(mode, src) {
        const img = new Image();
        img.draggable = false;
        img.alt = '';
        img.src = src;
        cards.get(mode).firstElementChild.replaceChildren(img);
      }
      try {
        const base = await load(side, 'adaptive');
        if (!current()) return;
        if (base.unavailable) {
          pair.hidden = $('edgeZoom').hidden = $('directions').hidden = true;
          position.textContent = base.unavailable;
          $('confirm').disabled = !multi();
          if (multi()) {
            pair.hidden = false;
            pair.classList.add('noArc');
            position.textContent += ' 请选择整组其他照片使用的方案。';
          } else note.hidden = $('edgeModes').hidden = true;
          return;
        }
        if (!$('directions').childElementCount) {
          for (const dir of base.sides) choice($('directions'), dir, names[dir], show);
          select('directions', 'choice', base.side);
        }
        const [, , width, height] = base.rect;
        pair.style.setProperty('--ratio', width + '/' + height);
        info.adaptive = base;
        display('off', base.off);
        display('adaptive', base.on);
        position.textContent = '原片方向 · ' + width + ' × ' + height + ' px · 正在生成其余方案…';
        await Promise.all(
          modes
            .filter((m) => m !== 'adaptive')
            .map(async (mode) => {
              const data = await load(base.side, mode);
              if (!current()) return;
              if (!data.on || String(data.rect) !== String(base.rect))
                throw new Error('无法对齐修复区域，请切换方位。');
              info[mode] = data;
              display(mode, data.on);
            }),
        );
        if (!current()) return;
        position.textContent =
          '原片方向 · ' + width + ' × ' + height + ' px · 修复宽度 ' + base.radius.toFixed(1) + ' px';
        $('edgeTip').textContent = '放大后拖动任一图像可同步查看细节。';
        selectChoice();
        $('confirm').disabled = false;
      } catch (e) {
        if (current()) position.textContent = e.message;
      } finally {
        if (current()) pair.removeAttribute('aria-busy');
      }
    }
    show('auto');
  };
}
