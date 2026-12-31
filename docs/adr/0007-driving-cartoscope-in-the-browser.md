# Driving CartoScope in the user's browser; an opt-in headless Bookmark read

Some work needs CartoScope itself: uploading ROIs into a CartoScope session, renaming or deleting them, drawing
many ROIs at once (burst draw), uploading label aliases, and saving the session as a Bookmark. cartoagent does this
only in the user's own browser, in a profile the user signed into (Playwright MCP or Claude in Chrome). It never
signs in for the user and never handles the user's CartoScope login.

What each kind of browser action needs from the user:

- **Reads** (what the page shows, its ROIs, a download of its ROIs as GeoJSON) need no confirmation.
- **Changes to the CartoScope session** (ROI upload, rename or delete, burst draw, alias upload) are confirmed once
  per batch: the user approves the list of ROIs or labels, then the batch runs.
- **Saving a Bookmark** is an online write. Each Bookmark is approved on its own (title and description shown
  first), is always saved Unlisted, and is refused in a guest session. A Public Bookmark is a choice the user makes
  in CartoScope by hand.
- The default host is `main.cartoscope.app`; `--host test.cartoscope.app` selects the test deployment.

The browser code is fixed package code. The modules loaded into a CartoScope page live in `cartoagent/js/cartoscope/`;
the Playwright scripts are rendered by `cartoagent cartoscope script` from templates whose only variables are the
config object and, for the alias upload, the names map (rendered from a Names table and checked against the
Model's K), so no Dataset, path or Factor literal lives in the package. `script review-session` builds a session
(layers, ROI upload, framing) and stops without saving; `script save-bookmark` is a separate script, run once per
Bookmark the user approved.

Burst draw places ROIs with the exact Web-Mercator transform between CartoScope's map coordinates and the Catalog's
µm. It replaces the per-session calibration of the earlier analysis code: drawing a few reference ROIs and fitting
the drift is kept as a check that should give coefficients near zero, not as a step that sets the transform.

**Headless Bookmark read (opt-in).** `cartoagent roi from-bookmark BOOKMARK_ID|URL` reads a saved Bookmark (its
Dataset, view, layer colours and ROIs) without a browser. CartoScope keeps Bookmarks in its AppSync GraphQL API; one
query returns the whole record. The read authenticates as the Cognito identity pool's guest role, the same
anonymous role every CartoScope visitor gets: two unsigned calls give short-lived credentials, and the query is
signed with them (AWS Signature Version 4, Python standard library only). No login and no user AWS credentials are
involved.

The read is inert until the user sets it up. It needs the AppSync endpoint and the identity pool id, set as
`CARTOAGENT_APPSYNC_ENDPOINT` and `CARTOAGENT_COGNITO_IDENTITY_POOL` or in `~/.config/cartoagent/cartoscope.json`.
Any CartoScope visitor can see both values, but they identify CartoScope's own cloud deployment, so they never appear
in this repository, in provenance files or in Runbooks; a test scans the repository for them. Without them the
command exits 4 and names the browser route. `cartoagent doctor` says whether the read is configured, without a
network call. Every output stays local, the read asks for no owner or author details, and a
Bookmark with any ROI stored without geometry exits 5 with nothing written.

This amends [0001](0001-public-catalogs-only.md): besides public Catalogs and the CartoStore index, cartoagent may
read one more remote source, CartoScope's Bookmark API, anonymously and only when the user configured it.

## Considered Options

- Browser only for reading Bookmarks: kept as the fallback; slower, and it needs a browser session for a read that
  needs no login.
- Shipping the endpoint and pool id as defaults: rejected; they belong to CartoScope's operators and can change
  without notice.
- Bookmark writes over the API: not implemented; they need the user's personal CartoScope login token. Saves stay in
  the browser.
- boto3 or the AWS CLI for signing: rejected; a few dozen lines of standard-library HMAC do it with no new
  dependency.
- Calibrating burst draw per session, as the earlier analysis code did: replaced by the exact transform, which needs
  no reference ROIs.
- Public Bookmarks on request from the agent: rejected; the user makes a Bookmark public in CartoScope by hand.

## Consequences

- A local Dataset (a Run directory or a local Catalog) has no Launch URL of its own: the browser opens its verified
  public copy, or is not available ([0010](0010-local-ficture2-route.md)).
- Browser routes need a person at a browser: they are not available in Docker or AWS Lambda, and the Bookmark read
  is CLI only in practice, since Lambda never has its configuration.
- An Unlisted Bookmark is readable by anyone who has its id: Unlisted means not listed, not private.
- CartoScope's page internals and its Bookmark schema are undocumented. A change shows as a browser module error
  (each names the compatibility notes of the browser skill) or as lost ROI geometry (exit 5); the browser route still
  reads Bookmarks when the API changes.
- One configured endpoint serves the Bookmarks of one CartoScope deployment; a Bookmark of another deployment (test
  vs main) reads as "no Bookmark" (exit 4) unless the user points the configuration there.
- Browser behaviour that has only been tested against fakes (fetching an upload set from the loopback server,
  saving downloads, the exact transform) is marked as not yet checked live until its first live use.
