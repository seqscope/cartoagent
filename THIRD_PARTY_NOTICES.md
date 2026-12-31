# Third-party notices

cartoagent's own code is under the MIT licence in `LICENSE`. Some of that code was taken from other projects, and
cartoagent runs tools that are not its own. Each keeps its licence. This file gives their copyright notices and
licences.

Which file came from where is listed in `PROVENANCE.tsv`: one row per piece of code taken from another project,
with the project, the path there, the commit and what was changed. For earlier analysis code that is not
distributed, the row names only its author, not a path or a commit.

Some of cartoagent's code also comes from earlier analysis code by the same author (not distributed); it is given
here under cartoagent's own MIT licence.

## Code taken into cartoagent

| Project | Copyright | Licence | What cartoagent took from it |
|---|---|---|---|
| earlier analysis code by Changhee Lee (not distributed) | Copyright (c) 2026 Changhee Lee | MIT | CartoScope browser modules, ROI and hexagon code, tissue-domain code, test fixtures (`tests/fixtures/roi_build/`), and analysis code behind many commands (for example `cartoagent/profile_distance.py`, `cartoagent/annotate/`) |
| cartloader | Copyright (c) 2024 SeqScope | MIT | the scheme and prompt texts for naming the factors of a model (now in cartoagent-lite, `lite/cartoagent_lite/annotate_scheme.py`), the rules quoted in `skills/annotate-factors/reference/cartoagent/cartloader-rules.md`, and the test files in `tests/fixtures/annotate/goldens/` |
| cartoagent-lite | Copyright (c) 2026 Changhee Lee and Hyun Min Kang | MIT | the submodule `lite/`, which cartoagent imports, and the skills that both packages have (copied into `skills/`); its own notices are in `lite/THIRD_PARTY_NOTICES.md` |

cartloader's `LICENSE` file is the MIT licence below; its package settings (`pyproject.toml`, `setup.cfg`) name
Apache-2.0 instead.

Each of these projects gives its code under the MIT licence, with the copyright line in the table above:

```
MIT License

Copyright (c) 2026 Changhee Lee                       (earlier analysis code, not distributed)
Copyright (c) 2024 Hyun Min Kang, Weiqiu Cheng, Yichen Si, Michael Sweeney (cartloader)
Copyright (c) 2026 Changhee Lee and Hyun Min Kang     (cartoagent-lite)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Tools that cartoagent runs

These programs are not part of cartoagent's code. They are git submodules in `extern/`, or downloaded by an
install script, and they are built or downloaded on your machine (and inside the Docker image).

| Tool | Where | Licence | Licence text |
|---|---|---|---|
| punkst | `extern/punkst` (https://github.com/Yichen-Si/punkst) | Creative Commons Attribution-NonCommercial 4.0 International (CC BY-NC 4.0) | `extern/punkst/LICENSE` |
| pmpoint | `extern/pmpoint` (https://github.com/seqscope/pmpoint) | Apache License 2.0 | `extern/pmpoint/LICENSE` |
| spatula | `extern/spatula` (https://github.com/seqscope/spatula) | Apache License 2.0 | `extern/spatula/LICENSE` |
| go-pmtiles | downloaded by `extern/pmtiles/install.sh` from https://github.com/protomaps/go-pmtiles/releases | BSD 3-Clause | in the downloaded release, and at https://github.com/protomaps/go-pmtiles/blob/main/LICENSE |

**punkst is for non-commercial use only.** Its licence, CC BY-NC 4.0, does not allow commercial use. cartoagent
needs punkst for most of its commands, so using cartoagent for a commercial purpose needs the punkst authors'
permission.

The tools include libraries with licences of their own: in punkst, the folders of `extern/punkst/ext/` (for
example faiss, MIT; Eigen, MPL-2.0; Clipper2, Boost Software License 1.0; CImg, CeCILL-C; nanoflann, BSD; nlohmann
json, MIT); in pmpoint and spatula, htslib (MIT) and qgenlib (Apache-2.0) in `submodules/`. Each licence is in its
folder or at the top of its header file.

## The interactive map

`cartoagent/viewer/static/widget.js` is one file built from MapLibre GL JS, PMTiles and other JavaScript packages.
Each package, its licence and its full licence text are listed in `cartoagent/viewer/static/THIRD_PARTY_LICENSES.txt`.

## Python packages

The Python packages that cartoagent needs (named in `pyproject.toml`) are installed from PyPI under their own
licences; no copy of them is kept in this repository.

## The Docker image

The image built from `Dockerfile` holds the punkst, pmpoint, spatula and go-pmtiles programs. Their licence files
are copied into the image at `/opt/cartoagent/licenses/`, and this file at `/opt/cartoagent/THIRD_PARTY_NOTICES.md`.
Because punkst is CC BY-NC 4.0, an image that holds it may be shared only for non-commercial use.
