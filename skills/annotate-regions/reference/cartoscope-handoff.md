# Regions sent from the local annotation page to CartoScope

The local annotation page (the annotate view, served on 127.0.0.1 only) lets a person look at regions and mark some
"send to CartoScope". The page does not touch CartoScope: it only queues each marked region as a GeoJSON file (an
outline in the Catalog's µm, simplified to about one hexagon pitch) with a `queued` entry. The agent then works
through the queue.

## First: a Bookmark file (no browser, no account)

For the queued entries of one Dataset and Sample:

1. **Check the frame once per Dataset.** Outlines built by cartoagent from the Catalog's own hexagons or molecules
   are in the Catalog's coordinate units, which is what CartoScope stores, so no transform is needed. An outline
   from anywhere else (a page built from raw fit outputs, another tool, another Sample) may be scaled or shifted:
   - draw the outline over the factor map with `cartoagent roi show -d <ds> -s <sample> -r <outline>.geojson -o
     <out>` and look at it: it must sit on the region's factors;
   - for a page whose source is not the Catalog, compare its extent with the Sample's bounding box (`cartoagent
     info`); a factor such as 0.5 (half-µm units) or an offset shows there.
   Regions whose frame cannot be matched to a Catalog (no matching Dataset, or extents that do not agree) are not
   sent: tell the user.
2. **Write the settings file** in the unit that made the regions: the Dataset, the Catalog's background, the
   model's factor layer, the queued ROI files, and the view (`fit: rois`). Then:

   ```bash
   cartoagent bookmark write <settings>.yaml
   cartoagent bookmark check <settings>.bookmark.json --settings <settings>.yaml
   ```

   `check` must end with "The Bookmark matches the analysis." (skill `cartoscope-bookmark`).
3. **Hand over** the file and the steps to open it (the catalog page's **Bookmark**, **Preview**, **Open
   bookmark**), or open it yourself with `cartoagent bookmark script upload <file>` (no sign-in).
4. **Record** the Bookmark file in the note above the step that made the regions, and in the page's queue entry
   when the page records Bookmarks. Re-sending a region rewrites its outline; mark an older Bookmark of it
   superseded, never delete it.

## Only when the user asks: a live session or a link

- **Upload into a live session** (a batch: confirm the site, Dataset, count and titles once). Stage the queued
  files: `cartoagent cartoscope stage -d <ds> -s <sample> -r <queued>.geojson [-r ...] --playwright <set>`; an entry
  over 400 KB is simplified or split first (`cartoagent roi pack`). Upload into a clean session (the launch link)
  with `cartoagent cartoscope script review-session`, or into the user's open session after checking that
  `_cartoRoiIo.duplicateTitles()` is `{}` (skill `cartoscope-roi-geojson`). After the first upload of a Dataset,
  check in CartoScope that the ROI lies on the region (one screenshot) before any further batch.
- **An online Bookmark** (a link) only when the user asks for one, approved on its own, always Unlisted, one
  save per approval (skill `cartoscope-bookmark`, `reference/cartoagent.md`). One Bookmark may hold several queued
  regions; say which in its description. Record its full URL as above.

The page and the queue are local files; an online Bookmark is the only thing written online, and only with
approval.
