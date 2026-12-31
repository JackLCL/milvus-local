SHELL := /bin/bash
.PHONY: build engine package release test setup accept full benchmark

build: release

# Lifecycle shortcuts work even when ~/.local/bin is not on the caller's PATH.
.PHONY: install start status stop
install:
	@$(MAKE) --no-print-directory build >&2
	@cd out && sha256sum -c SHA256SUMS >&2
	@bash out/install.sh --json

start:
	@"$${HOME:?}/.local/bin/milvus" --json

status stop:
	@"$${HOME:?}/.local/bin/milvus" $@ --json

engine:
	bash engine/build.sh

package:
	uv venv --allow-existing --python 3.11 .cache/testsdk/venv
	uv pip install --python .cache/testsdk/venv/bin/python numpy==2.4.6
	bash packaging/build.sh
	python3 -B installer/generate.py

release: engine
	$(MAKE) package

test:
	GOWORK=off go test ./cmd/milvus
	GOWORK=off go test -tags localbundle,portable ./cmd/milvus
	python3 -BS experiments/c2_acceptance/test_external.py
	python3 -IBS installer/test_source.py

setup:
	bash tests/setup.sh

accept:
	bash experiments/c2_acceptance/run.sh --core

full:
	bash experiments/c2_acceptance/run.sh --full

benchmark:
	bash tests/performance/run.sh --samples
