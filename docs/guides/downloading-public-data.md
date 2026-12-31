# Downloading large public data

What to do when the inputs of a Catalog build are multi-GB public files (Stereo-seq GEMs and h5ad files from a
public archive, 10x Xenium or Visium bundles, GEO supplements), on a cluster or on your own machine. Every rule
here cost a real night. The end point is the raw input on local disk, ready for a Catalog build
([punkst](deploy-punkst-cartoscope.md), [cartloader](cartloader-docker.md)) that cartoagent then opens.

Placeholders: `<url>` is the file's public URL, `<file>` its local name, `<transfer-node>` the machine your site
provides for long downloads.

**Status**: measured on one cluster's transfer node against one public archive (2026-10). Throttling and range
support differ between servers and change over time: measure them yourself (§1).

## 1. Measure the throttle before you choose a tool

Some servers throttle **per connection**. On one archive a single `wget` stream held about 6 MB/min, while 8
byte-range connections to the same file reached 54 MB/min: a 4 GB file takes 11 h on one stream and about 75 min on
eight.

Before a batch, download one file for 4 minutes both ways and compare. Also check that ranges really work:

```bash
curl -sL -r 0-1023 -o /dev/null -D - <url>
```

The answer must be status `206` with a `Content-Range: bytes 0-1023/<size>` header. `Accept-Ranges` is optional, so
its absence proves nothing. If the server does not throttle per connection, a plain `wget -c <url>` is simpler and
enough.

## 2. A segmented downloader must check what the server returned

A byte-range downloader writes N parts and joins them. Two server answers silently corrupt a part when a script just
appends whatever arrives:

- **A retry that restarts the range.** `curl --retry 3 -r A-B <url> >> part` sends the range from A again on every
  retry, so the bytes already appended are written twice and the part ends up larger than its range. This is the
  most likely cause of four over-filled files in the run this guide comes from (inferred from the code and the
  symptom, not replayed).
- **A 200 instead of a 206.** A server or proxy that ignores `Range` sends the whole file with status 200; appended
  to a part, the part holds the start of the file.

The pattern that holds up:

1. Each attempt writes its own file: `curl -sL -r <a+have>-<b> -o part.cur -w '%{http_code}' <url>`. No `--retry`:
   the loop is the retry. `-L` follows redirects (CDN-backed hosts); `%{http_code}` is then the status of the final
   response, which is the one to check.
2. Append only when the status is **206**, and only up to the bytes still missing:
   `head -c <want-have> part.cur >> part`. A 206 that was cut off still keeps its prefix.
3. A part larger than its range is a **failure**, never something to truncate: an over-filled part can hold wrong
   bytes before the cut point. Move its `.parts` directory aside and start that file again.
4. Check the joined size against `Content-Length`, then the format (`gzip -t` for `.gz`; for an h5ad, size is all a
   downloader can check, so open it in the first job that reads it).
5. Write `<file>` with an atomic `mv`, and only then a `<file>.DONE` marker. Later steps start on `.DONE`, never on the
   file existing.

Even when the size matches, parts written by a downloader with the append bug are not trustworthy. Start them again
rather than reusing them.

## 3. One writer per file

Never let two downloaders (a `wget` loop and a segmented queue, or two sessions) write the same file. Take a per-file
lock (`flock`) in every downloader.

In the run behind this guide, a slow `wget` loop kept running beside the segmented queues because of an
"instruction not to kill them" that came from an agent's brief, not from the user. Check where a constraint came
from before working around it. If one tool is clearly better (§1), stop the other:

1. end its `tmux` session;
2. look for orphaned `wget` or `curl` processes, which survive their session with parent PID 1, and list only your
   own that write the stopped file: `pgrep -u "$USER" -af 'wget.*<file>'`;
3. read each command line, then `kill <pid>`.

A transfer node is shared; a bare `pgrep wget` lists other users' downloads too.

## 4. Where and how to run it

- Download on the cluster's **transfer node** (`<transfer-node>`), in a detached `tmux` session per file or per queue,
  logging to a file next to the data. Never on a login node and never inside a SLURM job.
- Keep each file's raw download in one directory with its `.DONE` marker. Raw public inputs can be downloaded again,
  so they need no backup; back up the outputs you derive.
- Scratch space is often purged by access time: a download unused for a month can be gone. Start the pipeline on each
  file as its `.DONE` appears, with a watcher, rather than in one batch at the end.

## 5. Checklist before an unattended night

- [ ] Throttle measured (§1); the tool chosen and the reason written down.
- [ ] The downloader checks for 206, caps each part and fails an over-filled one (§2).
- [ ] One writer per file; no leftover loops or orphaned processes (§3).
- [ ] A watcher or queue starts processing on `.DONE`.
- [ ] Failed files are listed in the morning with their state (`.parts` present, no `.DONE`), not left as
      "downloading".

## 6. From the download to cartoagent

Downloading is the only network step here, and it only reads. Build the Catalog locally from the files
([punkst](deploy-punkst-cartoscope.md) or [cartloader](cartloader-docker.md)), then open the result:

```bash
cartoagent info /path/to/catalog-dir
```

Uploading the inputs or the Catalog to S3 is not a step of this guide: cartoagent never writes to S3; it
reads public Catalogs anonymously and writes only local files.

This guide is about the large raw inputs of a Catalog build. Reference data for annotation (single-cell references,
gene sets) is a separate matter: local files you supply, or public downloads that need no credentials, cached
locally and named in the provenance of the outputs that use them.
