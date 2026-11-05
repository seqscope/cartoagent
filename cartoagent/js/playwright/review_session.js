// cartoagent: CartoScope review session as ONE Playwright script (rendered by `cartoagent cartoscope script
// review-session`; every value comes from CFG, which that command writes and checks against the Dataset).
// Run it with the Playwright MCP tool browser_run_code_unsafe({ filename }) from the directory the runner was
// started in (the repository root); the staged files must lie under .playwright-mcp/ (`cartoscope stage
// --playwright NAME`). It reads the public Dataset and the user's own browser session; it saves NOTHING: the
// session lives only in this tab until a bookmark is saved with the separate save_bookmark.js, after the user
// approved that bookmark.
// What it does, in order (draw order = add order, latest on top, so layers go in bottom-up and the ROIs after the
// layers that must sit under them): open the zero-ROI launch URL -> Load -> add the layers under the ROIs
// (backgrounds, factor sets; a factor set may get a mode, a Factor-drawer solo set and be hidden) -> ROI drawer ->
// Upload (multi-file input) -> verify N ROIs and no duplicate titles -> ROI fill opacity in bulk -> gene groups
// over the ROIs with pinned colours -> frame the first ROI -> return {ready: true, ...}.
// Gene groups carry a pinned colour (Edit Layer -> swatch -> HEX field, fill() not typing); CartoScope otherwise
// assigns colours by insertion order, so a new group would recolour the ones the reviewer knows. A factor layer in
// RAW_PIXEL mode with factorSubset gets its solo set by double-clicks in the Factor drawer (CartoScope stores the
// set in a bookmark but does not apply it to the map on restore: one double-click pair re-applies it).
async (page) => {
  const CFG = __CFG__;
  const T = {}; const t0 = Date.now(); const mark = (k) => { T[k] = Date.now() - t0; };
  const wait = (ms) => page.waitForTimeout(ms);
  const dlg = page.locator('[role="dialog"]');
  const reEsc = (s) => String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const layerRows = () => page.getByRole('button', { name: /^(Hide|Show) Layer / });
  const layerNames = () => layerRows().evaluateAll(els => els.map(e => e.innerText.replace(/\n+/g, ' | ').slice(0, 80)));
  const rowByText = (t) => layerRows().filter({ hasText: t }).first();
  // Edit-Layer popovers and the Load menu leave an invisible full-screen MuiBackdrop that Escape does NOT remove
  // (it blocks every later click); click it away, then Escape for dialogs.
  const closeAll = async () => { for (let i = 0; i < 3; i++) { const bd = page.locator('.MuiBackdrop-root').first(); if (!(await bd.count())) break; await bd.click({ position: { x: 10, y: 400 }, force: true }).catch(() => null); await wait(250); } await page.keyboard.press('Escape'); await wait(250); };
  const shapeCount = () => page.evaluate(() => { try { return window._cartoFiber.findShapeArray().length; } catch (e) { return 0; } });
  const isRoiRow = (n) => CFG.group ? n.includes('| ' + CFG.group + '/') : CFG.roiTitles.some(t => n.includes('| ' + t));

  // 1. launch a zero-ROI session
  await page.goto(CFG.launchUrl);
  await page.locator('[role="dialog"] button', { hasText: /^Load$/ }).click({ timeout: 60000 });
  const roiBtn = page.getByRole('button', { name: 'Toggle ROI drawer to create and compare regions.' });
  await roiBtn.waitFor({ state: 'visible', timeout: 180000 });
  await page.waitForFunction((cat) => document.body.innerText.includes('Dataset ID: ' + cat), CFG.catalogId, { timeout: 120000 })
    .catch(() => { throw new Error('the page does not show Dataset ID: ' + CFG.catalogId + ' (wrong launch URL or catalogId)'); });
  await page.addScriptTag({ path: CFG.fiberJs });
  await page.waitForFunction(() => { try { window._cartoFiber.findMapDraw(); return true; } catch (e) { return false; } }, null, { timeout: 120000 });
  mark('sessionReady');
  if (await shapeCount()) throw new Error('launch session is not empty: ' + (await shapeCount()) + ' ROIs');
  // the layer drawer starts CLOSED on a launch session; its Load button only exists while open
  if (!(await page.locator('input[placeholder="Search layers…"]').count())) { await page.getByRole('button', { name: 'Toggle Layer drawer.' }).click(); await wait(1500); }
  await page.getByRole('button', { name: 'Add gene, factor, or background layers.' }).waitFor({ state: 'visible', timeout: 15000 });

  // 2. layers, bottom-up
  const openLoad = async (item) => { await closeAll(); await page.getByRole('button', { name: 'Add gene, factor, or background layers.' }).click(); await wait(700); await page.getByText(item, { exact: true }).click(); await dlg.waitFor({ state: 'visible', timeout: 15000 }); await wait(800); };
  // the Load-dialog list item of a layer: the exact label when CFG gives one, else '<model id>: ...' for a factor
  // set, else the one item that contains the background name (case-insensitive)
  const findItem = async (L) => {
    const m = L.match || {};
    const tries = [];
    if (m.exact) tries.push(['exact', dlg.getByText(m.exact, { exact: true })]);
    for (const id of (m.ids || [])) tries.push(['id', dlg.getByText(new RegExp('^\\s*' + reEsc(id) + '\\s*(:|$)'))]);
    if (m.contains) tries.push(['contains', dlg.getByText(new RegExp(reEsc(m.contains), 'i'))]);
    for (const [how, loc] of tries) {
      const n = await loc.count(); if (!n) continue;
      const texts = [...new Set((await loc.allInnerTexts()).map(t => t.trim()))];
      if (how === 'contains' && texts.length > 1) throw new Error('several Load-dialog items match "' + m.contains + '": ' + texts.join(' / ') + ' (give label=<exact text>)');
      return { loc: loc.first(), text: texts[0] };
    }
    const all = await dlg.evaluate(d => d.innerText.replace(/\n+/g, ' / ').slice(0, 400));
    throw new Error('no Load-dialog item for ' + L.kind + ' ' + L.name + ' (dialog: ' + all + ')');
  };
  const pickItem = async (L) => {
    const it = await findItem(L);
    const box = it.loc.locator('xpath=preceding-sibling::*[name()="svg"][1]');
    if (await box.count()) await box.click(); else await it.loc.click();
    await wait(250);
    return it.text;
  };
  const done = async () => { await dlg.locator('button', { hasText: /^Done$/ }).click(); await wait(2500); };
  const setFilter = (gene) => page.evaluate((gene) => { const d = document.querySelector('[role="dialog"]'); const g = window._cartoFiber.gridApi((row) => !!row && ('gene' in row), { rootElement: d }); g.api.setFilterModel({ items: gene ? [{ field: 'gene', operator: 'equals', value: gene }] : [] }); }, gene);
  const setRange = async (row, idx, value) => { // Edit Layer popover: range 0 = opacity, 1 = radius
    await row.locator('[aria-label="Edit Layer"] button').first().dispatchEvent('click'); await wait(600);   // the tooltip span intercepts real pointer events on some rows
    const pop = page.locator('.MuiPopover-root').last();
    await page.locator('input[type="range"]').nth(idx).waitFor({ state: 'attached', timeout: 10000 });
    await page.locator('input[type="range"]').nth(idx).evaluate((el, v) => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, v); el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true })); }, String(value));
    await wait(300); const txt = await pop.evaluate(p => p.innerText.replace(/\n+/g, ' ').slice(0, 200)); await closeAll(); return txt;
  };
  // the solo set as painted: a number = none; ONE factor = a `case`/`in` expression with `["literal",[f,"f"]]`;
  // two or more = a `match` of (label, opacity) pairs (measured on the 2026-09-05 build)
  const soloParse = (o) => { if (typeof o !== 'object' || !o) return []; if (o[0] === 'case') { const m = JSON.stringify(o).match(/\["literal",\[([^\]]*)\]\]/); return m ? [...new Set(m[1].split(',').map(x => +x.replace(/"/g, '')).filter(x => !isNaN(x)))].sort((a, b) => a - b) : []; } if (o[0] === 'match') { const on = []; for (let i = 2; i + 1 < o.length; i += 2) if (o[i + 1] > 0.5) on.push(+o[i]); return on.sort((a, b) => a - b); } return []; };
  const added = [];
  const addLayers = async (list) => { for (const L of list) {
    const before = (await layerNames()).length;
    let label;
    if (L.kind === 'bg') { await openLoad('Background Layer'); label = await pickItem(L); await done(); }
    else if (L.kind === 'factor') { await openLoad('Factor Set Layer'); label = await pickItem(L); await done(); }
    else if (L.kind === 'gene') {
      await openLoad('Gene (Gene Group) Layer');
      // always Group mode (switch -> tick each gene -> name -> Add -> Done): Individual mode does not add reliably
      // under automation, and a group of one gene is fine
      const sw = dlg.locator('.MuiSwitch-root input[type="checkbox"]').first();
      if (!(await sw.isChecked())) { await sw.click(); await wait(400); }
      for (const g of L.genes) {
        await setFilter(g); await wait(600);
        const r = dlg.locator(`.MuiDataGrid-row[data-id="${g}"]`);
        await r.waitFor({ state: 'attached', timeout: 10000 }).catch(() => { throw new Error('gene ' + g + ' not in the Load dialog of this Dataset'); });
        await r.locator('input[type="checkbox"]').first().click();
        await wait(300);
      }
      await setFilter(null); await wait(300);
      await dlg.locator('input[placeholder="Optional name..."]').fill(L.group); await dlg.locator('button', { hasText: /^Add$/ }).first().click(); await wait(500);
      await done();
      label = L.group;
    } else throw new Error('unknown layer kind ' + L.kind);
    const names = await layerNames();
    if (names.length !== before + 1 || !names.some(n => n.includes(label))) throw new Error('layer not added: ' + label + ' — list: ' + names.slice(0, 6).join(' / '));
    const row = rowByText(label);
    const tweaks = {};
    if (L.mode) { // factor-set rows carry a second combobox (CELLS | BOUNDARIES | RAW_PIXEL | RASTER | CELL&BOUND)
      await row.getByRole('combobox').nth(1).click(); await wait(500);
      await page.locator('[role="option"]', { hasText: new RegExp('^' + reEsc(L.mode) + '$') }).click(); await wait(1500);
      tweaks.mode = await row.getByRole('combobox').nth(1).innerText();
      if (tweaks.mode.trim() !== L.mode) throw new Error('mode not set for ' + label + ': ' + tweaks.mode);
    }
    if (L.opacity != null) tweaks.opacity = await setRange(row, 0, L.opacity);
    if (L.radius != null) tweaks.radius = await setRange(row, 1, L.radius);
    if (L.color) { // Edit Layer -> colour swatch -> HEX field (a react-controlled input: fill() sets it whole; typing char by char lands on #000000)
      await row.locator('[aria-label="Edit Layer"] button').first().dispatchEvent('click'); await wait(700);
      await page.locator('[aria-label="Click to change the color manually"]').last().click({ force: true }); await wait(700);
      const hexIdx = await page.locator('input').evaluateAll(els => els.findIndex(e => /^#[0-9A-Fa-f]{6}$/.test(String(e.value))));
      if (hexIdx < 0) throw new Error('colour picker HEX field not found for ' + label);
      const hex = page.locator('input').nth(hexIdx); await hex.fill(L.color); await wait(400); await hex.press('Enter'); await wait(300);
      await closeAll(); await closeAll();
      const got = await page.evaluate((genes) => { const ls = window._cartoFiber.findMapDraw().map.getStyle().layers; return genes.map(g => { const l = ls.find(l => l.id.startsWith('l-gene-' + g + '-')); return l ? String(l.paint['circle-color']) : 'missing'; }); }, L.genes || []);
      if (!got.every(c => c.toUpperCase() === L.color.toUpperCase())) throw new Error('colour not applied for ' + label + ': ' + got.join(','));
      tweaks.color = got[0];
    }
    if (L.factorSubset) { // Factor drawer bound to THIS row (its own button; the drawer's asset combobox re-targets a layer instead) -> double-click = solo toggle, accumulating
      await row.locator('[aria-label="Click to display this factor asset in the factor drawer"] button').first().dispatchEvent('click'); await wait(3000);
      const paper = page.locator('.MuiDrawer-paper').filter({ hasText: 'Number of Factor Layers' }).first();
      const asset = await paper.getByRole('combobox').first().innerText();
      if (!asset.includes(label.split(':')[0].trim())) throw new Error('Factor drawer bound to ' + asset + ', not ' + label);
      const smi = await paper.evaluate(p => { const t = p.innerText; const i = t.indexOf('Spatial Map Interaction'); return t.slice(i, i + 60).replace(/\n+/g, ' '); });
      if (!/Double-Click/.test(smi)) throw new Error('spatial map interaction unavailable (' + smi + ') — mode ' + (tweaks.mode || 'unset'));
      const soloSet = () => page.evaluate(({ mode, parse }) => { const l = window._cartoFiber.findMapDraw().map.getStyle().layers.filter(l => l.id.startsWith('l-factor-' + mode)).pop(); /* newest layer of this mode: a second factor layer in the same mode must not read the first one's paint */ if (!l) return null; return (new Function('return ' + parse)())(l.paint['circle-opacity']); }, { mode: L.mode, parse: soloParse.toString() });
      // one double-click per TILE (the tile grid's p.MuiTypography-t14_B, not the header count "Number of Factor
      // Layers: N" nor the factor table's cells), each verified on the map paint and retried up to 3 times
      for (const f of L.factorSubset) { let ok = false; for (let k = 0; k < 3 && !ok; k++) { await paper.locator(`xpath=.//div[contains(@class,'MuiCollapse-wrapperInner')]//p[contains(@class,'MuiTypography-t14_B') and normalize-space(text())='${f}' and not(ancestor::*[@role='gridcell'])]`).first().dblclick(); await wait(1200); ok = ((await soloSet()) || []).includes(f); } if (!ok) throw new Error('factor ' + f + ' did not join the solo set of ' + label); }
      await wait(1500);
      const on = await soloSet(); const want = [...L.factorSubset].sort((a, b) => a - b);
      if (JSON.stringify(on) !== JSON.stringify(want)) throw new Error('solo set mismatch: got ' + JSON.stringify(on) + ' want ' + JSON.stringify(want));
      tweaks.factorSubset = on;
      // the drawer is a modal: while open it aria-hides the layer list (role queries return nothing) -> close it and wait for the rows to come back
      const drawerShown = async () => { const b = await paper.boundingBox().catch(() => null); return !!b && b.width > 50 && b.x < 5000; };
      await page.keyboard.press('Escape'); await wait(1000);
      if (await drawerShown()) { const bd = page.locator('.MuiBackdrop-root').last(); if (await bd.count()) await bd.click({ position: { x: 700, y: 150 }, force: true }).catch(() => null); await wait(1000); }
      if (await drawerShown()) { const x = paper.locator('svg[data-testid="CloseIcon"], svg[data-testid="ClearIcon"]').first(); if (await x.count()) await x.click({ force: true }).catch(() => null); await wait(1000); }
      if (!(await page.locator('input[placeholder="Search layers…"]').count())) { await page.locator('[aria-label="Toggle Layer drawer."] button, button[aria-label="Toggle Layer drawer."]').first().click({ force: true }); await wait(1500); }
      for (let i = 0; i < 40 && !(await layerRows().count()); i++) await wait(500);
      if (!(await layerRows().count())) throw new Error('layer list not back after closing the Factor drawer: drawerShown=' + (await drawerShown()) + ' search=' + (await page.locator('input[placeholder="Search layers…"]').count()) + ' backdrops=' + (await page.locator('.MuiBackdrop-root').count()));
    }
    if (L.hide) { await row.locator('[aria-label="Hide Layer"] button').first().dispatchEvent('click'); await wait(500); tweaks.hidden = /^Show Layer/.test(await row.evaluate(e => e.querySelector('[aria-label="Show Layer"]') ? 'Show Layer' : 'Hide Layer')); }
    added.push({ label, tweaks });
  } };
  await addLayers(CFG.layersUnderRois);
  mark('layersUnderAdded');

  // 3. ROIs (above the layers added so far, below the gene dots)
  await closeAll();
  await roiBtn.click(); await wait(2000);
  await page.evaluate(() => { const b = [...document.querySelectorAll('button')].find(b => (b.textContent || '').trim() === 'Upload' && [...b.parentElement.querySelectorAll('button')].some(x => (x.textContent || '').trim() === 'Manage')); if (!b) throw new Error('ROI toolbar Upload button not found'); b.click(); });
  const input = page.locator('input[type="file"][accept*=".geojson"]');   // pinned: a generic file input may be the alias-TSV one
  await input.waitFor({ state: 'attached', timeout: 15000 });
  const tUp = Date.now();
  await input.setInputFiles(CFG.roiFiles.map(f => CFG.roiDir + '/' + f));
  let n = 0, last = -1, stableSince = Date.now(), allAt = null;
  while (Date.now() - tUp < 240000) {
    n = await shapeCount();
    if (n >= CFG.roiFiles.length && allAt === null) allAt = Date.now() - tUp;
    if (n !== last) { last = n; stableSince = Date.now(); } else if (n > 0 && Date.now() - stableSince > 5000) break;
    await wait(250);
  }
  T.uploadAllMs = allAt; T.uploadN = n;
  const census = await page.evaluate(() => { const a = window._cartoFiber.findShapeArray(); const c = {}; a.forEach(r => { c[r.title] = (c[r.title] || 0) + 1; }); return { n: a.length, dups: Object.entries(c).filter(([k, v]) => v > 1), st: a.reduce((m, r) => { m[r.status] = (m[r.status] || 0) + 1; return m; }, {}), titles: a.map(r => r.title) }; });
  const missing = CFG.roiTitles.filter(t => !census.titles.includes(t));
  if (census.n !== CFG.roiFiles.length || census.dups.length || missing.length) throw new Error('upload census off: ' + JSON.stringify({ n: census.n, want: CFG.roiFiles.length, dups: census.dups, missing: missing.slice(0, 10) }));
  delete census.titles;
  mark('roisUploaded');
  // ROI fill opacity in bulk: Type chip "ROI" (filters the list) -> "Select all" -> "Change opacity and radius for
  // selected" (a popover with two live ranges: opacity, radius) -> close -> unselect -> unfilter. The upload's fill
  // (0.8) hides the nuclei and molecules inside the outline.
  if (CFG.roiOpacity != null) {
    await closeAll();
    const typeRow = page.locator(':text-is("Type:")').locator('xpath=..');
    await typeRow.getByText('ROI', { exact: true }).click(); await wait(600);
    // the header checkbox is labelled "Select all" until every listed row is selected, then "Deselect all";
    // the bulk buttons' disabled state is NOT reliable (measured enabled with nothing selected)
    const selBox = page.locator('[aria-label$="all"] input[type="checkbox"]').first();
    const selLabel = () => page.evaluate(() => [...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).find(a => /all$/i.test(a)) || null);
    if ((await selLabel()) !== 'Deselect all') { await selBox.click(); await wait(400); }
    if ((await selLabel()) !== 'Deselect all') throw new Error('could not select all ROI rows (label: ' + (await selLabel()) + ')');
    await page.locator('[aria-label="Change opacity and radius for selected"] button').first().click(); await wait(800);
    const bulkRange = page.locator('input[type="range"]').nth(0);   // the only range inputs on the page live in the open popover
    await bulkRange.waitFor({ state: 'attached', timeout: 10000 });
    const setBulk = (v) => bulkRange.evaluate((el, v) => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, v); el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true })); }, String(v));
    await setBulk(Math.min(1, CFG.roiOpacity + 0.1)); await wait(300); await setBulk(CFG.roiOpacity);   // two steps: React ignores a set to the value it already shows
    await wait(600); await closeAll();
    if ((await selLabel()) === 'Deselect all') await selBox.click();
    await wait(300); await typeRow.getByText('ROI', { exact: true }).click(); await wait(600);
    const op = await page.evaluate(() => [...new Set(window._cartoFiber.findMapDraw().map.getStyle().layers.filter(l => /^l-roi/.test(l.id)).map(l => l.paint['fill-opacity']))]);
    if (op.length !== 1 || Math.abs(op[0] - CFG.roiOpacity) > 1e-6) throw new Error('ROI opacity not applied: ' + JSON.stringify(op));
    T.roiOpacity = op[0];
  }
  await addLayers(CFG.layersOverRois);
  mark('layersOverAdded');

  // 4. frame the first ROI (1 µm = 1 m of EPSG:3857 -> degrees)
  await page.evaluate(({ title, zoom }) => {
    const { map } = window._cartoFiber.findMapDraw();
    const r = window._cartoFiber.findShapeArray().find(r => r.title === title); if (!r) throw new Error('first ROI not found: ' + title);
    const cs = r.geometry.geometry.coordinates[0][0]; const xs = cs.map(p => p[0]), ys = cs.map(p => p[1]);
    const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cy = (Math.min(...ys) + Math.max(...ys)) / 2, R = 6378137;
    map.jumpTo({ center: [cx / R * 180 / Math.PI, Math.atan(Math.sinh(cy / R)) * 180 / Math.PI], zoom, bearing: 0, pitch: 0 });
  }, { title: CFG.firstRoi, zoom: CFG.zoom });
  await wait(2500);
  const view = await page.evaluate(() => { const { map } = window._cartoFiber.findMapDraw(); const c = map.getCenter(); return { zoom: map.getZoom(), lng: c.lng, lat: c.lat, bearing: map.getBearing(), pitch: map.getPitch() }; });
  const stack = await page.evaluate(() => window._cartoFiber.findMapDraw().map.getStyle().layers.filter(l => !/^gl-draw|^background$/.test(l.id)).map(l => l.id.replace(/-[0-9a-f-]{20,}.*$/, '') + (l.layout && l.layout.visibility === 'none' ? '(hidden)' : '')).reduce((acc, id) => { if (acc[acc.length - 1] && acc[acc.length - 1].id === id) acc[acc.length - 1].n++; else acc.push({ id, n: 1 }); return acc; }, []).map(x => x.n > 1 ? x.id + '×' + x.n : x.id));
  mark('framed');
  // the session is ready for review. No bookmark is saved here: save one with save_bookmark.js only after the
  // user approved that bookmark (title, description, Unlisted).
  return { ready: true, firstRoi: CFG.firstRoi, T, added, census, view, stack, layerList: (await layerNames()).filter(x => !isRoiRow(x)) };
}
