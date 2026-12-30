---
name: tobes-ui-dev
description: >-
  Development, verification, and extension runbooks for the tobes-ui
  spectrometer application. Use when running headless Tk/TorchBearer tests,
  adding a new graph type, loader, or AppSettings option, regenerating UI
  icons, or verifying packaging in a clean virtualenv.
---

# tobes-ui Development Runbooks

## 1. Verification & Test Suite
1. Run headlessly via `xvfb-run -a pytest -W error tests`, or start a reusable virtual X display for live-Tk tests:
   ```bash
   if ! DISPLAY=:99 python3 -c "import tkinter as tk; r = tk.Tk(); r.destroy()" 2>/dev/null; then
     Xvfb :99 -screen 0 1280x1024x24 >/dev/null 2>&1 &
     sleep 1
   fi
   ```
2. Run the full suite with warnings treated as errors:
   ```bash
   DISPLAY=:99 pytest -W error tests
   ```
3. Run TorchBearer tests when touching `tobes_ui/spectrometers/torchbearer.py`,
   `tobes_ui/spectrometer.py`, or `tobes_ui/acquisition_runner.py`:
   ```bash
   pytest -W error tests/test_torchbearer.py --torchbearer
   ```
4. Lint all modified/created files together (must score `10.00/10` with no `R0801`):
   ```bash
   pylint <modified_and_new_py_files>
   ```
5. When changing `pyproject.toml`, icons, or entrypoints, verify packaging in a
   fresh venv (`pip install .`, verify `importlib.resources` icon loads and
   `tests` is not installed as a top-level package).

## 2. Adding a New Graph Type
1. Implement colorimetry helpers (using `safe_colour_eval` and
   `spectrum_to_sd_and_xyz` from `tobes_ui/common.py` if calling `colour`)
   and a `Graph` subclass with reusable Matplotlib artists and
   `GraphCursor(self._axis, canvas)` (note `(axis, canvas)` argument order).
2. Add the enum member to `GraphType` in `tobes_ui/types.py`, keeping
   `GraphType.OVERLAY` last.
3. Export the class in `tobes_ui/graphs.py` (`__all__`) and add its `case` to
   `graph_class_for_type`.
4. Add a 24×24 RGBA icon generator to `helpers/create_icons.py`, run it to
   produce `tobes_ui/icons/<name>.png`, and visually inspect the PNG (check
   that strokes are not clipped at the 24×24 border).
5. Register the graph in `GraphTypeDropdown._GRAPH_DEFS` in
   `tobes_ui/ui_elements.py` with a non-conflicting shortcut.
6. Update `tests/test_actions.py` (shortcut list + icon loading) and
   `tests/test_graphs.py`, plus add dedicated unit tests covering rendering,
   artist reuse, hover cursor, and adversarial inputs under `-W error`.

## 3. Adding a New File Loader
1. Create `tobes_ui/loaders/<name>.py` without shadowing stdlib modules
   (e.g., `plain_csv.py`, not `csv.py`).
2. Subclass `Loader` with `registered_types=[...]` (default `priority=0` for
   specialized device formats; higher values such as `priority=100` for
   generic fallbacks so specialized loaders always win auto-detection) and
   implement `@classmethod def from_file(cls, file: str) -> Spectrum`.
3. Decode text formats strictly as `utf-8-sig` (reject NUL bytes / non-UTF-8
   rather than falling back to Latin-1/cp1252) and reject malformed inputs so
   auto-detection falls through cleanly.
4. If adding new file extensions, keep `OPEN_FILETYPE_MAP` /
   `_OPEN_EXT_TO_KEY` in `tobes_ui/spectrum_io.py` and `OPEN_FILE_TYPE_MODES`
   in `tobes_ui/app_settings.py` in sync.
5. Add loader unit tests in `tests/test_loaders.py` (explicit `type:` /
   `type=` prefixes, auto-detection, priority ordering, Liskov contract,
   `examples/` interactions) **and** end-to-end live-Tk coverage in
   `tests/test_e2e_file_loading.py` loading real files through `Loader.load`
   → `SpectrumIO` → `PlotGUI` across all `GraphType`s under `pytest -W error`
   (including UV-only, negative, and sparse-grid edge cases the format can
   produce).

## 4. Adding an `AppSettings` Option
1. Add default constant, validator, field, `to_dict`/`from_dict` handling
   (via `_coerce_field`) in `tobes_ui/app_settings.py`.
2. Add the UI control in `tobes_ui/app_options_dialog.py`, wiring
   `build_settings()` and `_on_reset_defaults()`.
3. Apply the setting in `PlotGUI.__init__` and `PlotGUI.apply_app_settings`
   (and respect CLI override precedence in `tobes_ui/main.py` if applicable).
4. Add tests in `tests/test_app_settings.py`, `tests/test_app_options_dialog.py`,
   and `tests/test_main.py` (if CLI-overridable).

## 5. Verifying Overlay Transforms & Dark Subtraction
1. Run and extend the synthetic matrix suite under `-W error`:
   ```bash
   xvfb-run -a pytest -W error tests/test_reference_scaling.py tests/test_overlay_transforms.py
   ```
2. Cover all 7 modes (`none`, `ratio`, `absorbance`, `difference`, `match` with
   `Δλ = 0` and `Δλ > 0`, `peak`, `area`) across dark states (none, hidden+SD,
   hidden+no-SD, visible+SD where non-current Dark is omitted from Overlay,
   visible+no-SD where Dark is tagged `[dark]`, and `current == dark` where
   transforms are suspended), ref states (unset, visible, hidden,
   `current == ref`), `raw_data`, and `y_axis.scale` (`linear`/`log` →
   `symlog`), and `Blackbody` overlay gating (`BLACKBODY_MODES` active with
   `blackbody_area_scale()` in `area` mode; disabled/hidden in `ratio`,
   `absorbance`, `difference`) with real `FigureCanvasAgg.draw()` calls.
3. Include adversarial variants: `ref_equals_dark` (`R - D == 0` — must use a
   **separate `Spectrum` object** with identical values, since `reference=dark`
   skips dark subtraction via identity check), `ref_zero_trough`,
   `sample_all_neg`, `dark_spd_only` (1 nm-only dark in raw mode),
   `dark_partial` (partial wavelength overlap), offset non-uniform raw grids
   (allow ~`5e-3` tolerance for linear interpolation across narrow features),
   and a single-point spike to verify `Match @ λ±Δλ` suppression. Note that
   `CapturedSpectrum.visible` defaults to `False`, so overlay/legend tests
   constructing `CapturedSpectrum(...)` directly must pass `visible=True`.
4. When asserting cursor readouts:
   - Check `graph._cursor.visible` before reading `_annot.get_text()` (hiding
     the cursor over a single-curve `NaN` gap preserves stale text on the
     hidden artist).
   - Verify inactive/fallback transforms (`_scaling_active is False`, e.g.,
     `absorbance` with `ref_equals_dark`) omit transformed-unit suffixes like
     `%T`.
5. In `GraphOptionsStore` persistence round-trip tests, instantiate the
   reloaded store, call `reloaded.load()` explicitly (the constructor does not
   auto-load), and pass the `OptionSpec` instance (not its string key) to
   `reloaded.get(graph_type, spec)`; verify `GraphOverlay` `y_axis` persists
   under `per_graph['OVERLAY']['y_axis']` without affecting shared `y_axis`.
