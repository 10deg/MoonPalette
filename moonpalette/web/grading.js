'use strict';

// Adjustments are shared across the film strip, independent of the calibration fit.
function createGrading(edit, notify, save, appearanceHistory) {
  const $ = (id) => document.getElementById(id);
  const presets = {
    identity: [
      [100, 0, 0],
      [0, 100, 0],
      [0, 0, 100],
    ],
    gentle: [
      [100, 0, 0],
      [20, 70, 10],
      [0, 0, 100],
    ],
    separate: [
      [120, -5, -15],
      [-6, 112, -6],
      [-15, -5, 120],
    ],
    rotate: [
      [65, 35, 0],
      [0, 65, 35],
      [35, 0, 65],
    ],
    violet: [
      [75, 0, 25],
      [28, 100, -28],
      [0, 0, 100],
    ],
    silver: Array.from({ length: 3 }, () => [21.26, 71.52, 7.22]),
  };
  const tones = {
    brightness: '亮度',
    contrast: '对比度',
    highlights: '高光',
    shadows: '阴影',
    whites: '白点',
    blacks: '黑点',
  };
  const regionLabels = ['高光', '亮部', '暗部', '阴影'];
  const levelDefaults = [0, 1, 255];
  const levelKeys = ['levelBlack', 'levelGamma', 'levelWhite'];
  const levelMarkers = [...$('levelTrack').children];
  const straight = () => [
    [0, 0],
    [255, 255],
  ];
  const neutral = () => ({
    mixer: structuredClone(presets.identity),
    brightness: 0,
    contrast: 0,
    shadows: 0,
    highlights: 0,
    whites: 0,
    blacks: 0,
    levels: [...levelDefaults],
    regions: [0, 0, 0, 0],
    hsl: Array.from({ length: 8 }, () => [0, 0, 0]),
    wheels: Array.from({ length: 3 }, () => [0, 0, 0]),
    blending: 50,
    pivot: 0,
    balance: Array.from({ length: 4 }, () => [0, 0, 0]),
    preserve_luma: true,
    curves: Array.from({ length: 4 }, straight),
  });
  const colors = ['#a7caff', '#ff8583', '#71dcab', '#77adff'];
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  const clamp = (n, min, max) => Math.max(min, Math.min(max, n));
  const round = (n) => Math.round(n * 1e6) / 1e6;
  const enabled = $('gradeEnabled'),
    lock = $('lockSum'),
    plot = $('plot');
  let data = neutral(),
    out = 1,
    line = 0,
    regional = false,
    point = 0,
    unavailable = false;
  let undo = [],
    redo = [],
    gesture = null;
  const points = () => data.curves[line];
  const row = () => data.mixer[out];
  const modified = () => enabled.checked && !same(data, neutral());
  function summary() {
    if (!enabled.checked) return '已暂停';
    return (
      [
        !same(data.mixer, presets.identity) && '通道混合',
        colorChanges().wheelPanel && '颜色分级',
        colorChanges().hslPanel && '颜色混合器',
        colorChanges().balancePanel && '色彩平衡',
        !same(data.levels, levelDefaults) && '色阶',
        data.regions.some(Boolean) && '区域曲线',
        ...Object.keys(tones).map((k) => data[k] && tones[k] + ' ' + data[k]),
        data.curves.some((c) => !same(c, straight())) && '曲线',
      ]
        .filter(Boolean)
        .join(' · ') || '未调整'
    );
  }
  const panels = [...document.querySelectorAll('.gradePanel')];
  function colorChanges() {
    return {
      wheelPanel:
        data.wheels.some((row) => row.some(Boolean)) || data.blending !== 50 || data.pivot !== 0,
      hslPanel: data.hsl.some((row) => row.some(Boolean)),
      balancePanel: data.balance.some((row) => row.some(Boolean)) || !data.preserve_luma,
    };
  }
  function toolbar() {
    const changes = {
      ...colorChanges(),
      tonePanel: !same(data.levels, levelDefaults) || Object.keys(tones).some((k) => data[k]),
      curvePanel: data.regions.some(Boolean) || data.curves.some((c) => !same(c, straight())),
      mixerPanel: !same(data.mixer, presets.identity),
    };
    for (const panel of panels) {
      panel.classList.toggle('modified', enabled.checked && changes[panel.id]);
      panel.querySelector('fieldset').disabled = panel.querySelector('button.sub').disabled =
        unavailable || !enabled.checked;
    }
    $('presetMenu').disabled = unavailable;
    enabled.disabled = $('loadGrade').disabled = $('saveGrade').disabled = unavailable;
    $('undoGrade').disabled = unavailable || !undo.length;
    $('redoGrade').disabled = unavailable || !redo.length;
    $('clearGrade').disabled = unavailable || same(data, neutral());
    const hint = $('gradeHint');
    hint.textContent = enabled.checked ? '' : '后期已暂停，预览和导出均跳过后期调整';
    hint.hidden = !hint.textContent;
  }
  function controls(ready, busy) {
    unavailable = !ready || busy;
    toolbar();
  }
  function sync() {
    mixer();
    syncLevels();
    syncColor();
    data.regions.forEach((v, i) => showSlider('region' + i, v, -100, 100));
    for (const k in tones) showSlider(k, data[k], -100, 100);
    curveUI();
    toolbar();
  }
  function restore(v) {
    data = { ...neutral(), ...structuredClone(v) };
    point = Math.min(point, points().length - 1);
    lock.checked = balanced();
    gesture = null;
    sync();
  }
  function clear() {
    undo = [];
    redo = [];
    line = point = 0;
    regional = false;
    out = 1;
    enabled.checked = true;
    restore(neutral());
  }
  // Merge pointer moves / keystrokes until the corresponding change event.
  function change(fn, key = null, scope = null) {
    const before = structuredClone(data);
    const previousLook = scope ? appearanceHistory.current(scope) : null;
    fn();
    if (!same(before, data) || (scope && !same(previousLook, appearanceHistory.current(scope)))) {
      if (!key || gesture !== key) {
        undo.push({ grade: before, look: previousLook });
        if (undo.length > 40) undo.shift();
      }
      gesture = key;
      redo = [];
      edit(key);
    }
    if (key?.classList?.contains('wheelFace')) syncColor();
    else sync();
  }
  function travel(from, to) {
    if (!from.length) return;
    const entry = from.pop();
    to.push({ grade: data, look: entry.look ? appearanceHistory.current(entry.look) : null });
    if (entry.look) appearanceHistory.apply(entry.look);
    enabled.checked = true;
    restore(entry.grade);
    edit();
  }
  $('undoGrade').onclick = () => travel(undo, redo);
  $('redoGrade').onclick = () => travel(redo, undo);
  $('clearGrade').onclick = () => change(() => restore(neutral()));
  enabled.onchange = () => {
    toolbar();
    edit();
  };
  function numeric(el, apply) {
    el.oninput = () => {
      if (Number.isFinite(el.valueAsNumber)) apply(el.valueAsNumber, el);
    };
    el.onblur = el.onchange = () => {
      gesture = null;
      sync();
    };
    el.onkeydown = (e) => {
      if (e.key === 'Enter') el.blur();
    };
  }
  function slider(target, key, label, action, accent) {
    const box = document.createElement('div');
    box.className = 'gradeSlider';
    box.innerHTML = '<label></label><input type="range" step="1"><input type="number" step="any">';
    const [title, range, num] = box.children;
    title.htmlFor = range.id = key + 'Range';
    num.id = key;
    title.textContent = label;
    num.setAttribute('aria-label', label + (accent ? ' 混入百分比' : ' 数值'));
    if (accent) box.style.setProperty('--accent', accent);
    range.oninput = () => action(+range.value, range);
    range.onchange = () => {
      gesture = null;
    };
    if (!accent) {
      range.title = '双击复位';
      range.ondblclick = () => action(0);
    }
    numeric(num, action);
    $(target).append(box);
  }
  function showSlider(key, v, min, max, auto = false) {
    const range = $(key + 'Range'),
      num = $(key);
    range.min = num.min = min;
    range.max = num.max = max;
    range.disabled = num.disabled = auto;
    range.parentElement.classList.toggle('computed', auto);
    range.value = v;
    range.style.setProperty('--pos', (100 * (v - min)) / (max - min) + '%');
    if (document.activeElement !== num) num.value = v;
  }
  for (const k in tones)
    slider('tonal', k, tones[k], (v, key) =>
      change(() => {
        data[k] = clamp(v, -100, 100);
      }, key),
    );
  $('resetTone').onclick = () =>
    change(() => {
      for (const k in tones) data[k] = 0;
      data.levels = [...levelDefaults];
    });

  // All colour controls use the same undo grouping, numeric input and reset
  // conventions as the tone and curve tools. A wheel drag is one undo step.
  const ranges = ['阴影', '中间调', '高光'];
  const hues = [0, 30, 60, 120, 180, 240, 280, 325];
  const bandNames = ['红', '橙', '黄', '绿', '青', '蓝', '紫', '洋红'];
  let wheel = 1,
    band = 0,
    zone = 0;
  function colorButton(id, label, action) {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = label;
    b.setAttribute('aria-label', label);
    b.onclick = action;
    $(id).append(b);
    return b;
  }
  let mutedWheel = -1;
  const wheels = mountWheels({
    ranges,
    read: (i) => data.wheels[i],
    write(i, next, source) {
      wheel = i;
      change(() => {
        data.wheels[i] = next;
      }, source);
    },
    end() {
      gesture = null;
    },
    focus(i) {
      wheel = i;
      syncColor();
    },
    mute(i) {
      if (mutedWheel === i) return;
      mutedWheel = i;
      edit();
    },
  });
  const bands = bandNames.map((name, i) => {
    const b = colorButton('hueBands', name, () => {
      band = i;
      syncColor();
    });
    b.title = name + '色 · 双击复位此颜色';
    b.style.setProperty('--swatch', 'hsl(' + hues[i] + ' 76% 63%)');
    b.ondblclick = () =>
      change(() => {
        data.hsl[i] = [0, 0, 0];
      });
    return b;
  });
  const zones = ['全局', ...ranges].map((label, i) =>
    colorButton('balanceZone', label, () => {
      zone = i;
      syncColor();
    }),
  );
  const controlsByGroup = [
    [
      'wheelInputs',
      'wheel',
      ['色相', '饱和度', '明度'],
      () => data.wheels[wheel],
      [
        [0, 360],
        [0, 100],
        [-100, 100],
      ],
    ],
    ['hslInputs', 'hsl', ['色相', '饱和度', '明度'], () => data.hsl[band]],
    ['balanceInputs', 'axis', ['青 – 红', '洋红 – 绿', '黄 – 蓝'], () => data.balance[zone]],
  ];
  for (const [id, prefix, names, get, limits] of controlsByGroup)
    names.forEach((name, i) =>
      slider(id, prefix + i, name, (v, key) =>
        change(() => {
          const [lo, hi] = limits?.[i] || [-100, 100];
          get()[i] = clamp(v, lo, hi);
        }, key),
      ),
    );
  for (const [k, name, min] of [
    ['blending', '混合', 0],
    ['pivot', '平衡', -100],
  ]) {
    slider('wheelBlend', k, name, (v, key) =>
      change(() => {
        data[k] = clamp(v, min, 100);
      }, key),
    );
  }
  $('blendingRange').ondblclick = () =>
    change(() => {
      data.blending = 50;
    });
  $('keepLuma').onchange = () =>
    change(() => {
      data.preserve_luma = $('keepLuma').checked;
    });
  $('resetWheel').onclick = () =>
    change(() => {
      data.wheels = neutral().wheels;
      data.blending = 50;
      data.pivot = 0;
    });
  $('resetHsl').onclick = () =>
    change(() => {
      data.hsl = neutral().hsl;
    });
  $('resetBalance').onclick = () =>
    change(() => {
      data.balance = neutral().balance;
      data.preserve_luma = true;
    });
  function syncColor() {
    wheels.sync(wheel);
    bands.forEach((b, i) => {
      b.setAttribute('aria-pressed', i === band);
      b.classList.toggle('changed', data.hsl[i].some(Boolean));
    });
    zones.forEach((b, i) => {
      b.setAttribute('aria-pressed', i === zone);
      b.classList.toggle('changed', data.balance[i].some(Boolean));
    });
    for (const [, prefix, names, get, limits] of controlsByGroup)
      names.forEach((_, i) => showSlider(prefix + i, get()[i], ...(limits?.[i] || [-100, 100])));
    $('hslInputs').style.setProperty('--h', hues[band]);
    $('wheelInputs').style.setProperty('--h', data.wheels[wheel][0]);
    showSlider('blending', data.blending, 0, 100);
    showSlider('pivot', data.pivot, -100, 100);
    $('keepLuma').checked = data.preserve_luma;
  }

  // The grey marker is the input that maps to 50% brightness.
  function limits(i) {
    return [
      [0, data.levels[2] - 1],
      [0.1, 3],
      [data.levels[0] + 1, 255],
    ][i];
  }
  function syncLevels() {
    const [lo, gamma, hi] = data.levels;
    const marks = [lo, lo + (hi - lo) * Math.pow(0.5, gamma), hi];
    levelKeys.forEach((id, i) => {
      const field = $(id),
        marker = levelMarkers[i],
        [min, max] = limits(i);
      if (document.activeElement !== field) field.value = i === 1 ? gamma.toFixed(2) : data.levels[i];
      field.min = min;
      field.max = max;
      marker.style.left = marks[i] / 2.55 + '%';
      marker.setAttribute('aria-valuemin', min);
      marker.setAttribute('aria-valuemax', max);
      marker.setAttribute('aria-valuenow', data.levels[i]);
    });
  }
  function setLevel(i, value, key) {
    const [min, max] = limits(i);
    change(() => {
      data.levels[i] = clamp(i === 1 ? Math.round(value * 100) / 100 : Math.round(value), min, max);
    }, key);
  }
  levelKeys.forEach((id, i) => {
    const marker = levelMarkers[i];
    numeric($(id), (v, key) => setLevel(i, v, key));
    marker.onkeydown = (e) => {
      const step = (e.shiftKey ? 10 : 1) * (i === 1 ? 0.01 : 1);
      const dir = i === 1 ? -1 : 1;
      const delta = { ArrowLeft: -dir, ArrowRight: dir, ArrowDown: -1, ArrowUp: 1 }[e.key];
      const [min, max] = limits(i);
      if (delta) setLevel(i, data.levels[i] + step * delta);
      else if (e.key === 'Home' || e.key === 'End') setLevel(i, e.key === 'Home' ? min : max);
      else return;
      e.preventDefault();
    };
    marker.ondblclick = () => setLevel(i, levelDefaults[i]);
    marker.onpointerdown = (e) => {
      if (e.button !== 0 || !e.isPrimary || $('tonePanelBody').disabled) return;
      marker.setPointerCapture(e.pointerId);
    };
    marker.onpointermove = (e) => {
      if (!marker.hasPointerCapture(e.pointerId)) return;
      const r = $('levelTrack').getBoundingClientRect();
      const raw = ((e.clientX - r.left) * 255) / r.width;
      const [lo, , hi] = data.levels;
      setLevel(i, i === 1 ? -Math.log2(clamp((raw - lo) / (hi - lo), 0.125, 1)) : raw, marker);
    };
    marker.onlostpointercapture = () => {
      gesture = null;
    };
  });
  let activeRegion = -1;
  regionLabels.forEach((label, i) => {
    const id = 'region' + i;
    slider('regionSliders', id, label, (v, key) =>
      change(() => {
        data.regions[i] = clamp(v, -100, 100);
      }, key),
    );
    const box = $(id).parentNode;
    box.onpointerenter = () => {
      activeRegion = i;
      draw();
    };
    box.onpointerleave = () => {
      activeRegion = -1;
      draw();
    };
  });
  const sum = (a) => round(a.reduce((n, v) => n + v, 0));
  const balanced = () => sum(row()) === 100 && row().every((v) => v >= 0);
  const channels = ['R', 'G', 'B'];
  function mixer() {
    for (const b of $('outputRow').children) b.setAttribute('aria-pressed', +b.dataset.ch === out);
    $('mixPreset').value = Object.keys(presets).find((k) => same(presets[k], data.mixer)) || 'custom';
    row().forEach((v, i) =>
      showSlider(
        'mix' + channels[i],
        v,
        lock.checked ? 0 : -200,
        lock.checked ? 100 : 200,
        lock.checked && i === out,
      ),
    );
    $('sum').textContent = '合计 ' + sum(row()) + '%';
    $('sum').classList.toggle('warn', sum(row()) !== 100);
    $('formula').textContent =
      channels[out] +
      '′ = ' +
      row()
        .map((v, i) => (v < 0 ? '− ' : i ? ' + ' : '') + round(Math.abs(v)) + '% ' + channels[i])
        .join(' ')
        .replaceAll('  ', ' ');
  }
  channels.forEach((c, i) =>
    slider(
      'mixInputs',
      'mix' + c,
      c + ' (%)',
      (v, key) =>
        change(() => {
          const a = row();
          if (lock.checked) {
            const other = 3 - out - i;
            a[i] = clamp(v, 0, 100);
            a[other] = Math.min(a[other], round(100 - a[i]));
            a[out] = round(100 - a[other] - a[i]);
          } else a[i] = clamp(v, -200, 200);
        }, key),
      colors[i + 1],
    ),
  );
  for (const b of $('outputRow').children)
    b.onclick = () => {
      out = +b.dataset.ch;
      if (!balanced()) lock.checked = false;
      mixer();
    };
  lock.onchange = () =>
    change(() => {
      if (!lock.checked) return;
      const a = row(),
        others = [0, 1, 2].filter((i) => i !== out);
      for (const i of others) a[i] = Math.max(0, a[i]);
      const total = a[others[0]] + a[others[1]];
      if (total > 100) {
        a[others[0]] = round((a[others[0]] * 100) / total);
        a[others[1]] = round(100 - a[others[0]]);
      }
      a[out] = round(Math.max(0, 100 - total));
    });
  function preset(name) {
    change(() => {
      data.mixer = structuredClone(presets[name]);
      lock.checked = balanced();
    });
  }
  $('mixPreset').onchange = (e) => preset(e.target.value);
  $('resetMixer').onclick = () => preset('identity');

  // Histogram of the rendered preview. Exclude black sky, never use it to fit the curve.
  let previous, hist;
  function image(img) {
    if (img === previous) return;
    previous = img;
    hist = null;
    if (img) {
      const c = document.createElement('canvas');
      const scale = 384 / Math.max(img.naturalWidth, img.naturalHeight);
      c.width = Math.max(1, Math.round(img.naturalWidth * scale));
      c.height = Math.max(1, Math.round(img.naturalHeight * scale));
      const ctx = c.getContext('2d');
      ctx.drawImage(img, 0, 0, c.width, c.height);
      const px = ctx.getImageData(0, 0, c.width, c.height).data;
      hist = Array.from({ length: 4 }, () => new Float32Array(256));
      for (let i = 0; i < px.length; i += 4) {
        const y = Math.round(0.2126 * px[i] + 0.7152 * px[i + 1] + 0.0722 * px[i + 2]);
        if (y < 4) continue;
        hist[0][y]++;
        for (let j = 0; j < 3; j++) hist[j + 1][px[i + j]]++;
      }
    }
    histogram();
    draw();
  }
  // The graph and curve editor share a single pass over a small display image.
  const graph = $('hist');
  const keys = [...$('histKeys').children];
  for (const key of keys)
    key.onclick = () => {
      key.setAttribute('aria-pressed', key.getAttribute('aria-pressed') !== 'true');
      histogram();
    };
  function histogram() {
    const w = graph.clientWidth,
      h = graph.clientHeight;
    if (!w || !h) return;
    const dpr = window.devicePixelRatio || 1;
    graph.width = w * dpr;
    graph.height = h * dpr;
    const ctx = graph.getContext('2d');
    ctx.scale(dpr, dpr);
    ctx.strokeStyle = '#ffffff19';
    ctx.lineWidth = 1;
    for (let i = 1; i < 4; i++) {
      ctx.beginPath();
      ctx.moveTo((w * i) / 4, 0);
      ctx.lineTo((w * i) / 4, h);
      ctx.moveTo(0, (h * i) / 4);
      ctx.lineTo(w, (h * i) / 4);
      ctx.stroke();
    }
    if (!hist) return;
    ctx.globalCompositeOperation = 'screen';
    const peak = Math.max(1, ...hist[1], ...hist[2], ...hist[3]);
    for (const key of keys) {
      if (key.getAttribute('aria-pressed') !== 'true') continue;
      const channel = +key.dataset.hist;
      ctx.beginPath();
      ctx.moveTo(0, h);
      hist[channel].forEach((value, i) =>
        ctx.lineTo((i / 255) * w, h - (h - 3) * Math.sqrt(value / peak)),
      );
      ctx.lineTo(w, h);
      ctx.fillStyle = colors[channel] + '67';
      ctx.strokeStyle = colors[channel] + 'ce';
      ctx.fill();
      ctx.stroke();
    }
  }
  new ResizeObserver(histogram).observe(graph);
  // Same Hermite slopes as grading.curve. Convert each span to cubic Bézier controls.
  function geometry() {
    const w = plot.clientWidth,
      h = plot.clientHeight;
    const x = (v) => 10 + ((w - 20) * v) / 255,
      y = (v) => h - 10 - ((h - 20) * v) / 255;
    return { w, h, x, y };
  }
  function draw() {
    if (!plot.clientWidth) return;
    const { w, h, x, y } = geometry(),
      dpr = window.devicePixelRatio || 1;
    plot.width = Math.round(w * dpr);
    plot.height = Math.round(h * dpr);
    const ctx = plot.getContext('2d');
    ctx.scale(dpr, dpr);
    if (hist) {
      const bins = hist[regional ? 0 : line],
        max = Math.max(1, ...bins);
      ctx.fillStyle = colors[regional ? 0 : line] + '35';
      bins.forEach((n, i) =>
        ctx.fillRect(x(i), y(0), Math.max(1, (w - 20) / 255), -(h - 28) * Math.sqrt(n / max)),
      );
    }
    ctx.strokeStyle = '#ffffff1e';
    ctx.beginPath();
    for (let i = 0; i <= 4; i++) {
      const v = (255 * i) / 4;
      ctx.moveTo(x(v), y(0));
      ctx.lineTo(x(v), y(255));
      ctx.moveTo(x(0), y(v));
      ctx.lineTo(x(255), y(v));
    }
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(x(0), y(0));
    ctx.lineTo(x(255), y(255));
    ctx.setLineDash([4, 4]);
    ctx.strokeStyle = '#ffffff66';
    ctx.stroke();
    ctx.setLineDash([]);
    if (regional && activeRegion >= 0) {
      ctx.fillStyle = '#9ac2ff20';
      ctx.fillRect(x((255 * (3 - activeRegion)) / 4), y(255), (w - 20) / 4, h - 20);
    }
    // Same four monotone knots as grading.regional_curve, composed before point curves.
    const p = regional
        ? [[0, 0], ...[32, 96, 159, 223].map((u, i) => [u, u + 0.28 * data.regions[3 - i]]), [255, 255]]
        : points(),
      s = p.slice(1).map(([u, v], i) => (v - p[i][1]) / (u - p[i][0]));
    const m = p.map((_, i) => {
      const a = s[i - 1],
        b = s[i];
      return i === 0 ? b : i === s.length ? a : a * b > 0 ? (2 * a * b) / (a + b) : 0;
    });
    ctx.beginPath();
    ctx.moveTo(x(0), y(p[0][1]));
    for (let i = 0; i < s.length; i++) {
      const [u, v] = p[i],
        [a, b] = p[i + 1],
        step = (a - u) / 3;
      ctx.bezierCurveTo(
        x(u + step),
        y(v + step * m[i]),
        x(a - step),
        y(b - step * m[i + 1]),
        x(a),
        y(b),
      );
    }
    ctx.strokeStyle = colors[regional ? 0 : line];
    ctx.lineWidth = 2;
    ctx.stroke();
    if (regional) return;
    p.forEach(([a, b], i) => {
      ctx.beginPath();
      ctx.arc(x(a), y(b), i === point ? 5 : 4, 0, Math.PI * 2);
      ctx.fillStyle = i === point ? colors[line] : '#191a20';
      ctx.fill();
      ctx.strokeStyle = i === point ? 'white' : colors[line];
      ctx.stroke();
    });
  }
  new ResizeObserver(draw).observe(plot);
  function curveUI() {
    const p = points();
    for (const b of $('curveChannels').children) {
      const group = b.dataset.line === 'regions';
      b.setAttribute('aria-pressed', regional ? group : +b.dataset.line === line);
      b.classList.toggle(
        'hasEdit',
        group ? data.regions.some(Boolean) : !same(data.curves[+b.dataset.line], straight()),
      );
    }
    $('curveX').disabled = point === 0 || point === p.length - 1;
    $('regionSliders').hidden = !regional;
    $('curvePanelBody').querySelector('.pointEdit').hidden = regional;
    plot.tabIndex = regional ? -1 : 0;
    plot.classList.toggle('regional', regional);
    plot.title = regional ? '拖动下方滑块调整四个明暗区域' : '单击加点，拖动调整，双击移除内部点';
    plot.setAttribute('aria-label', plot.title);
    if (document.activeElement !== $('curveX')) $('curveX').value = p[point][0];
    if (document.activeElement !== $('curveY')) $('curveY').value = p[point][1];
    draw();
  }
  for (const b of $('curveChannels').children)
    b.onclick = () => {
      regional = b.dataset.line === 'regions';
      if (!regional) line = +b.dataset.line;
      point = 0;
      curveUI();
    };
  $('resetCurve').onclick = () =>
    change(() => {
      if (regional) data.regions.fill(0);
      else data.curves[line] = straight();
      point = 0;
    });
  function move(x, y, key) {
    change(() => {
      const p = points();
      if (point > 0 && point < p.length - 1)
        p[point][0] = clamp(x, p[point - 1][0] + 1, p[point + 1][0] - 1);
      p[point][1] = clamp(y, 0, 255);
    }, key);
  }
  numeric($('curveX'), (x, key) => move(x, points()[point][1], key));
  numeric($('curveY'), (y, key) => move(points()[point][0], y, key));
  function add(x, y, key) {
    const p = points(),
      i = p.findIndex((a) => a[0] > x);
    if (p.length >= 16 || i <= 0 || x - p[i - 1][0] < 1 || p[i][0] - x < 1) return false;
    change(() => {
      point = i;
      p.splice(i, 0, [x, y]);
    }, key);
    return true;
  }
  function removePoint() {
    if (regional || $('curvePanelBody').disabled || point === 0 || point === points().length - 1)
      return;
    change(() => {
      points().splice(point, 1);
      point--;
    });
  }
  function nearPoint(u, v) {
    const { x, y } = geometry();
    const d = points().map(([a, b]) => Math.hypot(x(a) - x(u), y(b) - y(v)));
    const near = Math.min(...d);
    return near <= 12 ? d.indexOf(near) : -1;
  }
  plot.ondblclick = (event) => {
    if (regional || $('curvePanelBody').disabled) return;
    if (nearPoint(...coords(event)) === point) removePoint();
  };
  function coords(e) {
    const r = plot.getBoundingClientRect();
    return [
      clamp(Math.round(((e.clientX - r.left - 10) * 255) / (r.width - 20)), 0, 255),
      clamp(Math.round(((r.bottom - e.clientY - 10) * 255) / (r.height - 20)), 0, 255),
    ];
  }
  let pointer = null;
  plot.onpointerdown = (e) => {
    if (!e.isPrimary || e.button !== 0 || regional || $('curvePanelBody').disabled) return;
    const [u, v] = coords(e),
      near = nearPoint(u, v);
    if (near >= 0) {
      point = near;
      curveUI();
    } else if (!add(u, v, plot)) {
      notify('最多 16 个点，请避开已有点的输入位置', 2000);
      return;
    }
    pointer = e.pointerId;
    plot.setPointerCapture(pointer);
  };
  plot.onpointermove = (e) => {
    if (e.pointerId === pointer) move(...coords(e), plot);
  };
  plot.onlostpointercapture = () => {
    pointer = null;
    gesture = null;
  };
  plot.onkeydown = (e) => {
    if (regional || $('curvePanelBody').disabled) return;
    const deltas = { ArrowDown: [0, -1], ArrowUp: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] };
    if (e.key === 'Delete' || e.key === 'Backspace') removePoint();
    else if (deltas[e.key]) {
      const [x, y] = points()[point],
        [dx, dy] = deltas[e.key],
        step = e.shiftKey ? 10 : 1;
      move(x + step * dx, y + step * dy);
    } else return;
    e.preventDefault();
  };
  const format = 'MoonPalette-grade-1';
  $('saveGrade').onclick = () => {
    // Save the actual controls, including a paused grade, never a temporary wheel preview.
    const preset = { format, grade: data, appearance: appearanceHistory.preset() };
    save(
      new Blob([JSON.stringify(preset, null, 2)], { type: 'application/json' }),
      'MoonPalette-后期预设.json',
    );
  };
  $('loadGrade').onclick = () => $('gradeFile').click();
  function parse(obj) {
    const v = obj?.format === format ? obj.grade : obj;
    const list = (a, n, fn) => Array.isArray(a) && a.length === n && a.every(fn);
    const within = (n, l, h) => Number.isFinite(n) && n >= l && n <= h;
    const validCurve = (a) =>
      Array.isArray(a) &&
      within(a.length, 2, 16) &&
      a.every(
        (p, i) =>
          list(p, 2, (t) => within(t, 0, 255)) && (i === 0 ? p[0] === 0 : p[0] - a[i - 1][0] >= 1),
      ) &&
      a.at(-1)[0] === 255;
    const result = { ...neutral(), ...v };
    if (
      !v ||
      typeof v !== 'object' ||
      Array.isArray(v) ||
      Object.keys(v).some((k) => !Object.hasOwn(neutral(), k)) ||
      !list(
        result.wheels,
        3,
        (a) =>
          list(a, 3, Number.isFinite) &&
          within(a[0], 0, 360) &&
          within(a[1], 0, 100) &&
          within(a[2], -100, 100),
      ) ||
      !list(result.hsl, 8, (a) => list(a, 3, (t) => within(t, -100, 100))) ||
      !list(result.balance, 4, (a) => list(a, 3, (t) => within(t, -100, 100))) ||
      !within(result.blending, 0, 100) ||
      !within(result.pivot, -100, 100) ||
      typeof result.preserve_luma !== 'boolean' ||
      !list(result.regions, 4, (v) => within(v, -100, 100)) ||
      !list(result.levels, 3, Number.isFinite) ||
      !within(result.levels[0], 0, 254) ||
      !within(result.levels[1], 0.1, 3) ||
      !within(result.levels[2], result.levels[0] + 1, 255) ||
      !list(result.mixer, 3, (a) => list(a, 3, (t) => within(t, -200, 200))) ||
      !list(result.curves, 4, validCurve) ||
      Object.keys(tones).some((k) => !within(result[k], -100, 100))
    )
      throw Error();
    return result;
  }
  function applyAdjustments(grade, appearance) {
    change(
      () => {
        if (appearance) appearanceHistory.apply(appearance);
        restore(grade);
      },
      null,
      appearance,
    );
  }
  $('gradeFile').onchange = async (e) => {
    const file = e.target.files[0];
    e.target.value = '';
    if (!file) return;
    try {
      if (file.size > 65536) throw Error();
      const fileData = JSON.parse(await file.text());
      const next = parse(fileData);
      // Legacy presets contain only the grade. Validate the whole file before
      // enabling the controls or touching history, even when the current mode
      // cannot use all the saved adjustments.
      const appearance =
        fileData.format === format && Object.hasOwn(fileData, 'appearance')
          ? appearanceHistory.parse(fileData.appearance)
          : null;
      if (unavailable) return;
      const bypass = !enabled.checked;
      enabled.checked = true;
      applyAdjustments(next, appearance);
      if (bypass) edit();
    } catch {
      notify('无法载入，请检查 MoonPalette 后期预设的格式、配色和参数范围。');
    }
  };
  return {
    presets,
    parse,
    neutral,
    snapshot: () => structuredClone({ data, undo, redo, enabled: enabled.checked }),
    resume(snapshot) {
      const saved = structuredClone(snapshot);
      undo = saved.undo;
      redo = saved.redo;
      enabled.checked = saved.enabled;
      restore(saved.data);
    },
    mixerKey: (matrix) => Object.keys(presets).find((k) => same(presets[k], matrix)) || 'custom',
    applyColor({ palette, invert, order, grade }) {
      applyAdjustments(parse(grade), { palette, invert, order });
    },
    preset,
    auditioning: () => mutedWheel >= 0,
    wheelDrag: () => wheels.drag(),
    value(preview = false) {
      const grade = enabled.checked ? structuredClone(data) : neutral();
      // A held eye only changes the preview. Never alter saved recipes or undo.
      if (preview && mutedWheel >= 0) grade.wheels[mutedWheel] = [0, 0, 0];
      // Leave untouched extensions out of requests so an older running service can
      // still open and export photographs after a frontend refresh.
      const defaults = neutral();
      for (const k of ['hsl', 'wheels', 'balance', 'blending', 'pivot', 'preserve_luma'])
        if (same(grade[k], defaults[k])) delete grade[k];
      if (!grade.whites) delete grade.whites;
      if (!grade.blacks) delete grade.blacks;
      if (!grade.regions.some(Boolean)) delete grade.regions;
      if (same(grade.levels, levelDefaults)) delete grade.levels;
      return grade;
    },
    restore,
    controls,
    image,
    clear,
    modified,
    summary,
  };
}

