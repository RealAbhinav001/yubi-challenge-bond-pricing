IMAGE ?= meridian:1.0.0
PY    ?= python

.PHONY: run test docker-test demo bench serve install clean

## One command: build the container, price the sample book, serve the dashboard on :8000
run:
	docker build --target runtime -t $(IMAGE) .
	docker run --rm -p 8000:8000 $(IMAGE)

## Run the whole test suite inside the container build (fails the build on any broken invariant)
docker-test:
	docker build --target test -t $(IMAGE)-test .

## Local (no Docker) workflow
install:
	$(PY) -m venv .venv
	.venv/bin/pip install --no-deps -r requirements.lock

test:
	PYTHONPATH=src $(PY) -m pytest

demo:
	PYTHONPATH=src $(PY) -m bondengine demo

bench:
	PYTHONPATH=src $(PY) -m bondengine bench --bonds 100000

serve:
	PYTHONPATH=src $(PY) -m bondengine serve

clean:
	rm -rf out .pytest_cache .hypothesis
