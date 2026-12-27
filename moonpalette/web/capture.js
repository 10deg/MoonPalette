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
