// Keep look settings separate from input decoding, framing and orientation.
const discAnalysis = {auto_align:true, remove_sky:true, protect:true, use_anchor:true, spatial:true, gradient:'auto'};
function discLook(settings) {
  const keys = ['palette', 'order', 'invert', 'sigma', 'auto_sigma', 'stretch',
    'strength', 'saturation', 'defringe', 'limb_mode', 'grade', ...Object.keys(discAnalysis)];
  return Object.fromEntries(keys.filter((k) => k in settings).map((k) => [k, settings[k]]));
}

function inactiveDiscs(bank, number) {
  if (!(number > 0)) return [];
  return Object.entries(bank)
    .filter(([id]) => +id > 0 && +id !== number)
    .map(([id, state]) => ({ ...state.look, moon_index: +id }));
}

// The raster contains stable IDs in oriented preview coordinates. The overlay
// never enters an image buffer used by export, calibration or the histogram.
class DiscPicker {
  constructor(stage, select, redraw) {
    this.bar = document.createElement('div');
    this.bar.id = 'discBar';
    this.bar.hidden = true;
    this.bar.innerHTML =
      '<select aria-label="选择处理的月盘"></select><label><input type="checkbox" checked>显示蒙版</label>';
    stage.append(this.bar);
    this.choice = this.bar.querySelector('select');
    this.toggle = this.bar.querySelector('input');
    this.choice.onchange = () => select(+this.choice.value);
    this.toggle.onchange = redraw;
    for (const type of ['pointerdown', 'dblclick', 'wheel'])
      this.bar.addEventListener(type, (event) => event.stopPropagation());
    let start;
    stage.addEventListener('pointerdown', (e) => {
      start = e.button === 0 && e.isPrimary && !e.target.closest('#divider,button') ? e : null;
    });
    stage.addEventListener('pointermove', (e) => {
      if (start && Math.hypot(e.clientX - start.clientX, e.clientY - start.clientY) > 4) start = null;
    });
    stage.addEventListener('pointerup', (e) => {
      if (!start || start.pointerId !== e.pointerId || this.choice.disabled || !this.visible()) return;
      start = null;
      const r = stage.getBoundingClientRect();
      const x = e.clientX - r.left, y = e.clientY - r.top;
      for (const panel of this.panels) {
        if (x < panel.x || x >= panel.right || y < panel.y || y >= panel.bottom) continue;
        const point = panel.inverse.transformPoint({ x, y });
        const marker = this.markers.find((m) =>
          Math.hypot(m.x - point.x, m.y - point.y) * panel.scale <= 15);
        if (marker) return select(marker.id);
        if (point.x < 0 || point.x >= this.mask.width || point.y < 0 || point.y >= this.mask.height) continue;
        const id = this.ids[Math.floor(point.y) * this.mask.width + Math.floor(point.x)];
        if (id) return select(id);
      }
    });
    this.panels = [];
  }

  sync(report, image, blocked) {
    const count = report?.detected_moons;
    this.bar.hidden = !count;
    this.choice.disabled = blocked;
    if (!count) {
      this.mask = this.source = this.ids = null;
      this.toggle.checked = true;
      return;
    }
    const selected = report.settings.moon_index;
    const adjusted = new Set((report.settings.moon_edits ?? []).map((edit) => edit.moon_index));
    const signature = [count, ...adjusted].join(',');
    if (this.signature !== signature) {
      this.signature = signature;
      this.adjusted = adjusted;
      this.source = null;
      this.choice.replaceChildren(new Option('统一处理 · 全部 ' + count + ' 个', 0));
      for (let n = 1; n <= count; n++)
        this.choice.add(new Option('逐个处理 · 月盘 ' + n + (adjusted.has(n) ? ' ✓' : ''), n));
    }
    this.choice.value = selected;
    this.toggle.parentElement.hidden = !selected;
    if (!selected || !image) {
      this.mask = this.source = this.ids = null;
      this.toggle.checked = true;
      return;
    }
    if (this.source === image.src && selected === this.selected) return;
    this.selected = selected;
    this.source = image.src;
    const canvas = document.createElement('canvas');
    const w = canvas.width = image.width, h = canvas.height = image.height;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(image, 0, 0);
    const pixels = ctx.getImageData(0, 0, w, h);
    const ids = new Uint8Array(w * h);
    const positions = Array.from({ length: count }, (_, i) => ({ id: i + 1, x: 0, y: 0, area: 0 }));
    const tint = [59, 228, 216, 73], other = [95, 140, 255, 54];
    for (let i = 0; i < ids.length; i++) {
      const id = ids[i] = pixels.data[i * 4];
      const marker = positions[id - 1];
      if (!marker) {
        pixels.data[i * 4 + 3] = 0;
        continue;
      }
      marker.x += i % w;
      marker.y += Math.floor(i / w);
      marker.area++;
      if (adjusted.has(id)) pixels.data[i * 4 + 3] = 0;
      else pixels.data.set(id === selected ? tint : other, i * 4);
    }
    ctx.putImageData(pixels, 0, 0);
    this.mask = canvas;
    this.ids = ids;
    this.markers = positions.filter((m) => m.area).map((m) => ({
      id: m.id, x: m.x / m.area, y: m.y / m.area,
    }));
  }

  visible() {
    return this.mask && !this.bar.hidden && this.toggle.checked;
  }

  draw(ctx, [left, top, width, height], x, y, right, bottom) {
    if (!this.visible()) return;
    ctx.save();
    ctx.translate(left, top);
    const scale = width / this.mask.width;
    ctx.scale(scale, height / this.mask.height);
    ctx.drawImage(this.mask, 0, 0);
    const dpr = window.devicePixelRatio || 1;
    const transform = new DOMMatrix().scale(1 / dpr).multiply(ctx.getTransform());
    this.panels.push({ x, y, right, bottom, scale, inverse: transform.inverse() });
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.font = 'bold 14px system-ui';
    for (const marker of this.markers) {
      const pos = transform.transformPoint(marker);
      const selected = marker.id === this.selected;
      ctx.beginPath();
      ctx.arc(pos.x, pos.y, 14, 0, Math.PI * 2);
      ctx.fillStyle = selected ? '#55e5d1' : '#1d2c42';
      ctx.fill();
      ctx.strokeStyle = this.adjusted.has(marker.id) ? '#55e5d1' : '#ecfaff';
      ctx.lineWidth = 1.5;
      ctx.stroke();
      ctx.fillStyle = selected ? '#0d272a' : '#fff';
      ctx.fillText(marker.id, pos.x, pos.y);
    }
    ctx.restore();
  }
}
