# cartoagent developer targets. Everything also works without make; see docs/getting-started.md.
PY       ?= .venv/bin/python
IMAGE    ?= cartoagent:dev
PLATFORM ?= linux/$(shell uname -m | sed -e 's/x86_64/amd64/' -e 's/aarch64/arm64/')

.PHONY: setup tools pmtiles test skills lint-skills docs docs-serve docs-private docker docker-multiarch docker-test lambda-test clean-docs

setup:            ## venv, tools, go-pmtiles, skill links for every coding agent (scripts/setup.sh)
	scripts/setup.sh

tools:            ## build punkst, pmpoint, spatula from extern/
	scripts/build-tools.sh

pmtiles:          ## download go-pmtiles into extern/pmtiles/bin
	extern/pmtiles/install.sh

test:             ## unit tests
	$(PY) -m pytest -q

skills:           ## copy the skills kept in lite/ into skills/ (scripts/shared-skills.txt), then check them
	$(PY) scripts/build-skills.py
	$(PY) scripts/check-skills.py

lint-skills:      ## skills name only real commands and options, and stay generic (also run by the tests)
	$(PY) scripts/check-skills.py

docs:             ## public docs site -> site/ (strict)
	$(PY) -m mkdocs build --strict

docs-serve:       ## live docs at http://127.0.0.1:8000
	$(PY) -m mkdocs serve

docs-private:     ## docs including a Workspace's personal and group Runbooks -> WORKSPACE/site/ (never published)
	@test -n "$(WORKSPACE)" || { echo "usage: make docs-private WORKSPACE=<workspace folder>"; exit 2; }
	CARTOAGENT_DOCS_PRIVATE=1 CARTOAGENT_WORKSPACE="$(WORKSPACE)" $(PY) -m mkdocs build --strict --site-dir "$(WORKSPACE)/site"

docker:           ## build the image for this machine's architecture
	git submodule status > docker/tool-versions.txt
	docker build --platform $(PLATFORM) -t $(IMAGE) .

docker-multiarch: ## build linux/amd64 + linux/arm64 (needs docker buildx; add --push or --load as needed)
	git submodule status > docker/tool-versions.txt
	docker buildx build --platform linux/amd64,linux/arm64 -t $(IMAGE) .

docker-test: docker  ## build, then run the smoke test inside the image
	docker run --rm $(IMAGE) doctor --strict
	docker run --rm --entrypoint /opt/cartoagent/docker/smoke-test.sh $(IMAGE)

lambda-test: docker  ## invoke the Lambda handler through the runtime interface emulator
	docker/lambda-local-test.sh $(IMAGE)

clean-docs:
	rm -rf site private/site
