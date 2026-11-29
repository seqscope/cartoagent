# punkst: retry a failed PMTiles tile read from S3

A note to forward to the punkst developers. Nothing under `extern/punkst` was changed in this repository.

## What happened

`punkst export-pmtiles --in s3://<bucket>/<...>/genes_all.pmtiles ...`, as cartoagent runs it to extract the
molecules of a region from a public Catalog, stopped on a single tile:

```text
read_pmtiles_tile_payload: failed to read PMTiles tile z=18 x=... y=...
```

The machine reached S3 through a filtering proxy. The same extraction failed with cartoagent set to 8 threads
(`CARTOAGENT_THREADS=8`) and went through with 2 threads. The error stops the whole export: every other tile had
been read, and one failed range request lost the region.

## Where it fails (punkst 0294f8d)

- `pm_core::read_pmtiles_tile_payload` (`src/pmtiles_utils.cpp`) calls `reader.read_at(offset, length, ...)` once
  and calls `error(...)` (which ends the program) when that returns false.
- `flexio::FlexHttpReader::read_at` (`src/flex_io.cpp`) already tries up to 4 times with a growing pause
  (150, 300, 600 ms), but only when the server answered with HTTP 429, 500, 502, 503 or 504. It does not try again
  when:
  - curl itself failed (`rc != CURLE_OK`: connection reset, timeout, empty reply, a proxy that dropped the
    connection; the HTTP code is then 0);
  - the answer was shorter than asked for (`206` with fewer bytes than `length`), which a proxy can do under load;
  - the proxy answered with another code for a moment (for example 403 or 408 while it was busy).
- `export-pmtiles` has no `--threads` option. The thread count of the failing run therefore did not reach it
  directly; it set how much else ran at the same time, so the most likely cause is the number of concurrent
  range requests going through the proxy.

## What would make it robust

1. In `FlexHttpReader::read_at`, also try again after a transport error (`rc` other than `CURLE_OK`, for example
   `CURLE_COULDNT_CONNECT`, `CURLE_OPERATION_TIMEDOUT`, `CURLE_RECV_ERROR`, `CURLE_SEND_ERROR`,
   `CURLE_GOT_NOTHING`, `CURLE_PARTIAL_FILE`) and after a short body, with the same growing pause and a small
   random jitter, so that parallel readers do not retry in step. 5 or 6 attempts (about 5 s in all) would cover a
   busy proxy.
2. Optionally, in `read_pmtiles_tile_payload`, one more attempt on a fresh connection (a new reader or a reset
   curl handle) before giving up, since a proxy may keep a broken connection alive.
3. Put the curl code, the HTTP code and the number of bytes received in the error message
   (`failed to read PMTiles tile z=18 x=... y=... (curl 56, HTTP 0, 0 of 51234 bytes)`), so a user can tell a
   network failure from a damaged archive.

## What cartoagent does meanwhile

Nothing automatic: cartoagent passes no thread count to `export-pmtiles`, so it cannot retry that call with fewer
threads. When this error appears, run the same command again (exit code 5 means "run it once more"); behind a
proxy, lower the thread count for the whole run (`cartoagent -t 2 ...`, or `cartoagent notebook run --threads 2
...` for the steps of a notebook).
