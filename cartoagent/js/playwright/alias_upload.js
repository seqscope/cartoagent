// cartoagent: upload factor names (an alias TSV) into the factor-set layers of a RESTORED CartoScope Bookmark
// session (rendered by `cartoagent cartoscope script alias-upload`; every value comes from CFG and WANT, which that
// command writes from a Names table and checks against the Model: one name per Factor 0..K-1, none empty, no draft
// names unless the user allowed them).
// Run it with the Playwright MCP tool browser_run_code_unsafe({ filename }) from the directory the runner was started
// in; the alias file and js/fiber.js must lie under .playwright-mcp/. It reads the Bookmark and changes only this
// tab's session (aliases are session state until a Bookmark is saved). It saves NOTHING: once every layer is
// verified, save a new Bookmark with save_bookmark.js after the user approved that Bookmark. The old Bookmark is
// never changed.
// The Upload Alias file chooser is intercepted by the Playwright MCP: a waitForEvent('filechooser') inside run_code
// never resolves, and the call returns with "Modal state: File chooser" as soon as the chooser opens. So the script
// keeps its place in window.__aliasUpload on the page and does the next step on every call:
//    call 1  open the Bookmark; layer 1: show its row -> bind the Factor drawer -> Export Alias (backup) ->
//            Upload Alias (the chooser opens; the call returns)
//    browser_file_upload({ paths: [CFG.aliasFile] })
//    call 2  check layer 1 (K/K names in the drawer's Overview grid) -> hide its row again; layer 2's leg ...
//    ...
//    last    check the last layer -> return {ready: true, next: 'save-bookmark'}
// Every further call returns the same report; reload the page to start over. Every click on a layer row is polled
// for its effect and re-clicked once (the list re-renders after a Hide/Show, and a click on a stale element is lost);
// a leg that fails leaves the state where it was, so the next call retries it. A hidden row's drawer button does
// nothing on a restored session, so each layer is shown, bound and hidden again.
// CFG.mode 'check' does no upload: it opens CFG.bookmark in a second page and reads every layer's names against WANT
// (use it on the new Bookmark after the save, to check that the names were saved with it). With CFG.roiCount it also
// checks the ROI count of that session (roiOk); ok needs both.
async (page) => {
  const CFG = __CFG__;
  const want = __WANT__;
  const K = CFG.nFactors;
  const wait = (ms) => page.waitForTimeout(ms);
  const tag = new Date().toISOString().slice(0, 10);
  const load = () => page.evaluate(() => window.__aliasUpload || null);
  const save = (S) => page.evaluate((s) => { window.__aliasUpload = s; }, S);
  const matchOf = (g) => g.filter(([id, a]) => want[id] === a).length;
  // the helpers take the page they act on: the check mode runs the same bind on a second page
  const gridOn = (pg) => pg.evaluate(() => { const g = window._cartoFiber.gridApi('factorOverview'); return g.api.getSortedRowIds().map(id => { const r = g.api.getRow(id); return [String(r.id), String(r.alias)]; }); });
  const grid = () => gridOn(page);
  const rowOn = (pg, name) => pg.getByRole('button', { name: /^(Hide|Show) Layer / }).filter({ hasText: name }).first();
  const paperOn = (pg) => pg.locator('.MuiDrawer-paper').filter({ hasText: 'Number of Factor Layers' }).first();
  const drawerOpenOn = async (pg) => { const pp = paperOn(pg); return (await pp.count()) ? await pp.isVisible().catch(() => false) : false; };
  const closeDrawerOn = async (pg) => {   // the Factor drawer is DOCKED after an upload (no backdrop; Escape does nothing): its toolbar toggle closes it
    await pg.keyboard.press('Escape'); await pg.waitForTimeout(600);
    for (let t = 0; t < 2 && (await drawerOpenOn(pg)); t++) { await pg.getByRole('button', { name: /Toggle Factor drawer/ }).first().click(); await pg.waitForTimeout(1200); }
    return !(await drawerOpenOn(pg));
  };
  const labelOn = (pg, name) => rowOn(pg, name).evaluate(e => e.querySelector('[aria-label]')?.getAttribute('aria-label') || '');
  const boundAssetOn = async (pg) => { const pp = paperOn(pg); if (!(await pp.count()) || !(await pp.isVisible().catch(() => false))) return null; const head = await pp.evaluate(el => el.innerText.slice(0, 120).replace(/\n+/g, ' | ')); return (head.match(/Layers:\s*\|\s*\d+\s*\|\s*([^|]+)\|/) || [])[1]?.trim() || null; };
  const clickUntil = async (pg, loc, done, what, tries = 2, ms = 6000) => { for (let t = 0; t < tries; t++) { await loc.click({ force: true }); const tE = Date.now(); while (Date.now() - tE < ms) { await pg.waitForTimeout(500); if (await done()) return true; } } throw new Error(what + ' did not take effect'); };
  const bindOn = async (pg, name) => {   // show the row if hidden, bind the drawer from the row's own button, check the binding
    const row = rowOn(pg, name);
    if (!(await row.count())) throw new Error('no layer row "' + name + '" in this session (check --layers against the layer list)');
    const wasHidden = /^Show Layer/.test(await labelOn(pg, name));
    if (wasHidden) await clickUntil(pg, row.locator('[aria-label="Show Layer"] button').first(), async () => /^Hide Layer/.test(await labelOn(pg, name)), name + ': Show Layer');
    await clickUntil(pg, row.locator('[aria-label="Click to display this factor asset in the factor drawer"] button').first(), async () => (await boundAssetOn(pg)) === name, name + ': drawer binding (bound to ' + (await boundAssetOn(pg)) + ')', 2, 10000);
    await pg.waitForTimeout(1500);
    return { wasHidden };
  };
  const hideAgainOn = async (pg, name, wasHidden) => { if (!wasHidden) return false; await clickUntil(pg, rowOn(pg, name).locator('[aria-label="Hide Layer"] button').first(), async () => /^Show Layer/.test(await labelOn(pg, name)), name + ': Hide Layer'); return true; };
  const openSession = async (pg) => {   // open CFG.bookmark, load fiber.js, open the layer drawer
    await pg.goto(CFG.bookmark);
    await pg.getByRole('button', { name: 'Toggle ROI drawer to create and compare regions.' }).waitFor({ state: 'visible', timeout: 180000 });
    await pg.addScriptTag({ path: CFG.fiberJs });
    await pg.waitForFunction(() => { try { window._cartoFiber.findMapDraw(); return true; } catch (e) { return false; } }, null, { timeout: 120000 });
    await pg.waitForTimeout(8000);   // a Bookmark restores lazily: ROIs first, then the layers
    if (!(await pg.locator('input[placeholder="Search layers…"]').count())) { await pg.getByRole('button', { name: 'Toggle Layer drawer.' }).click(); await pg.waitForTimeout(1500); }
    return pg.evaluate(() => { try { return window._cartoFiber.findShapeArray().length; } catch (e) { return 0; } });
  };
  // read every layer's names on a page against WANT (the check mode, on a second page)
  const checkLayers = async () => {
    const p2 = await page.context().newPage(); const tR = Date.now(); let res;
    try {
      const roiN = await openSession(p2);
      const per = {};
      for (const name of CFG.layers) {
        const { wasHidden } = await bindOn(p2, name); const g = await gridOn(p2);
        per[name] = { wasHidden, rows: g.length, match: matchOf(g), mismatches: g.filter(([id, a]) => want[id] !== a).slice(0, 3) };
        await closeDrawerOn(p2); await hideAgainOn(p2, name, wasHidden);
      }
      // --roi-count holds in check mode too: a saved Bookmark that lost ROIs is not ok
      const roiOk = CFG.roiCount == null || roiN === CFG.roiCount;
      const ok = roiOk && CFG.layers.every(n => per[n].rows === K && per[n].match === K);
      res = { ms: Date.now() - tR, roiN, roiCount: CFG.roiCount, roiOk, per, ok };
    } catch (e) { res = { error: String(e).slice(0, 300), ok: false }; }
    await p2.close(); return res;
  };
  if (CFG.mode === 'check') return JSON.stringify({ bookmark: CFG.bookmark, nFactors: K, check: await checkLayers() }, null, 1);

  // one layer's upload leg: bind, back up the current names, open the Upload Alias chooser and RETURN (the caller
  // feeds the chooser with browser_file_upload, then calls this file again)
  const uploadLeg = async (S, i) => {
    const name = CFG.layers[i]; const { wasHidden } = await bindOn(page, name);
    const before = await grid(); if (before.length !== K) throw new Error(name + ': the Overview grid has ' + before.length + ' rows, the Model has ' + K + ' Factors (is this layer a layer of the Model?)');
    const aliasBtn = page.locator('button').filter({ hasText: /^Alias$/ }).first();
    await aliasBtn.click(); await wait(800);
    const exp = page.locator('[role="menuitem"]', { hasText: /Export Alias/ }).first();
    let dl = null;
    if ((await exp.getAttribute('aria-disabled')) === 'true') { await page.keyboard.press('Escape'); }   // a layer without an alias file: no backup (closes the menu only)
    else { [dl] = await Promise.all([page.waitForEvent('download', { timeout: 20000 }).catch(() => null), exp.click()]); }
    const backup = dl ? CFG.backupDir + '/alias_backup_' + name.replace(/[^A-Za-z0-9._-]+/g, '_') + '_' + tag + '.tsv' : null; if (dl) await dl.saveAs(backup);
    await wait(800);
    S.stage = 'chooser-open'; S.i = i; S.pending = { layer: name, wasHidden, before: before.slice(0, 2), matchBefore: matchOf(before), backup };
    S.T['upload_open_' + name] = Date.now() - S.t0; await save(S);   // the state is on the page BEFORE the chooser opens (the call may return abruptly)
    await aliasBtn.click(); await wait(800);
    await page.locator('[role="menuitem"]', { hasText: /Upload Alias/ }).first().click();   // the chooser opens here; under the MCP this call now returns "Modal state: File chooser"
    await wait(1500);
    return { next: 'browser_file_upload', paths: [CFG.aliasFile], layer: name, then: 'call this file again' };
  };
  const finish = async (S) => {   // every layer checked: stop here; the save is a separate, approved step
    S.stage = 'done';
    S.report = { ready: true, next: 'save-bookmark', bookmark: CFG.bookmark, draftNames: CFG.draftNames, nFactors: K, roiN: S.roiN, T: S.T, results: S.results,
      note: 'the names are in this tab only; save a new Bookmark with save_bookmark.js after the user approved it, then run this script in check mode on the new Bookmark' };
    await save(S); return S.report;
  };

  let S = await load();
  if (S && S.key !== CFG.runKey) throw new Error('this page holds the state of another alias upload (' + String(S.key) + '); reload the page to start over');
  if (S && S.stage === 'done') return JSON.stringify({ note: 'this run already finished; reload the page to start over', report: S.report }, null, 1);
  if (S && S.stage === 'verified') return JSON.stringify(S.i + 1 < CFG.layers.length ? await uploadLeg(S, S.i + 1) : await finish(S), null, 1);   // re-entry after a failed leg
  if (!S) {   // call 1: open the Bookmark, then the first layer's leg
    S = { key: CFG.runKey, stage: 'restoring', i: -1, results: [], T: {}, t0: Date.now() };
    S.roiN = await openSession(page); S.T.restored = Date.now() - S.t0;
    if (CFG.roiCount != null && S.roiN !== CFG.roiCount) throw new Error('the restored session has ' + S.roiN + ' ROIs, expected ' + CFG.roiCount + ' (a restore that lost ROIs is refused)');
    await save(S);
    return JSON.stringify(await uploadLeg(S, 0), null, 1);
  }
  if (S.stage === 'restoring') return JSON.stringify(await uploadLeg(S, 0), null, 1);   // call 1 failed in the first leg
  if (S.stage !== 'chooser-open' || !S.pending) throw new Error('unexpected state ' + JSON.stringify(S).slice(0, 200));
  // call 2+: the caller fed the chooser for layer S.i: check the drawer's grid against WANT, then hide the row again
  const { layer, wasHidden, before, matchBefore, backup } = S.pending; S.T['upload_fed_' + layer] = Date.now() - S.t0;
  let after = await grid(); for (let k = 0; k < 12 && matchOf(after) < K; k++) { await wait(1500); after = await grid(); }
  const match = matchOf(after); const mism = after.filter(([id, a]) => want[id] !== a).slice(0, 3);
  if (match !== K) throw new Error(layer + ': only ' + match + '/' + K + ' names match after the upload (' + matchBefore + '/' + K + ' before); e.g. ' + JSON.stringify(mism) + '. Call this file again to read the grid once more; if it still fails, reload the page to start over (the file chooser is closed and cannot be fed again)');
  await closeDrawerOn(page); const rehidden = await hideAgainOn(page, layer, wasHidden);
  S.results.push({ layer, before, after: after.slice(0, 2), matchBefore, match, backup, wasHidden, rehidden }); S.pending = null; S.stage = 'verified'; S.T['verified_' + layer] = Date.now() - S.t0; await save(S);
  return JSON.stringify(S.i + 1 < CFG.layers.length ? await uploadLeg(S, S.i + 1) : await finish(S), null, 1);
}
