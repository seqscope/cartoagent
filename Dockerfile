# cartoagent image: the CLI, the C++ tools (punkst, pmpoint, spatula) and go-pmtiles, usable two ways:
#   docker run --rm cartoagent:dev doctor                     # any `cartoagent` command
#   as an AWS Lambda container image                           # entrypoint switches on AWS_LAMBDA_RUNTIME_API
# Build for this machine:   make docker          (or: docker build -t cartoagent:dev .)
# Both architectures:       make docker-multiarch (docker buildx, linux/amd64 + linux/arm64)
# The tools are built from the pinned extern/ submodules, so the image matches the checkout.
# Licences: punkst is CC BY-NC 4.0 (non-commercial use only); the image keeps every tool's licence in
# /opt/cartoagent/licenses/ and THIRD_PARTY_NOTICES.md beside the code. Share an image only on those terms.
# Not in the image: private/, cache/, runbook results/ (.dockerignore), and no AWS CLI (docs/adr/0001).
# No R either (docs/adr/0008): `de cells` runs only `--methods wilcox` here. Outside the image, the R methods use the
# Rscript in CARTOAGENT_RSCRIPT (edgeR, limma) and CARTOAGENT_SEURAT_RSCRIPT (Seurat), else Rscript on PATH.
# The Anthropic SDK (extra llm) is installed for API-mode annotation only (docs/adr/0004); it needs ANTHROPIC_API_KEY
# in the environment at run time, and no key is ever built into the image.

ARG UBUNTU=ubuntu:24.04

# ---------------------------------------------------------------- 1. build the C++ tools
FROM ${UBUNTU} AS tools
ARG TARGETARCH
ARG JOBS=4
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential cmake git autoconf automake libtool pkg-config ca-certificates curl unzip \
        libtbb-dev libpng-dev zlib1g-dev libbz2-dev liblzma-dev libcurl4-openssl-dev libssl-dev libdeflate-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY extern/ extern/
COPY scripts/build-tools.sh scripts/build-tools.sh
# Portable builds: x86-64-v3 on amd64 (punkst's own default; avoids SIGILL on older nodes), generic on arm64.
RUN set -eux; \
    if [ "$TARGETARCH" = "amd64" ]; then \
      export PUNKST_CMAKE_FLAGS="-DENABLE_NATIVE_ARCH=OFF -DENABLE_X86_64_V3=ON -DENABLE_LTO=OFF"; \
    else \
      export PUNKST_CMAKE_FLAGS="-DENABLE_NATIVE_ARCH=OFF -DENABLE_PORTABLE_BUILD=ON -DENABLE_LTO=OFF"; \
    fi; \
    JOBS=${JOBS} scripts/build-tools.sh punkst pmpoint spatula; \
    extern/pmtiles/install.sh; \
    mkdir -p /out/bin; \
    cp extern/punkst/bin/punkst extern/pmpoint/bin/pmpoint extern/spatula/bin/spatula extern/pmtiles/bin/pmtiles /out/bin/; \
    strip /out/bin/punkst /out/bin/pmpoint /out/bin/spatula || true
# The licences of the tools and of the libraries built into them (THIRD_PARTY_NOTICES.md): every LICENSE, LICENCE,
# COPYING and notice file of the submodules, kept at its path, and go-pmtiles' LICENSE for the version installed.
RUN set -eux; \
    mkdir -p /out/licenses/go-pmtiles; \
    cd extern; \
    find punkst pmpoint spatula -maxdepth 4 -type f -not -path '*/build/*' \
        \( -iname 'LICENSE*' -o -iname 'LICENCE*' -o -iname 'COPYING*' -o -iname 'THIRD_PARTY_NOTICES*' \) \
        -exec cp --parents {} /out/licenses/ \; ; \
    test -f /out/licenses/punkst/LICENSE && test -f /out/licenses/pmpoint/LICENSE && test -f /out/licenses/spatula/LICENSE; \
    PMTILES_VER="$(pmtiles/bin/pmtiles version | sed -n 's/^pmtiles \([0-9][0-9.]*\),.*/\1/p' | head -1)"; \
    test -n "$PMTILES_VER"; \
    curl -fsSL --retry 3 -o /out/licenses/go-pmtiles/LICENSE \
        "https://raw.githubusercontent.com/protomaps/go-pmtiles/v${PMTILES_VER}/LICENSE"

# ---------------------------------------------------------------- 2. runtime
FROM ${UBUNTU} AS runtime
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-venv ca-certificates git \
        libtbb12 libpng16-16t64 zlib1g libbz2-1.0 liblzma5 libcurl4t64 libssl3t64 libdeflate0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.12.10 /uv /usr/local/bin/uv
COPY --from=tools /out/bin/ /usr/local/bin/
COPY --from=tools /out/licenses/ /opt/cartoagent/licenses/

WORKDIR /opt/cartoagent
COPY pyproject.toml README.md LICENSE THIRD_PARTY_NOTICES.md PROVENANCE.tsv CONTEXT.md ./
COPY cartoagent/ cartoagent/
RUN uv venv --python /usr/bin/python3 /opt/venv \
    && uv pip install --python /opt/venv/bin/python --no-cache -e '.[lambda,llm]'
COPY lite/ lite/
COPY skills/ skills/
COPY runbooks/ runbooks/
COPY docs/ docs/
COPY docker/ docker/
RUN chmod +x docker/*.sh

# Lambda: read-only filesystem except /tmp, non-root user.
ENV PATH=/opt/venv/bin:$PATH \
    CARTOAGENT_HOME=/opt/cartoagent \
    CARTOAGENT_PRIVATE=/tmp/cartoagent-private \
    CARTOAGENT_CACHE=/tmp/cartoagent-cache \
    MPLCONFIGDIR=/tmp/matplotlib \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /tmp
ENTRYPOINT ["/opt/cartoagent/docker/entrypoint.sh"]
CMD ["--help"]
