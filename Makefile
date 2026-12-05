IMAGE := yubi-voiceguard:1.0.0
PY    ?= python3

.PHONY: run run-local test bench audit-sample clean

## One command: build (runs the full test suite) and run the end-to-end demo in Docker
run:
	docker build -t $(IMAGE) . && mkdir -p out && docker run --rm -v "$(CURDIR)/out:/app/out" $(IMAGE)

## Same pipeline without Docker (creates .venv with hash-pinned deps)
run-local: .venv
	.venv/bin/python -m pytest -q -p no:cacheprovider
	PYTHONPATH=src .venv/bin/python -m voiceguard demo --outdir out --n 5000

.venv: requirements-dev.lock
	$(PY) -m venv .venv && .venv/bin/pip install -q --require-hashes -r requirements-dev.lock && touch .venv

test: .venv
	.venv/bin/python -m pytest -q

bench: .venv
	PYTHONPATH=src .venv/bin/python -m voiceguard bench --n 100000 --workers 1,2,4

audit-sample:
	PYTHONPATH=src $(PY) -m voiceguard audit --input src/data/sample_calls.jsonl --outdir out --tag sample

clean:
	rm -rf out .venv .pytest_cache
