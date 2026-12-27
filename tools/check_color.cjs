// Run with the two real TIFFs in the project root and a dedicated studio service.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const out = process.argv[2];
if (!out) throw Error('Provide a directory for the walkthrough screenshots');
fs.mkdirSync(out, { recursive: true });
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM });
  try {
    const p = await browser.newPage({ viewport: { width: 1258, height: 882 }, acceptDownloads: true });
    const errors = [];
    p.on('pageerror', (e) => errors.push(String(e)));
    p.setDefaultTimeout(20000);
    const click = (s) => p.locator(s).click();
    const ready = () => p.locator('#export:enabled').waitFor();
    const wait = () =>
      p.evaluate(() => Promise.allSettled(document.getAnimations().map((a) => a.finished)));
    const shot = async (n) => {
      await wait();
      await p.screenshot({ path: path.join(out, n + '.png') });
    };
    const set = async (id, value) => {
      await p.fill('#' + id, String(value));
      await p.press('#' + id, 'Enter');
      await ready();
    };
    const upload = async (files) => {
      const [chooser] = await Promise.all([p.waitForEvent('filechooser'), click('#import')]);
      const loaded = p.waitForResponse((r) => r.url().includes('/inspect?'));
      await chooser.setFiles(files);
      await loaded;
      await ready();
    };
    const config = () => p.evaluate(() => options());
    const gallery = () => p.locator('#confirm:enabled').waitFor();
    const nov = '2026-11-24.tif',
      may = '2026-05-31.tif';
    await p.goto('http://127.0.0.1:' + Number(process.env.MOON_PORT || 9089));
    await p.locator('#welcome').waitFor();
    assert.equal(await p.title(), 'MoonPalette 彩月调色盘 ©10deg');
    assert.equal(await p.getAttribute('#projectHome', 'href'), 'https://github.com/10deg/MoonPalette');
    assert.equal(await p.getAttribute('#projectHome', 'target'), '_blank');
    assert.equal((await p.innerText('#sample')).trim(), '试用示例文件');
    for (const name of [
      '2024-11-24-22-20-11.tif',
      'moon_20241124222011.tif',
      '2024_11_24 22.20.11.tif',
      '20241124_222011.tif',
      '2024-11-24T22:20:11.tif',
      '2024年11月24日22时20分11秒.tif',
      '2024–11–24 22-20-11_001.tif',
      '2024.11.24-22_20_11-Moon.tif',
    ]) {
      assert.equal(
        await p.evaluate((name) => captureTime(name).time, name),
        '2024-11-24T22:20:11',
        name,
      );
    }
    for (const name of [
      nov,
      may,
      '2025-02-29-03-45-21.tif',
      '2024-11-24-22-63-11.tif',
      '2024-11-24-2420.2-L.tif',
      '2024-11-24-22-20-67.tif',
    ]) {
      assert.equal(await p.evaluate((name) => captureTime(name), name), null, name);
    }
    for (const separator of ['.', ',', '_']) {
      const name = '2026-05-31-1420' + separator + '5-L.tif';
      const value = await p.evaluate((name) => captureTime(name), name);
      assert.equal(value.time + value.tz, '2026-05-31T14:20:30+00:00');
    }
    const rollover = await p.evaluate(() => captureTime('2024-12-31-2359.999.tif'));
    assert.equal(rollover.time + rollover.tz, '2025-01-01T00:00:00+00:00');
    await click('#sample');
    await ready();
    assert.deepEqual(await p.evaluate(() => [active().size, active().report.method]), [
      [1024, 993],
      'lroc',
    ]);
    assert.equal(await p.evaluate(() => active().report.settings.when), '2026-11-24T22:55:00+08:00');
    assert.ok(await p.isVisible('#geo'));
    await click('#direction');
    for (const mode of ['zenith', 'celestial', 'original']) {
      await click('[data-orientation=' + mode + ']');
      await ready();
      assert.equal(await p.evaluate(() => active().report.settings.orientation), mode);
      assert.ok(!(await p.evaluate(() => active().report.orientation.warning)));
    }
    await p.keyboard.press('Escape');
    // Keep both TIFFs unchanged and give the browser alternate capture names.
    const dir = fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'moon-captures-'));
    const names = ['2024-11-24-22-20-11.tif', '2026-05-31-1420.5-L-Moon.tif'];
    const aliases = names.map((name) => path.join(dir, name));
    try {
      [nov, may].forEach((source, i) => fs.symlinkSync(path.resolve(source), aliases[i]));
      await upload(aliases);
      const observed = () => p.evaluate(() => photos.map((photo) => photo.report.settings.when));
      assert.deepEqual(await observed(), ['2024-11-24T22:20:11+08:00', '2026-05-31T14:20:30+00:00']);
      await click('#geo');
      await click('#sameSite');
      await click('#confirm');
      await ready();
      assert.equal((await observed())[1], '2026-05-31T22:20:30+08:00');
      await click('#geo');
      assert.match(await p.locator('.captureSource').last().textContent(), /WinJUPOS/);
      await click('#sameSite');
      await p.locator('[name=tz]').nth(1).fill('+0');
      assert.equal(await p.locator('[name=time]').nth(1).inputValue(), '2026-05-31T14:20:30');
      await click('#cancel');
    } finally {
      for (const file of aliases) if (fs.existsSync(file)) fs.unlinkSync(file);
      fs.rmdirSync(dir);
    }
    await upload(nov);
    for (const id of ['wheel', 'hsl', 'balance', 'mixer']) {
      await click('#' + id + 'Panel .fold');
      await wait();
    }
    await p.selectOption('#mixPreset', 'gentle');
    await ready();
    assert.equal(await p.locator('.wheelFace:visible').count(), 3);
    assert.equal(await p.locator('.wheelLight:visible').count(), 3);
    const shade = p.locator('#wheelGroup [data-zone="0"]');
    const shadow = async () => (await config()).grade.wheels?.[0] || [0, 0, 0];
    async function moveHandle(selector, dx, dy, modifier) {
      const handle = shade.locator(selector);
      await handle.scrollIntoViewIfNeeded();
      const rect = await handle.boundingBox();
      const x = rect.x + rect.width / 2,
        y = rect.y + rect.height / 2;
      if (modifier) await p.keyboard.down(modifier);
      await p.mouse.move(x, y);
      await p.mouse.down();
      await p.mouse.move(x + dx, y + dy, { steps: 6 });
      await p.mouse.up();
      if (modifier) await p.keyboard.up(modifier);
      await ready();
    }
    await moveHandle('.wheelFace i', 20, 0);
    const initialTint = await shadow();
    assert.ok(initialTint[1] > 20);
    await click('#undoGrade');
    await ready();
    assert.deepEqual(await shadow(), [0, 0, 0]);
    await click('#redoGrade');
    await ready();
    await moveHandle('.wheelFace i', 10, 16, 'Shift');
    assert.equal((await shadow())[0], initialTint[0]);
    const saturation = (await shadow())[1];
    await moveHandle('.wheelFace i', -15, 20, 'Control');
    assert.equal((await shadow())[1], saturation);
    const hue = (await shadow())[0];
    await moveHandle('.hueGrip', -32, 24);
    assert.equal((await shadow())[1], saturation);
    assert.notEqual((await shadow())[0], hue);
    await shade.locator('.wheelLight').press('ArrowRight');
    await ready();
    const savedTint = await shadow();
    assert.equal(savedTint[2], 1);
    await shade.locator('.wheelEye').hover();
    await p.mouse.down();
    await p.waitForFunction(() => post.auditioning() && !updating && !timer);
    assert.deepEqual(await shadow(), savedTint);
    assert.equal(await p.evaluate(() => active().report.settings.grade.wheels[0][1]), 0);
    await p.mouse.up();
    await ready();
    assert.deepEqual(await shadow(), savedTint);
    await click('#resetWheel');
    await ready();
    await click('#wheelViews [data-view="0"]');
    assert.equal(await p.locator('.wheelFace:visible').count(), 1);
    await p.locator('#wheel1').focus();
    await moveHandle('.wheelFace i', 20, 0);
    assert.ok((await shadow())[1] > 0);
    assert.equal(Number(await p.inputValue('#wheel1')), (await shadow())[1]);
    await set('wheel0', 214);
    await set('wheel1', 24);
    await click('#wheelViews [data-view="2"]');
    await set('wheel0', 42);
    await set('wheel1', 16);
    await set('pivot', 17);
    await set('blending', 60);
    await click('#hueBands button:nth-child(6)');
    await set('hsl0', -24);
    await set('hsl1', 18);
    await set('hsl2', 5);
    await click('#balanceZone button:nth-child(3)');
    await set('axis2', 12);
    await click('#expandDeck');
    await gallery();
    await click('#palettes [data-choice=iris]');
    await gallery();
    await click('#confirm');
    await ready();
    const before = await config();
    assert.equal(before.grade.wheels[0][1], 24);
    assert.equal(before.grade.wheels[2][1], 16);
    assert.deepEqual(before.grade.hsl[5], [-24, 18, 5]);
    assert.equal(before.grade.balance[2][2], 12);
    assert.equal(before.grade.mixer[1][0], 20);
    await click('#presetMenu');
    const [file] = await Promise.all([p.waitForEvent('download'), click('#saveGrade')]);
    const preset = JSON.parse(fs.readFileSync(await file.path(), 'utf8'));
    assert.equal(preset.format, 'MoonPalette-grade-1');
    assert.equal(preset.appearance.palette, 'iris');
    assert.deepEqual(preset.grade.wheels, before.grade.wheels);
    assert.deepEqual(preset.grade.hsl, before.grade.hsl);
    assert.deepEqual(preset.grade.balance, before.grade.balance);
    await click('#savePalette');
    await p.fill('#lookName', '高地 · 金蓝');
    await click('#confirm');
    await click('#presetMenu');
    await click('#manageLooks');
    const [dl] = await Promise.all([
      p.waitForEvent('download'),
      click('.lookRow button:first-of-type'),
    ]);
    const saved = JSON.parse(fs.readFileSync(await dl.path(), 'utf8'));
    assert.equal(saved.format, 'MoonPalette-look-1');
    await click('.lookRow button:last-of-type');
    await click('.lookRow button:last-of-type');
    assert.equal(await p.locator('.lookRow').count(), 0);
    await p.setInputFiles('#lookFile', {
      name: 'look.json',
      mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(saved)),
    });
    await p.locator('.lookRow').waitFor();
    await click('#confirm');
    await p.reload();
    await p.locator('#welcome').waitFor();
    await upload(may);
    await set('brightness', 12);
    const original = await config();
    await p.setInputFiles('#gradeFile', await file.path());
    await p.waitForFunction(() => options().palette === 'iris');
    await ready();
    assert.deepEqual(await config(), { ...original, ...preset.appearance, grade: before.grade });
    await click('#undoGrade');
    await ready();
    assert.deepEqual(await config(), original);
    await click('#expandDeck');
    await gallery();
    await click('#lookSource [data-choice=personal]');
    await gallery();
    await click('#savedLooks button');
    await gallery();
    await shot('my-look');
    await click('#confirm');
    await ready();
    const applied = await config();
    assert.equal(applied.palette, 'iris');
    assert.deepEqual(applied.grade, { ...before.grade, brightness: 12 });
    await click('#undoGrade');
    await ready();
    assert.deepEqual(await config(), original);
    await click('#redoGrade');
    await ready();
    assert.deepEqual(await config(), applied);
    await click('#gradeEnabled');
    await ready();
    assert.ok(!(await config()).grade.wheels);
    await click('#gradeEnabled');
    await ready();
    assert.deepEqual(await config(), applied);
    for (const width of [320, 390, 681, 929, 1212]) {
      await p.setViewportSize({ width, height: 820 });
      await wait();
      const extra = await p.evaluate(() =>
        [
          ...document.querySelectorAll(
            '.gradeSlider,.gradeHead,#hueBands,#wheelGroup,#balanceZone,.gradePanel fieldset,#effects h2',
          ),
        ]
          .filter((el) => el.clientWidth && el.scrollWidth > el.clientWidth + 2)
          .map((el) => el.id || el.className),
      );
      assert.deepEqual(extra, [], 'Clipped colour controls at ' + width + ' ' + extra);
    }
    await upload(['results/partial/2026-11-24_tranquility.tif', may, nov]);
    assert.equal(await p.locator('.referencePin:visible').count(), 2);
    const pin = async (n) => {
      await click('.thumb:nth-child(' + n + ') .referencePin');
      await ready();
      assert.equal(await p.evaluate(() => photos[0].report.source_match.index), 2);
    };
    for (const [n, expected] of [
      [3, 2],
      [2, 1],
      [2, undefined],
    ]) {
      await pin(n);
      assert.equal(await p.evaluate(() => joint.reference), expected);
    }
    assert.deepEqual(errors, []);
    console.log(
      'Real sample, filename times, colour tools, saved looks, undo and joint reference checks passed',
    );
  } finally {
    await browser.close();
  }
})();
