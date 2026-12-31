# Read-only access to public Catalogs; no FICTURE2 binary route

**Partly superseded** by [0010](0010-local-ficture2-route.md): its clause on the FICTURE2 (`fic`) route is
replaced, since a local Run directory's FICTURE2 output is now read directly. Anonymous reads, no AWS credentials and
no S3 writes stand.

cartoagent reads only cartloader-deployed Catalogs that are publicly readable (CartoStore or another public bucket,
anonymous requests, no AWS credentials) or given as a local directory with the same layout, and it never writes to
S3: every output is a local file. Raw FICTURE2/punkst binary outputs (the `fic` route of the earlier toolkit) are not supported:
they exist only on the machine that ran the fit, and the earlier toolkit remains the tool for them. Buckets may refuse
listing, so every file is reached through a path the Catalog references, never by listing a prefix.

## Considered Options

- Credentialed private buckets: not supported for now, so that every Runbook is reproducible by anyone. Expected
  later; that change also brings the AWS CLI (about 200–250 MB installed) into the Docker image, which stays without
  it until then.
- Uploading new or derived Catalogs to S3: not supported for now (most users cannot write to the buckets they read);
  deploy guides end with the local Catalog directory and the command a person would run. Worth revisiting later.
- Supporting the `fic` route alongside PMTiles: rejected; the earlier toolkit shows the two routes give the same per-(gene, K)
  masses, so the PMTiles route alone loses nothing for deployed data.

## Consequences

- The only writes outside the local filesystem are CartoScope browser operations (ROI upload, bookmarks), which run in
  the user's own logged-in session from a Skill and need the user's confirmation
  ([0007](0007-driving-cartoscope-in-the-browser.md): once per batch for session changes, once per Bookmark for
  saves, always Unlisted).
- The opt-in Bookmark read ([0007](0007-driving-cartoscope-in-the-browser.md)) is the one anonymous read of a source
  other than Catalogs and the CartoStore index; it is inert until the user configures it.
