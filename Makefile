.PHONY: all help examples lint lintmod screenshots dpi-check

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
	xvfb-run -a -s "-screen 0 1600x1200x24 -dpi 120 -noreset" python3 helpers/gen_screenshots.py $(ARGS)

DPI_CHECK_DIR ?= /tmp/tobes-dpi-check
dpi-check:
	@mkdir -p $(DPI_CHECK_DIR)
	@for spec in 96:1280:960 120:1280:960 144:1536:1152 192:2048:1536; do \
		dpi=$${spec%%:*}; rest=$${spec#*:}; w=$${rest%%:*}; h=$${rest#*:}; \
		echo "=== DPI $$dpi ($${w}x$${h}) ==="; \
		xvfb-run -a -s "-screen 0 2560x1600x24 -dpi $$dpi -noreset" \
			python3 helpers/gen_screenshots.py \
			--output-dir $(DPI_CHECK_DIR) \
			--only overlay capture-tools ces-swatch wlc-bigger \
			--width $$w --height $$h --dpi $$dpi \
			--static-only --suffix _dpi$$dpi; \
	done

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
