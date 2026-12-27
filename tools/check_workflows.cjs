// Use a dedicated test server. This replaces test photos and exercises real downloads.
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
    const page = await browser.newPage({ viewport: { width: 1280, height: 742 } });
    const errors = [];
    page.on('pageerror', (e) => {
      errors.push(e.message);
      console.error(e.message);
    });
    page.setDefaultTimeout(25000);
    const start = async () => {
      await page.goto('http://127.0.0.1:' + Number(process.env.MOON_PORT || 9089));
      await page.locator('#welcome').waitFor();
    };
    const click = (s) => page.locator(s).click();
    const ready = () => page.locator('#export:enabled').waitFor();
    const idle = () => page.locator('#busy').waitFor({ state: 'hidden' });
    const upload = async (control, files) => {
      const [input] = await Promise.all([page.waitForEvent('filechooser'), click(control)]);
      const load = page.waitForResponse((r) => r.url().includes('/inspect?'));
      await input.setFiles(files);
      await load;
      await idle();
    };
    const resizeBatch = async (width, height) => {
      await page.setViewportSize({ width, height });
      await page.locator('#modes').waitFor();
    };
    const shot = async (name) => {
      await page.mouse.move(0, 0);
      await page.evaluate(
        () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
      );
      await page.evaluate(() =>
        Promise.allSettled(
          document
            .getAnimations()
            .filter((a) => a instanceof CSSTransition)
            .map((a) => a.finished),
        ),
      );
      await page.screenshot({ path: path.join(out, name + '.png') });
    };
    async function download(control, ext) {
      const [file] = await Promise.all([page.waitForEvent('download'), click(control)]);
      assert.ok(file.suggestedFilename().endsWith(ext), file.suggestedFilename());
      const name = await file.path();
      assert.ok(fs.statSync(name).size > 20);
      if (ext === '.png') {
        const fd = fs.openSync(name, 'r');
        const buf = Buffer.alloc(26);
        fs.readSync(fd, buf, 0, 26, 0);
        fs.closeSync(fd);
        assert.equal(buf.toString('ascii', 1, 4), 'PNG');
        assert.equal(buf[24], 16);
      }
      if (ext === '.zip') {
        const { execFileSync } = require('node:child_process');
        execFileSync('python3', [
          '-c',
          'import sys,zipfile; archive=zipfile.ZipFile(sys.argv[1]); assert archive.testzip() is None; assert sum(name.endswith(".tif") for name in archive.namelist()) == 2',
          name,
        ]);
      }
      const result = ext === '.json' ? JSON.parse(fs.readFileSync(name, 'utf8')) : null;
      await file.delete();
      await ready();
      return result;
    }
    const fitRequests = [];
    page.on('request', (r) => {
      if (['/open', '/inspect', '/joint/fit'].includes(new URL(r.url()).pathname))
        fitRequests.push(r.url());
    });
    const full = '2026-11-24.tif';
    const other = '2026-05-31.tif';
    const crop = 'results/partial/2026-11-24_tranquility.tif';
    async function checkMixedSources() {
      await page.setViewportSize({ width: 946, height: 882 });
      await upload('#import', [crop, full, other]);
      await ready();
      assert.ok(await page.isVisible('#tray'));
      assert.deepEqual(
        (await page.locator('.thumb small').allInnerTexts()).map((s) => s.split(' · ')[0]),
        ['局部', '整月', '整月'],
      );
      assert.ok(await page.isHidden('#loadCal'));
      assert.ok(await page.isHidden('#modes'));
      assert.equal(await page.innerText('#sourceName'), full);
      assert.match(await page.innerText('#state'), /复用第 2 张/);
      await shot('mixed-crop');
      await click('#toggleInspector');
      assert.ok((await page.isVisible('#tray')) && (await page.isHidden('#inspector')));
      await shot('tray-only');
      await click('#toggleInspector');
      await click('#info');
      assert.match(await page.innerText('#details'), /第 2 张 · 2026-11-24.tif/);
      assert.match(await page.innerText('#details'), /753, 1800 px/);
      assert.doesNotMatch(await page.innerText('#details'), /undefined/);
      await page.keyboard.press('Escape');
      await click('#sourceDisc');
      await ready();
      assert.ok(await page.isHidden('#calTools'));
      assert.match(await page.innerText('.thumb [aria-pressed=true] small'), /整月/);
      assert.ok(await page.isVisible('#modes'));
      assert.match(await page.innerText('#purpose'), /2 张整月.*1 张局部复用/);
      await click('[data-model=contrast]');
      assert.equal(await page.locator('#details [name=time]').count(), 2);
      assert.doesNotMatch(await page.innerText('#details'), /tranquility/);
      await click('#cancel');
      assert.equal(await page.getAttribute('[data-model=surface]', 'aria-pressed'), 'true');
      await shot('mixed-full');
      await click('#export');
      const mixed = await download('#saveReport', '.json');
      assert.deepEqual(mixed.joint.indices, [1, 2]);
      assert.equal(mixed.observations[0].independent, null);
      assert.equal(mixed.observations[0].output.source_match.index, 1);
      assert.deepEqual(mixed.observations[0].output.crop_origin, [753, 1800]);
      assert.deepEqual(
        mixed.observations.map((o) => o.output.settings.mode),
        ['partial', 'full', 'full'],
      );
      assert.ok(mixed.observations.every((o) => o.output.settings.defringe));
      assert.equal(mixed.observations[0].output.limb_arc, null);
      // Removing the parent leaves the same area photographed on another night.
      await page.locator('.thumb .remove').nth(1).click();
      await ready();
      assert.ok(await page.isHidden('#modes'));
      await page.locator('.thumb > button:first-child').first().click();
      await ready();
      assert.ok(await page.isHidden('#sourceDisc'));
      assert.ok(await page.isVisible('#loadCal'));
      assert.match(await page.innerText('#state'), /独立校色/);
      await shot('mixed-independent');
      await click('#export');
      assert.ok(await page.isHidden('#saveSites'));
      await click('#cancel');
      await page.locator('.thumb .remove').last().click();
      await ready();
      assert.ok((await page.isHidden('#tray')) && (await page.isVisible('.tools #add')));
      assert.ok(await page.isVisible('#loadCal'));
      await upload('#add', full);
      await ready();
      assert.ok((await page.isVisible('#tray')) && (await page.isVisible('#tray #add')));
      await page.locator('.thumb > button:first-child').first().click();
      await ready();
      assert.equal(await page.innerText('#sourceName'), full);
      const before = fitRequests.length;
      await click('#toggleTray');
      assert.ok((await page.isHidden('#tray')) && (await page.isVisible('#inspector')));
      await click('[data-mode=post]');
      await ready();
      assert.ok(await page.isHidden('#sourceDisc'));
      await click('#export');
      const bypass = await download('#saveReport', '.json');
      assert.ok(bypass.observations.every((o) => o.output.method === 'post'));
      assert.ok(bypass.observations.every((o) => !o.output.settings.defringe));
      await click('[data-mode=auto]');
      assert.equal(fitRequests.length, before);

      await ready();
      assert.equal(await page.innerText('#sourceName'), full);
      assert.ok(await page.isHidden('#tray'));
      await click('#sourceDisc');
      await ready();
      assert.equal(await page.innerText('#fileName'), full);
      assert.ok(await page.isHidden('#tray'));
      await click('#toggleTray');
      assert.equal(await page.innerText('.thumb [aria-pressed=true] b'), full);
      console.log('Mixed crop-first import, joint subset, photo selection and removals passed');
    }
    if (process.argv.includes('--real-crops')) {
      await start();
      await checkMixedSources();
      const mayCrop = 'results/partial/2026-05-31_tranquility.tif';
      await upload('#import', [mayCrop, full, crop, other]);
      await ready();
      assert.equal(await page.innerText('#sourceName'), other);
      await page.setViewportSize({ width: 390, height: 844 });
      assert.ok(await page.isVisible('#sourceDisc'));
      assert.deepEqual(
        (await page.locator('.thumb small').allInnerTexts()).filter((s) => s.includes('来自')),
        ['局部 · 来自第 4 张', '局部 · 来自第 2 张'],
      );
      await page.locator('#sourceDisc').scrollIntoViewIfNeeded();
      await shot('mobile-sources');
      await click('#sourceDisc');
      await ready();
      assert.equal(await page.innerText('.thumb [aria-pressed=true] b'), other);
      await page.locator('.thumb > button:first-child').nth(2).click();
      await ready();
      assert.equal(await page.innerText('#sourceName'), full);
      await click('#sourceDisc');
      await ready();
      assert.equal(await page.innerText('.thumb [aria-pressed=true] b'), full);
      console.log('Both original TIFFs, reversed source order and mobile navigation passed');
      assert.deepEqual(errors, []);
      return;
    }
    await start();
    assert.ok(await page.isChecked('#defringe'));
    await upload('#import', full);
    assert.ok(!(await page.innerText('#strip')).includes('未填拍摄时间'));
    await ready();
    assert.ok(await page.isChecked('#defringe'));
    assert.equal(await page.inputValue('#limbAlgorithm'), 'adaptive');
    assert.ok(await page.isHidden('#quick'));
    assert.match(await page.innerText('.thumb [aria-pressed=true] small'), /整月/);
    await click('#direction');
    await click('[data-orientation=zenith]');
    await page.locator('[name=time]').waitFor();
    await click('#cancel');
    assert.equal(
      await page.getAttribute('#orientation [aria-checked=true]', 'data-orientation'),
      'original',
    );
    await click('#expandDeck');
    await click('#palettes [data-choice=ocean]');
    await click('#confirm');
    await ready();
    await page.fill('#saturationOut', '4.8');
    await page.press('#saturationOut', 'Enter');
    await ready();
    assert.equal(await page.inputValue('#saturation'), '4.8');
    await page.fill('#saturationOut', '8');
    await page.press('#saturationOut', 'Escape');
    await ready();
    assert.equal(await page.inputValue('#saturationOut'), '4.8');
    await page.locator('#saturation').dblclick();
    await ready();
    assert.equal(await page.inputValue('#saturation'), '6');
    await page.locator('#saturation').press('ArrowRight');
    await ready();
    await click('#geo');
    await page.fill('[name=lon]', '121.46');
    await click('#confirm');
    await ready();
    assert.equal(await page.inputValue('#saturation'), '6.1');
    assert.equal(await page.innerText('#currentLook'), '冷色增强');
    await click('#export');
    await click('input[name=format][value=png]');
    await shot('export');
    await download('#confirm', '.png');
    await click('#export');
    const report = await download('#saveReport', '.json');
    assert.equal(report.source, full);
    assert.equal(report.settings.saturation, 6.1);
    assert.ok(report.settings.defringe && report.limb_arc);
    assert.equal(report.settings.limb_mode, 'adaptive');
    console.log('Full disc to PNG, preserved adjustments and JSON passed');

    await click('#expandDeck');
    await click('.flowSteps [data-choice=inversions]');
    await click('#inversions [data-choice=chroma]');
    await click('.flowSteps [data-choice=orders]');
    await click('#orders [data-choice=GBR]');
    await click('#confirm');
    await ready();
    await click('#resetChannels');
    await ready();
    assert.ok(await page.isHidden('#resetChannels'));
    assert.match(await page.innerText('#recipe'), /^RGB/);
    assert.equal(await page.inputValue('#saturation'), '6.1');
    await click('#more');
    assert.equal(await page.locator('#help').count(), 0);
    await page.keyboard.press('Escape');
    assert.equal(await page.innerText('.thumb [aria-pressed=true] b'), full);
    await page.evaluate(() => {
      const dataTransfer = new DataTransfer();
      dataTransfer.items.add(document.querySelector('#files').files[0]);
      window.dispatchEvent(new DragEvent('drop', { dataTransfer }));
    });
    assert.match(await page.innerText('#confirm'), /追加照片/);
    await click('#cancel');
    assert.equal(await page.inputValue('#saturation'), '6.1');
    await click('#defringe');
    await ready();
    assert.equal(await page.evaluate(() => active().report.settings.defringe), false);
    await click('#checkEdge');
    await page.locator('#confirm:enabled').waitFor();
    assert.equal(await page.locator('.edge-pair img').count(), 4);
    assert.equal(await page.locator('#limbAlgorithm option').count(), 3);
    await shot('edge');
    await click('#edgeZoom [data-choice="2"]');
    assert.ok(await page.isVisible('.edge-pair.zoomed'));
    const edge = page.locator('.edge-pair [data-choice=optical]');
    const edgeRect = await edge.locator('.edgePhoto').boundingBox();
    const edgeX = edgeRect.x + edgeRect.width / 2,
      edgeY = edgeRect.y + edgeRect.height / 2;
    await page.mouse.move(edgeX, edgeY);
    await page.mouse.down();
    await page.mouse.move(edgeX + 30, edgeY + 10, { steps: 5 });
    assert.ok(await page.isVisible('.edge-pair.panning'));
    assert.equal(await edge.evaluate((el) => getComputedStyle(el).outlineStyle), 'none');
    assert.equal(await page.evaluate(() => getSelection().toString()), '');
    await page.mouse.up();
    assert.equal(await edge.getAttribute('aria-pressed'), 'false');
    await click('.edge-pair [data-choice=optical]');
    assert.equal(await edge.getAttribute('aria-pressed'), 'true');
    await click('#cancel');
    assert.ok(!(await page.isChecked('#defringe')));
    await click('#checkEdge');
    await page.locator('#confirm:enabled').waitFor();
    assert.equal(await page.locator('.edge-pair img').count(), 4);
    await click('#confirm');
    await ready();
    assert.ok(await page.isChecked('#defringe'));
    assert.equal(await page.inputValue('#limbAlgorithm'), 'adaptive');
    await page.selectOption('#limbAlgorithm', 'local');
    await ready();
    assert.equal(await page.evaluate(() => active().report.settings.limb_mode), 'local');
    await click('#defringe');
    await ready();
    await click('[data-mode=post]');
    await ready();
    await click('[data-mode=auto]');
    await ready();
    assert.ok(!(await page.isChecked('#defringe')));
    assert.equal(await page.inputValue('#limbAlgorithm'), 'local');
    assert.equal(await page.evaluate(() => active().report.settings.defringe), false);
    console.log('Numeric adjustments, channel reset, limb preview cancel and apply passed');

    if (await page.isHidden('#mixPreset')) await click('#mixerPanel .fold');
    await page.locator('#mixerPanel').scrollIntoViewIfNeeded();
    await page.selectOption('#mixPreset', 'gentle');
    await ready();
    await shot('mixer');
    const top = await page.locator('.gradeHead').boundingBox();
    assert.ok(top.height < 49, 'keep grade controls on one line');
    const tools = await page.locator('#mixerPanel').boundingBox();
    assert.ok(top.y + top.height <= tools.y + 1);
    await click('#undoGrade');
    await ready();
    assert.equal(await page.inputValue('#mixPreset'), 'identity');
    await click('#redoGrade');
    await ready();
    assert.equal(await page.inputValue('#mixPreset'), 'gentle');
    await click('#curvePanel .fold');
    await page.waitForFunction(() => !document.querySelector('.folding'));
    await page.locator('#plot').scrollIntoViewIfNeeded();
    await page.locator('#plot').click({ position: { x: 85, y: 85 } });

    await ready();
    await shot('curve');
    await click('#presetMenu');
    const preset = await download('#saveGrade', '.json');
    assert.equal(preset.grade.mixer[1][0], 20);
    assert.ok(preset.grade.curves[0].length > 2);
    await click('#clearGrade');
    await ready();
    await page.setInputFiles('#gradeFile', 'docs/soft-green.json');
    await page.waitForFunction(() => document.querySelector('#mixR').value === '20');
    await ready();
    await click('#gradeEnabled');
    await ready();
    assert.ok(await page.isDisabled('#mixR'));
    await click('#gradeEnabled');
    await ready();
    console.log('Mixer, undo, redo, curve, preset save and reload passed');

    await start();
    await upload('#import', crop);
    await ready();
    assert.match(await page.innerText('.thumb [aria-pressed=true] small'), /局部/);
    assert.ok(await page.isHidden('#quick'));
    await shot('partial');
    assert.ok(await page.isVisible('#loadCal'));
    await page.fill('#strengthOut', '83');
    await page.press('#strengthOut', 'Enter');
    await ready();
    const validation = page.waitForResponse((r) => r.url().includes('/validate-calibration?'));
    await page.setInputFiles('#calFile', 'results/partial/2026-11-24.json');
    await validation;
    await idle();
    assert.ok(await page.isEnabled('#export'), 'loading the file should also apply it');
    assert.equal(await page.inputValue('#strength'), '83');
    await click('#direction');
    assert.ok(await page.isHidden('#orientation'));
    await page.keyboard.press('Escape');
    await ready();
    await shot('transfer');
    assert.match(await page.innerText('#state'), /整月参数/);
    await page.setInputFiles('#calFile', 'docs/soft-green.json');
    await page.locator('#toast').waitFor();
    await idle();
    assert.match(await page.innerText('#state'), /整月参数/);
    assert.equal(await page.innerText('#calName'), '2026-11-24.json');
    await click('#forgetCal');
    await ready();
    await click('[data-mode=post]');
    await ready();
    await shot('post');
    assert.equal(await page.isVisible('#defringe'), false);
    assert.equal(await page.inputValue('#saturation'), '1');
    console.log('Partial automatic fit, calibration reuse/removal and post-only passed');

    await start();
    await upload('#import', full);
    await upload('#add', other);
    await ready();
    assert.ok(await page.isHidden('#quick'));
    await shot('batch-unset');
    await resizeBatch(320, 680);
    for (const el of ['#modes', '.tools', '.bar'])
      assert.ok(await page.locator(el).evaluate((b) => b.scrollWidth <= b.clientWidth + 1));
    await resizeBatch(1280, 742);
    await click('[data-model=mixture]');
    await page.locator('[name=time]').first().waitFor();
    assert.ok(await page.isChecked('#sameSite'));
    assert.equal(await page.locator('input[name=tz]:visible').count(), 1);
    assert.equal(await page.locator('input[name=time]:visible').count(), 2);
    await shot('time');
    await click('#sameSite');
    assert.equal(await page.locator('input[name=tz]:visible').count(), 2);
    await page.locator('[name=lon]').nth(1).fill('120.78');
    await click('#sameSite');
    await click('#sameSite');
    assert.equal(await page.locator('[name=lon]').nth(1).inputValue(), '120.78');
    await click('#sameSite');
    await page.locator('[name=lon]').first().fill('121.48');
    await page.locator('[name=time]').nth(0).fill('2026-11-24T22:55');
    await page.locator('[name=time]').nth(1).fill('2026-05-31T22:00');
    await click('#confirm');
    await ready();
    await shot('batch');
    await click('#geo');
    assert.ok(await page.isChecked('#sameSite'));
    await click('#sameSite');
    assert.equal(await page.locator('[name=lon]').nth(1).inputValue(), '121.48');
    assert.match(await page.locator('[name=time]').nth(1).inputValue(), /^2026-05-31/);
    await click('#cancel');
    await click('#export');
    await shot('batch-export');
    await click('#exportScope button[value=current]');
    await click('input[name=format][value=png]');
    await download('#confirm', '.png');
    await click('#export');
    await download('#saveSites', '.csv');
    await click('#export');
    await download('#confirm', '.zip');
    console.log('Two dates, metadata, single PNG, CSV and all ZIP passed');

    await resizeBatch(390, 844);
    await shot('mobile-tray');
    if (await page.isHidden('#mixPreset')) await click('#mixerPanel .fold');
    await page.locator('#mixerPanel').scrollIntoViewIfNeeded();
    await shot('mobile-mixer');
    assert.match(await page.innerText('#adjustScope'), /同步 2 张/);
    await click('#export');
    await shot('mobile-export');
    await click('#cancel');
    await resizeBatch(320, 680);
    await page.locator('#colorPanel').scrollIntoViewIfNeeded();
    await shot('small');
    for (const width of [320, 360, 375, 390, 760, 800, 1024, 1081, 1280]) {
      await resizeBatch(width, 760);
      for (const selector of ['#modes', '.bar', '.tools', '.gradeHead', '#inputMode']) {
        assert.ok(
          await page.locator(selector).evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
          selector + ' overflows at ' + width,
        );
      }
      assert.ok(
        (await page.locator('.gradeHead').boundingBox()).height < 49,
        'toolbar wraps at ' + width,
      );
    }
    await resizeBatch(320, 680);
    for (const selector of ['#modes', '.bar', '.gradeHead', '.tools']) {
      const bounds = await page.locator(selector).boundingBox();
      assert.ok(bounds.x >= 0 && bounds.x + bounds.width <= 321, selector + ' should fit');
    }
    await click('#geo');
    await click('#sameSite');
    await page.locator('[name=lon]').nth(1).fill('120.78');
    await click('#confirm');
    await ready();
    await click('#geo');
    assert.ok(!(await page.isChecked('#sameSite')));
    assert.equal(await page.locator('[name=lon]').nth(1).inputValue(), '120.78');
    assert.equal(await page.locator('[name=lon]').first().inputValue(), '121.48');
    await click('#cancel');
    await click('[data-model=surface]');
    await ready();
    assert.ok(await page.isHidden('#quick'));
    console.log('Mobile controls and independent location edits passed');
    await checkMixedSources();
    // The specialist page first opens the downscaled real November observation.
    await page.goto(new URL('/advanced.html', page.url()).href);
    await ready();
    assert.match(await page.innerText('#name'), /2026-11-24/);
    assert.match(await page.innerText('#meta'), /1024/);
    const [chooser] = await Promise.all([page.waitForEvent('filechooser'), click('#open')]);
    await chooser.setFiles(full);
    await ready();
    assert.ok(await page.isChecked('#defringe'));
    assert.ok(await page.isVisible('#limb_mode'));
    assert.equal(await page.inputValue('#limb_mode'), 'adaptive');
    assert.ok(await page.isVisible('#limbHelp'));
    await page.selectOption('#limb_mode', 'local');
    await ready();
    await click('#defringe');
    await ready();
    assert.ok(await page.isHidden('#limbHelp'));
    await click('#geo');
    await page.fill('#offset', '+08:00');
    await click('#cancelGeo');
    await click('#mask');
    await click('#export');
    await shot('advanced');
    await page.keyboard.press('Escape');
    await page.goto(new URL('/lab.html', page.url()).href);
    await page.setInputFiles('#files', [full, other]);
    assert.ok(await page.isHidden('#format'));
    await page.selectOption('#algorithm', 'mixture');
    assert.match(await page.innerText('#purpose'), /回退/);
    assert.match(await page.innerText('#run'), /开始联合校准/);
    await page.selectOption('#algorithm', 'surface');
    await click('#run');
    await page.locator('#results').waitFor();
    await page.selectOption('#format', 'linear');
    await click('#versions button:first-child');
    assert.equal(await page.inputValue('#format'), 'linear');
    await shot('lab');
    assert.deepEqual(errors, []);
    console.log('Specialist pages and all workflow checks passed');
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
