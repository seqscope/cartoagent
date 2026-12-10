# Factor names in a review Bookmark (alias upload)

Names go into a Bookmark file first, through the settings' `names:` line or the Runbook's Names table (skill
`cartoscope-bookmark`, `cartoagent bookmark write`); no browser and no account. The alias upload below, into a
signed-in tab, is the online route, for when the user asks for a link.

A reviewer reads a factor layer more easily with names than with numbers. CartoScope keeps uploaded names
(aliases) per factor layer as session state, and a Bookmark save stores them with the layer. An upload never
changes what other people see in the Catalog, and the old Bookmark is never changed: the names reach a new
Bookmark only.

## Rules

- **Approved names only.** The input is the Runbook's Names table for the Model. `alias-upload` refuses draft
  names unless the user asked for them (`--allow-draft`); then the Bookmark's title or description says "draft
  names". It always refuses a table that misses a Factor, has a Factor the Model does not have, an empty name or a
  rejected name: CartoScope needs one name for every Factor 0..K-1, and K comes from the Model in the Catalog.
- **Approving names is the user's word**, in the Names table (`cartoagent names approve`), never a side effect of
  the upload.
- The upload is a batch change: confirm the layers and the names file once. The save is a separate approval.

## Steps

1. **Render** the script (local files only):
   ```bash
   cartoagent cartoscope script alias-upload -d <ds> -s <sample> -m <model> \
       --aliases <runbook>/names/<alias>.<model>.tsv \
       --bookmark '<Bookmark link>' --layers <layer>,<layer> -o .playwright-mcp/<set>/alias.js
   ```
   `--layers` names the factor-set layer rows as the CartoScope layer list shows them. One names file serves every
   decode of the same Model (same Factor numbers): list each of them. `--roi-count N` refuses a restore that lost
   ROIs. It writes `alias.js`, `alias.alias.tsv` (index, alias: CartoScope's Upload Alias format) and
   `js/fiber.js`.
2. **Confirm** with the user: the Bookmark, the layers, the number of names, and whether any are draft.
3. **Run** it in steps; the Upload Alias file chooser stops each call (Playwright MCP):
   - `browser_run_code_unsafe({ filename: '.playwright-mcp/<set>/alias.js' })`: opens the Bookmark, shows and binds
     the first layer, exports its current names as a backup (when it has any), opens Upload Alias; the call returns
     with "Modal state: File chooser";
   - `browser_file_upload({ paths: ['.playwright-mcp/<set>/alias.alias.tsv'] })`;
   - run the script again: it checks that the drawer's Overview grid shows every name (K of K), hides the row
     again, and starts the next layer; repeat the two calls per layer;
   - after the last layer it returns `{ready: true, next: 'save-bookmark', results}`. A further call returns the
     same report; reload the page to start over.
   If a call throws, the message names the layer and the step; the next call retries that step.
4. **Ask, then save** one Unlisted Bookmark with `cartoscope script save-bookmark` (approved on its own; say
   "draft names" in the description when any were uploaded). Record the new URL in the note above the step it belongs to; the
   Bookmark it was made from stays as it was.
5. **Check** that the names were saved: render the script again with `--check-only --bookmark '<new link>'` and run
   it once. It opens the new Bookmark in a second page and compares every layer's names with the table (`ok`). With
   `--roi-count N` it also checks that the new Bookmark holds N ROIs (`roiOk`; `ok` needs both). It changes nothing.

Claude in Chrome cannot run the script: follow the same steps by hand (row shown, Factor drawer bound from the row's
own button, Alias > Export Alias, Alias > Upload Alias with the user picking the file), and read the Overview grid
with `_cartoFiber.gridApi('factorOverview')` to check every name.

## Facts the script relies on

- On a restored Bookmark a hidden layer row's "display this factor asset in the factor drawer" button does nothing;
  the row is shown, bound, and hidden again.
- After an upload the Factor drawer is docked: Escape does not close it; the toolbar's Factor drawer toggle does.
- A click on a layer row right after another row's Hide or Show can be lost (the list re-renders): each click is
  checked and repeated once.
- Export Alias and Clear Alias are disabled on a layer without an alias file; then there is no backup.
- Exported backups are saved beside the script as `alias_backup_<layer>_<date>.tsv`.
