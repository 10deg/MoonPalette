'use strict';

// Observing log for this specific exposure. Keep date-only user files untimed.
const demoCapture = Object.freeze({
  time: '2026-11-24T22:55:00',
  tz: '+08:00',
  lat: 31.23,
  lon: 121.47,
  elevation: 0,
  timeSource: '实拍示例观测记录',
});

// Confirm each suspect exposure before replacing the active workspace.
function importChoice(file, data, id, title, description, choices) {
  const dialog = document.createElement('dialog');
  dialog.id = id;
  dialog.className = 'importCheck';
  dialog.setAttribute('aria-labelledby', 'importTitle');
  dialog.innerHTML = '<strong id="importTitle"></strong><img alt="处理前原图"><b></b><p></p><div></div>';
  dialog.querySelector('strong').textContent = title;
  dialog.querySelector('img').src = data.before;
  dialog.querySelector('b').textContent = file.name;
  dialog.querySelector('p').textContent = description;
  const actions = dialog.querySelector('div');
  for (const [value, text] of Object.entries({ cancel: '取消', ...choices })) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = text;
    button.onclick = () => dialog.close(value);
    actions.append(button);
  }
  actions.firstChild.autofocus = true;
  actions.lastChild.className = 'primary';
  document.body.append(dialog);
  const result = new Promise((resolve) => {
    dialog.onclose = () => {
      dialog.remove();
      resolve(dialog.returnValue || 'cancel');
    };
  });
  dialog.showModal();
  return result;
}

async function confirmEclipse(file, data) {
  if (data.eclipse !== 'blood') return true;
  const action = await importChoice(file, data, 'eclipseCheck', '疑似血月',
    '自动校色和饱和度增强可能改变月食原有的红色。低空或偏暖的照片也可能触发提示。是否继续处理？',
    { continue: '继续处理' });
  return action === 'continue';
}

async function processingChoice(file, data, post, batch = false) {
  if (data.monochrome && !post) {
    const choice = await importChoice(file, data, 'monoCheck', '检测到黑白素材',
      '这张照片没有可用的色差信息，彩月增强无法恢复原始颜色。是否切换到仅后期，直接调整明暗和色调？' +
        (batch ? ' 切换会应用于工作区的所有照片。' : ''),
      { color: '继续彩月处理', post: '切换到仅后期' });
    if (choice === 'cancel') return null;
    post = choice === 'post';
  }
  let moon_index = -1;
  if (data.detected_moons > 1) {
    const choice = await importChoice(file, data, 'discCheck', '检测到 ' + data.detected_moons + ' 个月盘',
      '全部统一处理会对所有月盘使用同一组参数。逐个处理会分别记住每个月盘的调整，支持合并成片或逐盘导出。',
      { all: '全部统一处理', single: '逐个处理' });
    if (choice === 'cancel') return null;
    moon_index = choice === 'single' ? 1 : 0;
  }
  return { post, moon_index };
}

// Specialist pages and reference pickers use the same preflight as the studio.
async function inspectFile(file) {
  const response = await fetch('/inspect', {
    method: 'POST',
    headers: { 'X-Settings': '{}' },
    body: file,
  });
  const data = await response.json();
  if (!response.ok) throw Error(data.error || '无法读取照片');
  if (!await confirmEclipse(file, data)) throw Error('已取消处理疑似血月照片');
  return data;
}

async function fileCapture(file, localOffset = '+08:00') {
  const data = await inspectFile(file);
  return data.capture || captureTime(file.name, localOffset);
}

// Parse wall time without consulting the browser's locale or time zone.
// WinJUPOS timestamps are universal time, with a decimal fraction of a minute.
function captureTime(filename, localOffset = '+08:00') {
  const name = filename
    .normalize('NFKC')
    .replace(/[‐‑‒–—−]/g, '-')
    .replace(/\.(?:tiff?|png|jpe?g)$/i, '');
  const date =
    /(?:^|[^\d])(20\d\d)(?:[-_. /年]+(\d{1,2})[-_. /月]+(\d{1,2})[-_. T/日]+|(\d{2})(\d{2})[-_. T/]*)(?=\d)/gi;
  for (const match of name.matchAll(date)) {
    const y = +match[1],
      m = +(match[2] || match[4]),
      d = +(match[3] || match[5]);
    const day = new Date(Date.UTC(y, m - 1, d));
    if (y > 2050 || day.getUTCMonth() !== m - 1 || day.getUTCDate() !== d) continue;
    const tail = name.slice(match.index + match[0].length);
    const win = /^(\d\d)(\d\d)(?:[.,](\d{1,3})|_(\d))(?!\d)/.exec(tail);
    const clock =
      win ||
      /^(\d{1,2})[-_. :时h]+(\d{1,2})(?:[-_. :分m]+(\d{1,2})[秒s]?|(?![-_. :分m]+\d))(?!\d)/i.exec(
        tail,
      ) ||
      /^(\d\d)(\d\d)(\d\d)?(?!\d)/.exec(tail);
    if (!clock) continue;
    const hours = +clock[1],
      minutes = +clock[2];
    const seconds = win
      ? Math.round(Number('0.' + (clock[3] || clock[4])) * 60)
      : Number(clock[3] || 0);
    if (hours > 23 || minutes > 59 || (seconds > 59 && !win)) continue;
    const utc = !!win || /^[-_. ]*(?:UTC|UT|Z)(?![a-z])/i.test(tail.slice(clock[0].length));
    day.setUTCHours(hours, minutes, seconds);
    if (day.getUTCFullYear() > 2050) continue;
    return {
      time: day.toISOString().slice(0, 19),
      tz: utc ? '+00:00' : localOffset,
      timeSource: win ? 'WinJUPOS · UTC' : utc ? '文件名 · UTC' : '文件名',
    };
  }
  return null;
}