// Both the three-way and detail views operate on the same three controls.
// The wheel coordinates use degrees counterclockwise from red, with radius
// measured in saturation units. Gesture constraints never round the origin.
function mountWheels({ ranges, read, write, end, focus, mute }) {
  const group = document.getElementById('wheelGroup');
  const views = document.getElementById('wheelViews');
  const readout = document.getElementById('wheelReadout');
  const inputs = document.getElementById('wheelInputs');
  const zone = document.getElementById('wheelZone');
  const values = document.getElementById('wheelValues');
  const radians = (h) => (h * Math.PI) / 180;
  const wrap = (h) => ((Math.round(h) % 360) + 360) % 360;
  const limit = (s) => Math.min(100, Math.max(0, Math.round(s)));
  const eyeIcon =
    '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M2 12Q12 -3 22 12Q12 27 2 12Z"/><circle cx="12" cy="12" r="3"/><path class="slash" d="M3 3l18 18"/></svg>';
  const allIcon =
    '<svg aria-hidden="true" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.6" fill="none"><circle cx="12" cy="7" r="5"/><circle cx="6.8" cy="16" r="5"/><circle cx="17.2" cy="16" r="5"/></svg>';
  let motion = null;
  let detail = -1,
    active = 1,
    hovered = -1,
    holding = -1,
    dragging = -1;
  const expanded = [false, true];
  function disclose() {
    inputs.hidden = !expanded[+(detail >= 0)];
    for (const light of group.querySelectorAll('.wheelLight'))
      light.hidden = detail >= 0 && !inputs.hidden;
    readout.setAttribute('aria-expanded', !inputs.hidden);
    readout.title = (inputs.hidden ? '展开' : '收起') + '色相、饱和度与明度数值';
  }
  readout.onclick = () => {
    expanded[+(detail >= 0)] = inputs.hidden;
    disclose();
  };
  function view(i) {
    detail = i;
    group.classList.toggle('detail', i >= 0);
    for (const button of views.children)
      button.setAttribute('aria-pressed', Number(button.dataset.view) === i);
    items.forEach(({ box }, j) => {
      box.hidden = i >= 0 && i !== j;
    });
    hovered = -1;
    disclose();
    focus(i < 0 ? active : i);
  }
  ['三色轮', ...ranges].forEach((label, j) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.view = j - 1;
    button.title = j ? '单独调整' + label : '同时调整三个色轮';
    button.innerHTML = (j ? '<span aria-hidden="true"></span>' : allIcon) + label;
    button.setAttribute('aria-pressed', !j);
    button.onclick = () => view(j - 1);
    views.append(button);
  });
  function showValues(i) {
    const [h, s, l] = read(i);
    zone.textContent = ranges[i];
    zone.style.setProperty('--swatch', 'hsl(' + h + ' ' + s + '% 59%)');
    values.textContent =
      'H ' + Math.round(h) + '°   S ' + Math.round(s) + '   L ' + (l > 0 ? '+' : '') + Math.round(l);
  }
  function releaseEye() {
    if (holding < 0) return;
    items[holding].eye.setAttribute('aria-pressed', 'false');
    holding = -1;
    mute(-1);
  }
  function holdEye(i) {
    if (holding >= 0 || !read(i).slice(1).some(Boolean)) return;
    holding = i;
    items[i].eye.setAttribute('aria-pressed', 'true');
    mute(i);
  }
  function nudge(event, i) {
    if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
    const { disc } = items[i];
    if (disc.matches(':disabled')) return;
    event.preventDefault();
    const [h, s, l] = read(i),
      step = event.shiftKey ? 10 : 1;
    const dh = (event.key === 'ArrowLeft') - (event.key === 'ArrowRight');
    const ds = (event.key === 'ArrowUp') - (event.key === 'ArrowDown');
    write(i, [dh ? wrap(h + dh * step) : h, ds ? limit(s + ds * step) : s, l], disc);
  }
  function bindDisc(disc, i) {
    let drag;
    function pick(e) {
      const [h, s, l] = read(i);
      const fine = e.altKey ? 0.16 : 1;
      drag.x += (e.clientX - drag.lastX) * fine;
      drag.y -= (e.clientY - drag.lastY) * fine;
      drag.lastX = e.clientX;
      drag.lastY = e.clientY;
      const { x, y, r } = drag;
      const distance = Math.hypot(x, y);
      const hueOnly = drag.rim || e.ctrlKey || e.metaKey;
      // A handle grabbed along its spoke stays on that hue until dragged away.
      if (drag.snap && Math.abs(y * drag.cos - x * drag.sin) > 4) drag.snap = false;
      const radial = !hueOnly && (e.shiftKey || drag.snap);
      const angle = radial || distance < 0.5 ? h : wrap((Math.atan2(y, x) * 180) / Math.PI);
      const magnitude = radial ? x * Math.cos(radians(h)) + y * Math.sin(radians(h)) : distance;
      const saturation = hueOnly ? s : limit((100 * magnitude) / r);
      if (h !== angle || s !== saturation) write(i, [angle, saturation, l], disc);
    }
    disc.onpointerdown = (e) => {
      if (!e.isPrimary || e.button !== 0 || disc.matches(':disabled') || dragging >= 0) return;
      e.preventDefault();
      disc.focus({ preventScroll: true });
      focus(i);
      const [h, s] = read(i);
      const rect = disc.getBoundingClientRect(),
        r = rect.width / 2;
      const x = e.clientX - rect.left - r,
        y = rect.top + r - e.clientY;
      const cos = Math.cos(radians(h)),
        sin = Math.sin(radians(h));
      const hx = (r * cos * s) / 100,
        hy = (r * sin * s) / 100;
      const rim = !!e.target.closest('.hueGrip');
      const grabbed = !rim && Math.hypot(x - hx, y - hy) < (e.pointerType === 'touch' ? 10 : 6);
      const relative = grabbed || (e.altKey && !rim);
      drag = {
        id: e.pointerId,
        lastX: e.clientX,
        lastY: e.clientY,
        r,
        rim,
        x: relative ? hx : x,
        y: relative ? hy : y,
        snap: grabbed && s > 0 && !e.ctrlKey && !e.metaKey,
        cos,
        sin,
      };
      dragging = i;
      motion = drag;
      disc.classList.add('dragging');
      disc.setPointerCapture(e.pointerId);
      if (!relative && !rim) pick(e);
    };
    disc.onpointermove = (e) => {
      if (drag?.id === e.pointerId) pick(e);
    };
    disc.onpointercancel = disc.onlostpointercapture = (e) => {
      if (drag?.id !== e.pointerId) return;
      drag = null;
      motion = null;
      dragging = -1;
      disc.classList.remove('dragging');
      end();
      showValues(active);
    };
    disc.ondblclick = () => write(i, [0, 0, read(i)[2]]);
    disc.onkeydown = (e) => {
      if (e.key === 'Home') {
        e.preventDefault();
        write(i, [0, 0, 0]);
      } else if (!e.altKey || hovered < 0 || hovered === i) nudge(e, i);
    };
    disc.onkeyup = disc.onblur = end;
    disc.onclick = (e) => {
      if (!e.detail) view(detail === i ? -1 : i);
    };
  }
  const items = ranges.map((label, i) => {
    const box = document.createElement('div');
    box.className = 'wheelUnit';
    box.dataset.zone = i;
    box.innerHTML =
      '<div class="wheelHead"><button type="button" class="wheelLabel">' +
      label +
      '</button>' +
      '<button type="button" class="wheelEye" aria-pressed="false">' +
      eyeIcon +
      '</button></div>' +
      '<button type="button" class="wheelFace"><span class="wheelRay"><span class="hueGrip"></span></span><i></i></button>' +
      '<input class="wheelLight" type="range" min="-100" max="100" step="1">';
    group.append(box);
    const [title, eye, disc] = box.querySelectorAll('button');
    const light = box.querySelector('input');
    const dot = disc.querySelector('i');
    title.title = '切换' + label + '单轮与三色轮视图';
    title.onclick = () => view(detail === i ? -1 : i);
    eye.title = '按住暂时关闭' + label + '调色';
    eye.setAttribute('aria-label', eye.title);
    eye.onpointerdown = (e) => {
      if (!e.isPrimary || e.button !== 0 || eye.matches(':disabled')) return;
      e.preventDefault();
      eye.setPointerCapture(e.pointerId);
      holdEye(i);
    };
    eye.onkeydown = (e) => {
      if (e.key === ' ' || e.key === 'Enter') {
        e.preventDefault();
        holdEye(i);
      }
    };
    eye.onkeyup =
      eye.onblur =
      eye.onpointerup =
      eye.onpointercancel =
      eye.onlostpointercapture =
        () => {
          if (holding === i) releaseEye();
        };
    disc.title =
      '拖动选色，外圈手柄只调色相。Shift 只调饱和度，⌘ / Ctrl 只调色相，Option / Alt 微调。双击清除着色。';
    disc.querySelector('.hueGrip').title = '拖动只调色相';
    disc.setAttribute('aria-controls', 'wheelInputs');
    bindDisc(disc, i);
    light.title = label + '明度 · 双击归零';
    light.setAttribute('aria-label', label + '明度');
    light.oninput = () => write(i, [read(i)[0], read(i)[1], +light.value], light);
    light.onchange = end;
    light.ondblclick = () => write(i, [read(i)[0], read(i)[1], 0]);
    box.onpointerenter = () => {
      hovered = i;
      if (dragging < 0) showValues(i);
    };
    box.onpointerleave = () => {
      hovered = -1;
      if (dragging < 0) showValues(active);
    };
    return { box, disc, eye, light, dot };
  });
  window.addEventListener('blur', releaseEye);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) releaseEye();
  });
  document.addEventListener('keydown', (event) => {
    if (
      hovered < 0 ||
      !event.altKey ||
      event.defaultPrevented ||
      event.target.matches('input,select,textarea')
    )
      return;
    if (items[hovered].disc.getClientRects().length) nudge(event, hovered);
  });
  document.addEventListener('keyup', (event) => {
    if (event.key.startsWith('Arrow') && hovered >= 0) end();
  });
  disclose();
  return {
    drag: () => motion,
    sync(i) {
      active = i;
      showValues(i);
      items.forEach(({ box, disc, eye, light, dot }, j) => {
        const [h, s, l] = read(j),
          angle = radians(h);
        const label = ranges[j] + ' · 色相 ' + h + '°，饱和度 ' + s + '，明度 ' + l;
        disc.setAttribute('aria-label', label);
        disc.style.setProperty('--angle', -h + 'deg');
        disc.style.setProperty('--ray', s + '%');
        box.classList.toggle('activeWheel', j === i);
        box.classList.toggle('tinted', s > 0 || l !== 0);
        light.value = l;
        dot.style.left = 50 + (Math.cos(angle) * s) / 2 + '%';
        dot.style.top = 50 - (Math.sin(angle) * s) / 2 + '%';
        dot.style.background = 'hsl(' + h + ' ' + s + '% 55%)';
      });
    },
  };
}
