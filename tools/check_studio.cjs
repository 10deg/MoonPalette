// Run against a dedicated local MoonPalette server. The test replaces its studio session.
const { chromium } = require('playwright');
const path = require('node:path');
const assert = require('node:assert/strict');
const fs = require('node:fs');

const output = process.argv[2];
if (!output) throw Error('Provide a directory for the workspace screenshots.');
fs.mkdirSync(output, { recursive: true });

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM });
  try {
    const page = await browser.newPage({ viewport: { width: 929, height: 882 } });
    const errors = [],
      requests = [];
    page.on('pageerror', (e) => {
      errors.push(e.message);
      console.error(e);
    });
    page.on('request', (r) => {
      if (r.method() === 'POST') requests.push(new URL(r.url()).pathname);
    });
    page.setDefaultTimeout(20000);
    const ready = () => page.locator('#export:enabled').waitFor();
    const click = (s) => page.locator(s).click();
    const galleryReady = async () => {
      await page.locator('#confirm:enabled').waitFor();
      await page
        .locator('.gallery img:visible')
        .evaluateAll((imgs) => Promise.all(imgs.map((img) => img.decode())));
    };
    const mode = async (name) => {
      await click('[data-mode=' + name + ']');
      await ready();
    };
    async function shot(name) {
      await page.mouse.move(1, 1);
      await page.evaluate(
        () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
      );
      await page.evaluate(() =>
        Promise.allSettled(
          document
            .getAnimations()
            .filter((a) => a.playState === 'running')
            .map((a) => a.finished),
        ),
      );
      await page.screenshot({ path: path.join(output, name + '.png') });
    }
    const show = async (name) => {
      const selector = ['before', 'after'].includes(name) ? '#singleView' : '#compareView';
      const target = page.locator(selector + '[data-view=' + name + '][aria-pressed=true]');
      for (let clicks = 0; clicks < 4 && !(await target.count()); clicks++) await click(selector);
      await target.waitFor();
    };
    const animationDone = () =>
      page.evaluate(() => Promise.allSettled(document.getAnimations().map((a) => a.finished)));
    const expand = async (wide) => {
      await click('#expandPreview');
      await page.locator('#expandPreview[aria-expanded=' + wide + ']').waitFor();
    };
    const handle = page.locator('#inspectorResize');
    const inspector = page.locator('#inspector');
    async function dragInspector(dx, dy, target = handle) {
      const r = await target.boundingBox();
      const x = r.x + r.width / 2,
        y = r.y + r.height / 2;
      await page.mouse.move(x, y);
      await page.mouse.down();
      await page.mouse.move(x + dx, y + dy, { steps: 6 });
      await page.mouse.up();
    }
    async function checkPanes() {
      const visible = async (tools, photos) => {
        assert.equal(await inspector.isVisible(), tools);
        assert.equal(await page.isVisible('#tray'), photos);
        assert.equal(await page.getAttribute('#toggleInspector', 'aria-expanded'), String(tools));
        assert.equal(await page.getAttribute('#toggleTray', 'aria-expanded'), String(photos));
        assert.ok((await page.isVisible('#add')) && (await page.isVisible('#info')));
      };
      const width = async () => (await inspector.boundingBox()).width;
      const stage = page.locator('#stage');
      await visible(true, false);
      assert.ok(await page.isVisible('.tools #add'));
      await click('#info');
      assert.match(await page.innerText('#details'), /2026-11-24.tif/);
      await click('#confirm');
      const start = await width(),
        initial = await stage.boundingBox();
      await dragInspector(-84, 0);
      assert.equal(await width(), start + 84);
      assert.equal((await stage.boundingBox()).width, initial.width - 84);
      await shot('resized');
      await click('#toggleTray');
      await visible(true, true);
      assert.ok((await stage.boundingBox()).height < initial.height - 50);
      await click('#toggleInspector');
      await visible(false, true);
      assert.equal((await stage.boundingBox()).width, 929);
      await click('#toggleTray');
      await visible(false, false);
      await shot('canvas');
      await expand(true);
      await expand(false);
      await visible(false, false);
      await click('#toggleInspector');
      await visible(true, false);
      assert.equal(await width(), start + 84);
      await handle.press('ArrowRight');
      assert.equal(await width(), start + 76);
      await handle.dblclick();
      assert.equal(await width(), start);
      await handle.press('End');
      assert.equal(await width(), Number(await handle.getAttribute('aria-valuemax')));
      await page.locator('#adjustments.twoColumns').waitFor();
      const columns = () =>
        page
          .locator('.toolColumn')
          .evaluateAll((cols) => cols.map((col) => [...col.children].map((e) => e.id)));
      const originalColumns = await columns();
      assert.equal(originalColumns.length, 2);
      assert.deepEqual(originalColumns[0], [
        'sourcePanel',
        'effects',
        'edgePanel',
        'colorPanel',
        'tonePanel',
        'curvePanel',
      ]);
      assert.deepEqual(originalColumns[1], ['mixerPanel', 'balancePanel', 'wheelPanel', 'hslPanel']);
      await click('#editPanels');
      const mixerHandle = page.locator('#mixerPanel .grip');
      await mixerHandle.press('ArrowLeft');
      assert.ok((await columns())[0].includes('mixerPanel'));
      await mixerHandle.press('ArrowRight');
      assert.deepEqual(await columns(), originalColumns);
      await click('#editPanels');
      await page.setViewportSize({ width: 681, height: 720 });
      await page.waitForFunction(() => document.querySelector('#stage').clientWidth === 360);
      await page.setViewportSize({ width: 390, height: 844 });
      await page.locator('#inspectorResize[aria-orientation=horizontal]').waitFor();
      const before = (await inspector.boundingBox()).height;
      await dragInspector(0, 60);
      assert.equal((await inspector.boundingBox()).height, before - 60);
      await click('#toggleInspector');
      await visible(false, false);
      await click('#toggleInspector');
      assert.equal((await inspector.boundingBox()).height, before - 60);
      await handle.press('Enter');
      await page.setViewportSize({ width: 929, height: 882 });
      await page.locator('#inspectorResize[aria-orientation=vertical]').waitFor();
      assert.equal(await width(), 569);
      await handle.press('Enter');
      assert.equal(await width(), start);
      assert.deepEqual(requests, ['/inspect', '/open']);
      console.log('Independent panes, drag limits, keyboard, narrow layout and preview reuse passed');
    }
    const checkToolbar = async () => {
      const { visible, clipped } = await page.locator('.viewer .bar').evaluate((bar) => {
        const bounds = bar.getBoundingClientRect();
        const items = [...bar.querySelectorAll('button')];
        return {
          visible: items.filter((b) => b.offsetWidth > 0).length,
          clipped: items
            .filter((b) => b.getBoundingClientRect().right > bounds.right + 1)
            .map((b) => b.id || b.dataset.view),
        };
      });
      assert.equal(visible, 12);
      assert.deepEqual(clipped, []);
    };
    const upload = async (files) => {
      const [chooser] = await Promise.all([page.waitForEvent('filechooser'), click('#import')]);
      const request = page.waitForRequest((r) => r.url().includes('/inspect?'));
      await chooser.setFiles(files);
      await request;
      await page.locator('#busy').waitFor({ state: 'hidden' });
    };
    await page.goto('http://127.0.0.1:' + Number(process.env.MOON_PORT || 9089));
    await page.locator('#welcome').waitFor();
    assert.ok(await page.isHidden('#toggleTray'));
    assert.deepEqual(requests, []);
    assert.equal(await page.locator('header,#library,#workTabs,#dockSlot,#edgeTab').count(), 0);
    assert.equal(await page.locator('#adjustments>section>.panelBody').count(), 10);
    await shot('empty');
    const input = '2026-11-24.tif';
    await upload(input);
    await ready();
    assert.ok(await page.isHidden('#quick'));
    assert.equal(await page.locator('[data-mode=partial],[data-mode=full]').count(), 0);
    await checkToolbar();
    assert.deepEqual(requests, ['/inspect', '/open']);
    await show('before');
    await shot('import');
    await show('after');
    await shot('studio');
    assert.ok(await page.isVisible('#turn #flipX'));
    assert.ok(await page.isVisible('#turn #left90'));
    assert.ok(await page.isVisible('#previewWindow #hist'));
    const histogramBox = () => page.locator('#histogram').boundingBox();
    const initialBox = await histogramBox();
    await dragInspector(-80, 66, page.locator('#foldHist'));
    const movedBox = await histogramBox();
    assert.equal(movedBox.x, initialBox.x - 80);
    assert.equal(movedBox.y, initialBox.y + 66);
    await dragInspector(44, 33, page.locator('#resizeHist'));
    const resizedBox = await histogramBox();
    assert.equal(resizedBox.width, initialBox.width + 44);
    assert.equal(resizedBox.height, initialBox.height + 33);
    await click('#foldHist');
    assert.ok(await page.isHidden('#hist'));
    await click('#foldHist');
    assert.deepEqual(await histogramBox(), resizedBox);
    await page.locator('#resizeHistLeft').dblclick();
    assert.deepEqual(await histogramBox(), initialBox);
    await click('#hideHist');
    assert.ok(await page.isHidden('#histogram'));
    await click('#more');
    await click('#toggleHist');
    assert.ok(await page.isVisible('#hist'));
    for (const startView of ['before', 'after']) {
      await show(startView);
      for (const next of ['split', 'pair', 'stacked', startView]) {
        await click('#compareView');
        assert.equal(await page.getAttribute('[data-view=' + next + ']', 'aria-pressed'), 'true');
      }
    }
    await click('#direction');
    const originalDirection = page.locator('#orientation [data-orientation=original]');
    assert.equal(await originalDirection.getAttribute('aria-checked'), 'true');
    assert.equal(
      await page.locator('#direction i').first().innerHTML(),
      await originalDirection.locator('svg').evaluate((svg) => svg.outerHTML),
    );
    assert.deepEqual(await page.locator('#orientation button').allInnerTexts(), [
      '原始',
      '北极朝上',
      '南极朝上',
      '天顶朝上',
      '北天极朝上',
    ]);
    await page.keyboard.press('Escape');
    assert.equal(await page.innerText('#direction'), '');
    await checkPanes();
    const original = await page.evaluate(() => [token, options()]);
    const count = requests.length;
    await show('before');
    await show('after');
    const stage = page.locator('#stage');
    const normal = await stage.boundingBox();
    await expand(true);
    const wide = await stage.boundingBox();
    assert.ok(wide.height > normal.height && wide.width > normal.width);
    assert.ok(await page.isHidden('#inspector'));
    await shot('focus');
    await show('pair');
    await shot('wide-pair');
    await page.keyboard.press('Escape');
    assert.equal(await page.getAttribute('#expandPreview', 'aria-expanded'), 'false');
    assert.equal(await page.locator('#adjustments > #effects').count(), 1);
    await shot('compare');
    assert.deepEqual(await page.evaluate(() => [token, options()]), original);
    assert.equal(requests.length, count);
    assert.equal(await page.getAttribute('[data-view=pair]', 'aria-pressed'), 'true');
    await click('#plus');
    await click('#plus');
    const box = await page.locator('#stage').boundingBox();
    await page.mouse.move(box.x + box.width / 4, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width / 4 + 56, box.y + box.height / 2 + 20);
    await page.mouse.up();
    const center = async () => {
      await page.waitForFunction(
        () => !painting && previousFit === fitScale(frameSize(), active().before),
      );
      return page.evaluate(() => [dx, dy].map((n) => Math.round(n / (zoom * previousFit))));
    };
    const region = await center();
    assert.ok(region[0] > 0 && region[1] > 0);
    await show('after');
    assert.deepEqual(await center(), region);
    await show('pair');
    await expand(true);
    assert.deepEqual(await center(), region);
    await expand(false);
    assert.deepEqual(await center(), region);
    assert.equal(await page.getAttribute('[data-view=pair]', 'aria-pressed'), 'true');
    await show('split');
    await page.locator('#divider').waitFor();
    await page.locator('#divider').press('ArrowRight');
    await page.locator('#divider[aria-valuenow="52"]').waitFor();
    assert.equal(await page.getAttribute('#divider', 'aria-valuenow'), '52');
    const divider = await page.locator('#divider').boundingBox();
    await page.mouse.move(divider.x + divider.width / 2, divider.y + divider.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * 0.65, box.y + box.height / 2);
    await page.mouse.up();
    await page.locator('#divider[aria-valuenow="65"]').waitFor();
    await click('#fit');
    await expand(true);
    await page.locator('#divider[aria-valuenow="65"]').waitFor();
    await page.keyboard.press('Escape');
    assert.equal(requests.length, count);
    await shot('split');
    await show('after');
    await click('#direction');
    assert.equal(await page.locator('#orientation [role=radio]').count(), 5);
    assert.ok(await page.isVisible('#manualRotation'));
    await shot('direction');
    assert.ok(await page.isVisible('#rotationSlider'));
    const angle = page.locator('#rotationSlider');
    const degrees = page.locator('#rotation');
    const expectAngle = async (expected) => {
      await ready();
      assert.equal(Number(await angle.inputValue()), expected);
      assert.equal(Number(await degrees.inputValue()), expected);
      assert.equal(await page.evaluate(() => active().report.settings.rotation), expected);
    };
    const track = await angle.boundingBox();
    const midY = track.y + track.height / 2;
    await page.mouse.move(track.x + track.width / 2, midY);
    await page.mouse.down();
    await page.mouse.move(track.x + track.width * 0.4, midY, { steps: 10 });
    const dragged = Number(await degrees.inputValue());
    assert.ok(dragged < 0);
    await page.mouse.up();
    await expectAngle(dragged);
    await degrees.fill('-15.625');
    await degrees.press('Enter');
    await expectAngle(-15.625);
    await shot('manual');
    await angle.press('ArrowRight');
    await expectAngle(-15.525);
    await degrees.fill('26.5');
    await degrees.press('Escape');
    await expectAngle(-15.525);
    await angle.dblclick();
    await expectAngle(0);
    await click('[data-orientation=north]');
    await ready();
    assert.equal(await page.getAttribute('#direction i:first-child', 'data-i'), 'north');
    assert.equal(await page.locator('#orientation [aria-checked=true]').count(), 1);
    await page.keyboard.press('Escape');
    assert.equal(await page.innerText('#direction'), '');
    assert.equal(
      await page.locator('#direction i').first().innerHTML(),
      await page.locator('#orientation [data-orientation=north] svg').evaluate((svg) => svg.outerHTML),
    );
    await click('#direction');
    assert.ok(await page.isVisible('#manualRotation'));
    await degrees.fill('13.25');
    await degrees.press('Enter');
    await expectAngle(13.25);
    assert.equal(await page.evaluate(() => active().report.settings.orientation), 'original');
    assert.equal(await page.evaluate(() => active().report.orientation.auto_clockwise), 0);
    await click('[data-orientation=north]');
    await expectAngle(0);
    await click('#left90');
    await expectAngle(-90);
    await click('#right90');
    await expectAngle(0);
    await click('#right90');
    await ready();
    await click('#flipY');
    await ready();
    const turned = await page.evaluate(() => direction());
    assert.equal(turned.orientation, 'original');
    assert.equal(turned.rotation, 90);
    assert.equal(turned.flip_y, true);
    await angle.dblclick();
    await expectAngle(0);
    assert.equal(
      await page.getAttribute('#orientation [aria-checked=true]', 'data-orientation'),
      'original',
    );
    assert.equal(await page.getAttribute('#flipY', 'aria-pressed'), 'true');
    await click('#turnReset');
    await expectAngle(0);
    assert.equal(
      await page.getAttribute('#orientation [aria-checked=true]', 'data-orientation'),
      'original',
    );
    assert.equal(await page.getAttribute('#flipY', 'aria-pressed'), 'false');
    assert.deepEqual(
      requests.filter((path) => path !== '/preview'),
      ['/inspect', '/open'],
    );
    console.log('Angle drag, exact input, nudging, 90° turns, mirrors and independent reset passed');
    await page.keyboard.press('Escape');
    assert.equal(await page.inputValue('#rotation'), '0');
    assert.ok(!requests.some((p) => ['/palettes', '/mixers', '/variations'].includes(p)));
    await click('#expandDeck');
    await galleryReady();
    assert.equal(await page.locator('.gallery img:visible').count(), 8);
    assert.equal(await page.locator('#palettePage header small').count(), 0);
    await shot('gallery');
    const step = async (key) => {
      await click('.flowSteps [data-choice=' + key + ']');
      await galleryReady();
    };
    const beforeLayout = requests.length;
    await step('orders');
    await click('#orders [data-choice=GBR]');
    await galleryReady();
    assert.deepEqual(requests.slice(beforeLayout), ['/variations']);
    await step('mixers');
    const preMix = requests.length;
    await click('#mixers [data-choice=gentle]');
    await galleryReady();
    assert.equal(requests.length, preMix);
    assert.equal(await page.getAttribute('#orders [data-choice=GBR]', 'aria-pressed'), 'true');
    await click('#restoreDraft');
    await galleryReady();
    const generated = requests.length;
    await click('#cancel');
    await click('#expandDeck');
    await galleryReady();
    assert.equal(requests.length, generated);
    await click('#palettes [data-choice=ocean]');
    await galleryReady();
    await click('#cancel');
    assert.equal(await page.innerText('#currentLook'), '原色');
    await click('#expandDeck');
    await galleryReady();
    await step('inversions');
    const sky = page.locator('#inversions [data-choice=negative_black]');
    const plain = page.locator('#inversions [data-choice=negative]');
    assert.notEqual(
      await sky.locator('img').getAttribute('src'),
      await plain.locator('img').getAttribute('src'),
    );
    await sky.click();
    await galleryReady();
    await shot('negative-gallery');
    await click('#confirm');
    await ready();
    assert.match(await page.innerText('#recipe'), /黑底负片/);
    assert.equal(await page.evaluate(() => active().report.settings.invert), 'negative_black');
    await shot('negative');
    await click('#resetChannels');
    await ready();
    assert.equal(await page.evaluate(() => active().report.settings.invert), 'none');
    assert.equal(requests.filter((p) => p === '/open').length, 1);
    console.log('Full negative, black-sky negative and channel reset passed without refitting');
    await click('#expandDeck');
    await click('#palettes [data-choice=ocean]');
    await step('inversions');
    await click('#inversions [data-choice=chroma]');
    await step('orders');
    await click('#orders [data-choice=GBR]');
    await step('mixers');
    await click('#mixers [data-choice=gentle]');
    await galleryReady();
    await click('#confirm');
    await ready();
    assert.equal(await page.innerText('#currentLook'), '冷色增强');
    assert.match(await page.innerText('#recipe'), /色度反相.*GBR.*弱化绿色/);
    await page.fill('#saturationOut', '4.8');
    await page.press('#saturationOut', 'Enter');
    await ready();
    const auto = await page.evaluate(() => [token, options(), active().after.src]);
    const countAuto = requests.length;
    await mode('post');
    assert.equal(await page.evaluate(() => active().report.method), 'post');
    assert.equal(await page.inputValue('#saturation'), '1');
    assert.ok(await page.isHidden('#edgePanel'));
    await shot('post-only');
    await mode('auto');
    assert.deepEqual(await page.evaluate(() => [token, options(), active().after.src]), auto);
    await mode('post');
    await mode('auto');
    assert.deepEqual(requests.slice(countAuto), ['/preview']);
    await mode('post');
    await page.fill('#brightness', '8');
    await page.press('#brightness', 'Enter');
    await ready();
    await mode('auto');
    assert.equal(await page.inputValue('#saturation'), '4.8');
    assert.equal(await page.evaluate(() => active().report.settings.grade.brightness), 8);
    assert.ok(requests.slice(countAuto).every((p) => p === '/preview'));
    console.log('Single-photo cache round trips, shared grade and gallery passed');
    await click('#resetChannels');
    await ready();
    await click('#curvePanel .fold');
    await animationDone();
    await click('[data-line="0"]');
    const plot = page.locator('#plot');
    const plotSize = await plot.boundingBox();
    const spot = {
      position: { x: Math.round(plotSize.width * 0.43), y: Math.round(plotSize.height * 0.36) },
    };
    const pointCount = () => page.evaluate(() => active().report.settings.grade.curves[0].length);
    await plot.click(spot);
    await ready();
    assert.equal(await pointCount(), 3);
    await plot.dblclick(spot);
    await ready();
    assert.equal(await pointCount(), 2);
    await click('[data-line=regions]');
    await page.fill('#region0', '-24');
    await page.fill('#region2', '32');
    await page.press('#region2', 'Enter');
    await ready();
    assert.deepEqual(
      await page.evaluate(() => active().report.settings.grade.regions),
      [-24, 0, 32, 0],
    );
    await shot('grading');
    const top = await page.locator('#adjustments').evaluate((el) => el.scrollTop);
    await expand(true);
    await show('pair');
    await expand(false);
    assert.equal(await page.getAttribute('[data-view=pair]', 'aria-pressed'), 'true');
    assert.equal(await page.locator('#adjustments').evaluate((el) => el.scrollTop), top);
    await show('after');
    await click('#setupSingle');
    await page.setInputFiles('#refFile', '2026-05-31.tif');
    await page.selectOption('[name=encoding]', 'linear');
    assert.ok(await page.isVisible('#setupWindow[open]'));
    assert.ok(!(await page.locator('#setupWindow').evaluate((d) => d.matches(':modal'))));
    await shot('reference');
    await click('#applySetup');
    await ready();
    assert.match(await page.innerText('#referenceName'), /05-31/);
    const settings = await page.evaluate(() => active().report.settings);
    assert.equal(settings.encoding, 'linear');
    assert.equal(settings.grade.brightness, 8);
    assert.equal(settings.grade.mixer[1][0], 20);
    assert.ok(await page.evaluate(() => active().report.reference_profile));
    await click('#setupSingle');
    await click('#resetSingle');
    await click('#applySetup');
    await ready();
    assert.equal(await page.evaluate(() => active().report.reference_profile), null);
    await click('#clearGrade');
    await ready();
    await page.locator('#adjustments').evaluate((e) => (e.scrollTop = 0));
    await click('#curvePanel .fold');
    await click('#colorPanel .fold');
    const listOrder = () =>
      page.locator('#adjustments > section').evaluateAll((els) => els.map((el) => el.id));
    await animationDone();
    const initialOrder = await listOrder();
    assert.deepEqual(initialOrder, [
      'sourcePanel',
      'effects',
      'edgePanel',
      'colorPanel',
      'tonePanel',
      'curvePanel',
      'mixerPanel',
      'balancePanel',
      'wheelPanel',
      'hslPanel',
    ]);
    assert.equal(await page.locator('.grip:visible').count(), 0);
    await click('#editPanels');
    const grip = await page.locator('#edgePanel .grip').boundingBox();
    const target = await page.locator('#effects h2').boundingBox();
    const x = grip.x + grip.width / 2;
    await page.mouse.move(x, grip.y + grip.height / 2);
    await page.mouse.down();
    await page.mouse.move(x, target.y + 8, { steps: 10 });
    await page.mouse.up();
    assert.equal((await listOrder())[1], 'edgePanel');
    await page.locator('#effects .grip').press('ArrowDown');
    assert.equal((await listOrder())[2], 'colorPanel');
    await click('#mixerPanel .fold');
    await animationDone();
    await shot('ordered');
    await click('#editPanels');
    assert.ok(await page.isHidden('#edgePanel .grip'));
    const ordered = await listOrder();
    const originalWidth = (await inspector.boundingBox()).width;
    await dragInspector(-40, 0);
    await click('#toggleInspector');
    await page.reload();
    await page.locator('#welcome').waitFor();
    assert.ok(await inspector.isHidden());
    await click('#toggleInspector');
    assert.equal((await inspector.boundingBox()).width, originalWidth + 40);
    assert.deepEqual(await listOrder(), ordered);
    assert.ok(await page.isHidden('#colorPanelBody'));
    assert.ok(await page.isVisible('#mixerPanelBody'));
    await click('#more');
    await click('#resetLayout');
    assert.equal((await inspector.boundingBox()).width, originalWidth);
    assert.deepEqual(await listOrder(), initialOrder);
    assert.ok(await page.isVisible('#colorPanelBody'));
    assert.ok(await page.isHidden('#mixerPanelBody'));
    await modeBeforeImport();
    async function modeBeforeImport() {
      await click('[data-mode=post]');
      await upload('2026-05-31.tif');
      await ready();
      assert.equal(await page.evaluate(() => active().report.method), 'post');
      const start = requests.length;
      await mode('auto');
      await mode('post');
      await mode('auto');
      assert.equal(requests.slice(start).filter((p) => p === '/open').length, 1);
      assert.ok(await page.isHidden('#quick'));
    }
    await mode('auto');
    for (const width of [
      1400, 1280, 1081, 1024, 946, 929, 860, 800, 760, 700, 681, 680, 600, 480, 430, 390, 369, 360, 320,
    ]) {
      await page.setViewportSize({ width, height: width === 760 ? 580 : width < 681 ? 844 : 882 });
      await checkToolbar();
      const clipped = await page.evaluate(() =>
        [
          ...document.querySelectorAll(
            'body,.desk,.bar,.tools,.gradeHead,#adjustments,.tray,#inputMode',
          ),
        ]
          .filter((t) => t.scrollWidth > t.clientWidth + 1)
          .map((t) => t.className || t.id),
      );
      assert.deepEqual(clipped, [], 'Overflow at ' + width);
      if ([1400, 946, 760, 390].includes(width)) await shot('window-' + width);
      if (width === 390) {
        await click('#expandDeck');
        await galleryReady();
        assert.ok(
          await page.locator('#details').evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
        );
        await shot('narrow-gallery');
        await click('#cancel');
      }
      await expand(true);
      await show('pair');
      await checkToolbar();
      if (width === 390) {
        await show('stacked');
        await shot('mobile-pair');
      }
      await show('after');
      await expand(false);
    }
    console.log('Drag, keyboard order, persistence, post-first import and resize passed');
    // Send a real pair of touch points to the narrow canvas in Chromium.
    const touch = await page.context().newCDPSession(page);
    await touch.send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 2 });
    const pinch = (canvas, type, radius, alongY) =>
      touch.send('Input.dispatchTouchEvent', {
        type,
        touchPoints: radius
          ? [-1, 1].map((side, id) => ({
              x: canvas.x + canvas.width / 2 + (alongY ? 0 : side * radius),
              y: canvas.y + canvas.height / 2 + (alongY ? side * radius : 0),
              id,
            }))
          : [],
      });
    for (const [width, height] of [
      [929, 580],
      [320, 844],
    ]) {
      await page.setViewportSize({ width, height });
      for (const name of ['pair', 'after']) {
        await show(name);
        const canvas = await page.locator('#stage').boundingBox();
        for (const alongY of [false, true]) {
          await pinch(canvas, 'touchStart', 32, alongY);
          await pinch(canvas, 'touchMove', 64, alongY);
          await pinch(canvas, 'touchEnd', 0);
          await page.waitForFunction(() => !contacts.size && zoom > 1.9 && zoom < 2.1);
          assert.ok(await page.evaluate(() => Math.hypot(dx, dy) < 1));
          await click('#fit');
        }
      }
    }
    await touch.send('Emulation.setTouchEmulationEnabled', { enabled: false });
    await touch.detach();
    await click('#setupSingle');
    await page.setInputFiles('#refFile', '2026-05-31.tif');
    await shot('narrow-reference');
    await click('#cancelSetup');
    assert.ok(!requests.includes('/demo'));
    assert.deepEqual(errors, []);
    console.log('Workspace checks passed');
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
