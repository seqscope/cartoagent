# Regions sent from a local annotation page

A Bookmark file is the first route for regions sent from the page: put their ROI file in a settings file and
run `cartoagent bookmark write` (skill `cartoscope-bookmark`); no browser and no account. The "signed-in tab"
steps below are the online route, for when the user asks for a link.

A local annotation page (the annotate view, served on 127.0.0.1 only) lets a person look at regions and mark some
"send to CartoScope". The page does not touch CartoScope: it only queues each marked region as a GeoJSON file
(an outline in the Catalog's µm, simplified to about one hexagon pitch) with a `queued` entry. The agent then works
through the queue in the user's browser. Nothing leaves the machine except what CartoScope does in the user's own
signed-in tab.

## Working through the queue

For the queued entries of one Dataset and Sample:

1. **Check the frame once per Dataset.** Outlines built by cartoagent from the Catalog's own hexagons or molecules
   are in the Catalog's coordinate units, which is what CartoScope stores, so no transform is needed. An outline
   from anywhere else (a page built from raw fit outputs, another tool, a different Sample) may be scaled or
   shifted. Before the first upload for a Dataset:
   - draw the outline over the factor map with `cartoagent roi show -d <ds> -s <sample> -r <outline>.geojson -o
     <out>` and look at it: it must sit on the region's factors;
   - for a page whose source is not the Catalog, compare its extent with the Sample's bounding box (`cartoagent
     info`); a factor such as 0.5 (half-µm units) or an offset shows there;
   - after the first upload, check in CartoScope that the ROI lies on the region (one screenshot), before any
     batch. Do not batch-upload a Dataset whose frame has not been checked.
2. **Size.** An entry over 400 KB does not fit one Bookmark: simplify or split it (`cartoagent roi pack`) first.
3. **Stage** the queued files together, with a short group token if the user wants one:
   `cartoagent cartoscope stage -d <ds> -s <sample> -r <queued>.geojson [-r ...] --playwright <set>`.
4. **Confirm the batch** (host, Dataset, count, titles), then upload into a clean session (the launch URL)
   with `cartoscope script review-session`, or into the user's open session after checking
   `_cartoRoiIo.duplicateTitles()` is `{}` (`skills/cartoscope-browser/reference/upload.md`).
5. **Ask, then save** one Unlisted Bookmark (`cartoscope script save-bookmark`), approved on its own. One Bookmark
   may hold several queued regions; say which in its description.
6. **Record** the Bookmark URL: in the note above the step that made the regions, and in the page's queue entry when the
   page records Bookmarks (the entry then shows a Bookmark link instead of the button). Re-sending a region
   rewrites its outline and keeps a Bookmark already recorded; mark that Bookmark superseded when a new one
   replaces it.

## Limits

- Regions whose frame cannot be matched to a Catalog (no matching Dataset in CartoStore, or extents that do not
  agree) are not uploaded: tell the user.
- The page and the queue are local files; the Bookmark is the only thing written online, and only with approval.
