// cartoagent: save the current CartoScope session as ONE Unlisted bookmark (rendered by `cartoagent cartoscope
// script save-bookmark`). Run it ONLY after the user approved this bookmark (its title and description), with the
// Playwright MCP tool browser_run_code_unsafe({ filename }), in the tab that holds the session (for example the
// one review_session.js prepared). A bookmark save is a write to CartoScope under the user's account: one save per
// approval, never in a loop.
// What it does: refuses when Save is disabled (a guest session: sign in first) -> reads the session it is about to
// save (ROI count, gene layers and colours, factor layers) -> opens "Save and share current work" -> types the
// title and description -> selects CFG.visibility (Unlisted) and checks it is selected before Create -> Create ->
// reads the bookmark URL from the clipboard -> reopens the URL in a second page and compares the restore with the
// saved session -> returns {url, restoreOk, before, restore}.
async (page) => {
  const CFG = __CFG__;
  const T = {}; const t0 = Date.now(); const mark = (k) => { T[k] = Date.now() - t0; };
  const wait = (ms) => page.waitForTimeout(ms);
  const dlg = page.locator('[role="dialog"]');
  const hasFiber = (p) => p.evaluate(() => { try { window._cartoFiber.findMapDraw(); return true; } catch (e) { return false; } });
  const ensureFiber = async (p) => {
    if (await hasFiber(p)) return true;
    if (!CFG.fiberJs) return false;
    await p.addScriptTag({ path: CFG.fiberJs });
    await p.waitForFunction(() => { try { window._cartoFiber.findMapDraw(); return true; } catch (e) { return false; } }, null, { timeout: 120000 });
    return true;
  };
  // findShapeArray() throws while a page has no shape array (no ROIs yet, or ROIs not restored yet): count 0 then
  const snapshot = (p) => p.evaluate(() => {
    const ls = window._cartoFiber.findMapDraw().map.getStyle().layers;
    const strip = (id) => id.replace(/-[0-9a-f-]{20,}.*$/, '');
    let roiN = 0;
    try { roiN = window._cartoFiber.findShapeArray().length; } catch (e) { roiN = 0; }
    return {
      roiN,
      genePaint: ls.filter(l => /^l-gene/.test(l.id)).map(l => strip(l.id).replace(/^l-gene-/, '') + ':' + String(l.paint['circle-color']).toUpperCase()).sort(),
      factorLayers: ls.filter(l => /^l-factor/.test(l.id)).map(l => ({ id: strip(l.id), vis: (l.layout && l.layout.visibility) || 'visible' })),
    };
  });

  // 1. Save must be enabled: a guest (not signed in) session greys the bookmark icon
  const save = page.locator('[aria-label^="Save and share current work"] button').first();
  if (!(await save.count())) throw new Error('no "Save and share current work" button on this page: open the CartoScope session first');
  if (await save.isDisabled()) throw new Error('Save is disabled: the browser is not signed in to CartoScope (guest session). Sign in through the account icon ("Login with Google") in this browser profile, then run this script again. Nothing was saved.');
  const fiber = await ensureFiber(page);
  const before = fiber ? await snapshot(page) : null;
  mark('checked');

  // 2. the dialog: title, description, visibility (checked before Create), Create
  await page.context().grantPermissions(['clipboard-read', 'clipboard-write']);
  await page.evaluate(() => navigator.clipboard.writeText('SENTINEL'));
  await save.click();
  await dlg.waitFor({ state: 'visible', timeout: 15000 }); await wait(600);
  const dlgText = await dlg.evaluate(d => d.innerText.replace(/\n+/g, ' | ').slice(0, 400));
  const boxes = dlg.getByRole('textbox');
  await boxes.nth(0).click(); await page.keyboard.type(CFG.title);
  await boxes.nth(1).click(); await page.keyboard.type(CFG.description);
  const radio = dlg.getByRole('radio', { name: CFG.visibility, exact: true });
  const option = dlg.getByText(new RegExp('^' + CFG.visibility + '$')).first();
  if (await option.count()) await option.click().catch(() => null);
  await wait(300);
  let selected = (await radio.count()) ? await radio.first().isChecked() : false;
  if (!selected && (await radio.count())) { await radio.first().check({ force: true }).catch(() => null); await wait(300); selected = await radio.first().isChecked(); }
  if (!selected) {
    await page.keyboard.press('Escape');
    throw new Error('could not select "' + CFG.visibility + '" in the save dialog (dialog: ' + dlgText + '). Nothing was saved.');
  }
  const typed = await dlg.evaluate(d => [...d.querySelectorAll('input[type="text"], input:not([type]), textarea')].map(i => i.value));
  if (!typed.includes(CFG.title)) { await page.keyboard.press('Escape'); throw new Error('the title did not land in the dialog (' + JSON.stringify(typed) + '). Nothing was saved.'); }
  await page.mouse.move(5, 5); await wait(600);   // the visibility radio's tooltip covers Create
  const create = dlg.locator('button', { hasText: /^Create$/ });
  try { await create.click({ timeout: 5000 }); } catch (e) { await create.dispatchEvent('click'); }
  let url = null; const tB = Date.now();
  while (Date.now() - tB < 30000) { await wait(1000); url = await page.evaluate(() => navigator.clipboard.readText()); if (/bookmark=/.test(url)) break; }
  if (!/bookmark=/.test(url || '')) return { url: null, saved: 'unknown', error: 'no bookmark URL on the clipboard after 30 s: look at the page before saving again (a second save makes a second bookmark)', T, dlgText };
  mark('bookmarked');

  // 3. fresh-load restore check in a second page (the Factor-drawer solo set is NOT applied by a restore)
  let restore = null, restoreOk = null;
  const p2 = await page.context().newPage(); const tR = Date.now();
  try {
    await p2.goto(url);
    await p2.getByRole('button', { name: 'Toggle ROI drawer to create and compare regions.' }).waitFor({ state: 'visible', timeout: 180000 });
    if (await ensureFiber(p2)) {
      const want = before ? before.genePaint.length : 0;
      let snap = await snapshot(p2);
      while (Date.now() - tR < 120000 && (snap.genePaint.length < want || (before && snap.roiN < before.roiN))) { await p2.waitForTimeout(2000); snap = await snapshot(p2); }
      await p2.waitForTimeout(3000); snap = await snapshot(p2);
      restore = Object.assign({ ms: Date.now() - tR }, snap);
      if (before) {
        const diffs = [];
        if (snap.roiN !== before.roiN) diffs.push('ROIs ' + snap.roiN + ' vs ' + before.roiN);
        if (JSON.stringify(snap.genePaint) !== JSON.stringify(before.genePaint)) diffs.push('gene layers/colours differ');
        const fv = (x) => JSON.stringify(x.factorLayers.map(f => f.id + ':' + f.vis).sort());
        if (fv(snap) !== fv(before)) diffs.push('factor layers/visibility differ');
        restoreOk = diffs.length === 0; restore.diffs = diffs;
      }
    } else {
      restore = { ms: Date.now() - tR, rows: await p2.getByRole('button', { name: /^(Hide|Show) Layer / }).count(), note: 'no fiber module: ROI and layer paint not compared' };
    }
  } catch (e) { restore = { error: String(e).slice(0, 300), ms: Date.now() - tR }; restoreOk = false; }
  await p2.close();
  mark('restoreChecked');
  return { url, title: CFG.title, visibility: CFG.visibility, restoreOk, before, restore, T };
}
