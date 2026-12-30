.PHONY: all help examples lint lintmod screenshots

all:
	python3 -m tobes_ui.main /dev/ttyUSB0 -e auto -o

oo:
	python3 -m tobes_ui.main oo: -e auto -o -q

wlc:
	python3 -m tobes_ui.main -m wlc fake:examples/cali-sample.json

np:
	python3 -m tobes_ui.main fake:examples/cali-sample.json -e auto -q -m plot -l debug

help:
	@COLUMNS=94 python3 -m tobes_ui.main -h

examples:
	python3 -m tobes_ui.main -d examples/*.json

screenshots:
	xvfb-run -a -s "-screen 0 1600x1200x24 -dpi 120" python3 helpers/gen_screenshots.py $(ARGS)

lint:
	pylint *.py helpers/*.py tobes_ui/*.py tobes_ui/*/*.py

lintmod:
	@FILES=$$(git diff --name-only HEAD | grep 'py$$'); \
	if [ -n "$$FILES" ]; then \
		pylint $$FILES; \
	else \
		echo "No python files modified."; \
	fi

push:
	@if [ ! -z "$$(git status --porcelain)" ]; then \
		echo "Not clean, won't push"; \
		false; \
	fi
	rm -rf dist/ tobes_ui.egg-info/
	python -m build
	twine upload dist/*

test:
	xvfb-run -a pytest tests
