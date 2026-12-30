# Repository Guidelines (`tobes-ui`)

## Git & Commits
- Author commits as `Michal Jirků <box@wejn.org>` (set repo-local `git config user.name` / `user.email` if the environment defaults to something else).
- Keep commits small, focused, and independently green (each commit passes `pylint` at `10.00/10` and `pytest -W error`).
- Push to remote at the end of assigned task.
- Do not modify `pyproject.toml` (such as `requires-python` or version bumps) unless explicitly requested.

## Testing & Linting
- Run the full test suite headlessly with `xvfb-run -a pytest -W error tests` (Tk/GUI tests require an X display; `tests/test_torchbearer.py` skips ~65 tests unless `--torchbearer` flag is added).
- `tests/test_torchbearer.py` is skipped by default; run `pytest -W error tests/test_torchbearer.py --torchbearer` whenever touching TorchBearer, `Spectrometer`, or acquisition/pipeline code.
- If dependencies need manual installation on Python < 3.13 (e.g. cloud VMs running 3.12), use `python3 -m pip install --no-input --ignore-requires-python -e . pytest pylint` rather than changing `pyproject.toml`.
- Run `pylint` on all modified Python files and aim for `10.00/10` before committing (note: full-repo `make lint` has a few pre-existing unrelated issues in legacy files).
- Do not ignore `RuntimeWarning` from `colour`/`numpy` or Matplotlib `UserWarning` (`constrained_layout` collapse) — fix the underlying validation or layout bug.
- Run `pylint` across all modified/new modules *together* (not only one file at a time) so cross-file duplicate-code (`R0801`) is caught and the combined run scores `10.00/10`.
- **Config & global-state isolation:** Tests must never read or write the user's real `~/.config/tobes-ui` (or `%APPDATA%`) or leak global state (`icon_size`, `LOGGER.level`). Preserve and extend the autouse isolation fixture in `tests/conftest.py`.
- **End-to-end file-format verification:** When adding or changing a file loader or supported format, do not stop at loader-only unit tests or GUI tests that mock `Loader.load`. Exercise real sample files on disk through `Loader.load` → `SpectrumIO` → live `PlotGUI` across **all `GraphType`s** (plus log/linear Y and `raw_data` toggles) under `-W error` so downstream colorimetry/rendering bugs on UV-only, negative, or sparse-grid spectra are caught.

## Live-Tk Tests (Tiling WMs & HiDPI)
- Never rely on default window placement or stacking-WM sizing — the maintainer uses a tiling WM (`xmonad`) and HiDPI / scaled fonts.
- In live-Tk layout/sash tests, isolate top-level geometry with `root.overrideredirect(True)` and scale explicit pixel dimensions using DPI and font-metrics helpers (e.g., `_ui_scale` / `_scaled_geometry` in `tests/test_wrap_frame.py`).
- In headless Linux environments, run live-Tk tests against a virtual display (via `Xvfb`).
- **DPI-independent GUI tests:** Developers run on ~138 DPI Linux Xft displays (where fonts may use fixed pixel sizes) and up to 200% Windows HiDPI scaling. Never hardcode 96-DPI pixel sizes or assume `tkfont` metrics scale linearly with `tk scaling`; assert relative bounds or scaling formulas instead.
- **Empty-state check:** When changing panel, sash, or startup layout code, verify behavior with no spectrometer and empty history (`python3 -m tobes_ui.main`).

## Generated Assets
- **Never hand-edit generated files** (`tobes_ui/rainbow.py` from `helpers/rainbow_gen.py`, `tobes_ui/icons/*.png` from `helpers/create_icons.py`).
- Always edit the generator script in `helpers/`, run it to regenerate the target file(s), and commit the result.

## Colorimetry (`colour-science`) & Adversarial Inputs
- Always pre-validate spectrum series (at least 2 finite samples, positive peak, visible-range overlap) before calling `colour-science` metrics (TM-30, CRI, chromaticity locus).
- Route `colour-science` evaluations through `safe_colour_eval` and `spectrum_to_sd_and_xyz` in `tobes_ui/common.py` (which wrap `ColourBug1426Workaround()`, warning filters, and numeric exception handling).
- Cover adversarial inputs (empty, single-point, all-zero, negative, `NaN`/`Inf`, UV-only, monochromatic spike) under `warnings.simplefilter('error')`.

## UI, Matplotlib & Architecture Invariants
- **Artist reuse:** Graphs must reuse Matplotlib artists across updates (`ArtistPool` or cached handles) rather than calling `axis.clear()` per frame. Hide/invalidate `GraphCursor` on data updates and clamp cursor annotations inside axes bounds so narrow windows never clip readouts.
- **Symmetric log Y scale:** Keep the persisted option value `'scale': 'log'`, but render logarithmic Y axes with Matplotlib `'symlog'` (deriving adaptive `linthresh` from `max(|y|)` when crossing zero rather than `y_min_pos`, so interpolated zero-crossings do not blow up the scale). Keep cursor dots visible for `y <= 0`, and preserve/step across negative and zero fixed bounds in `AxisControl`/`ClampedSpinbox` (`allow_nonpositive=True`, `step_symlog`) instead of clamping positive.
- **Dark (`D`) role & Overlay Transforms:**
  - `D` and `R` roles are mutually exclusive in `PlotState` and clear on delete/eviction/resize/unlock/live-clear.
  - Global dark subtraction runs in `Graph._refresh_effective_data()` (`_EffectiveItem` + unclipped `subtract_dark_spectrum`) and never subtracts `D` from itself (`spec is dark_spec` or `key == dark_key`).
  - In `GraphOverlay` with `subtract_dark=True`, non-current `Dark` is omitted from plotted curves (reappearing tagged `[dark]` when `subtract_dark=False`), and selecting `Dark` as current suspends Overlay transforms (labeled `(inspecting dark)` when a transform is selected) so raw `Dark` is never transformed or used as a fallback reference.
  - Keep `peak` and `area` reference-free (`REFERENCE_FREE_MODES`). Always gate transformed-unit cursor readouts and guides (e.g., `%T` in `absorbance`, pre-transformed `% diff` in `difference`, reference guides) on `self._scaling_active` rather than `self._ref_mode` alone, so inactive/fallback states (such as `R - D == 0`) never format raw counts as transformed units.
  - Gate the `Blackbody` overlay in `GraphOverlay` to intensity-like modes (`BLACKBODY_MODES = {'none', 'peak', 'area', 'match'}` via `_effective_ref_mode`, unit-area scaled via `blackbody_area_scale()` in `area` mode), plumbing `blackbody_available` symmetrically with `dark_available` through `GraphOptionsPanel`, `PlotView`, `PlotGUI`, and `tests/gui_helpers.py` (`FakePlotView`).
- **Compact option panels & persisted keys:**
  - Keep `DisplayControl` at `<= 4` rows (`MAX_ROWS = 4`, switching to a 2-column grid when `> 4` toggles), keep the Overlay `'Transform'` panel's `OptionSpec.key = 'reference_scale'` for `graph_options.json` backwards compatibility, and keep `GraphOverlay` Y-Axis per-graph (`share_y_axis=False`, persisted under `per_graph['OVERLAY']['y_axis']`) so transformed Y units do not bleed into intensity graphs.
  - Keep `ClampedSpinbox` widths static (e.g., `spinbox_width=8` for Y-Axis): dynamic resizing either clips inside `WrapFrame` or causes row-wrap flicker and arrow-cursor drift. Round auto-fetched limits outward (`round_bound_outward` / `floor`+`ceil`) only in `AxisControl._on_to_fixed_click`, never in `_set_fixed_bounds`, so programmatic/persisted bounds remain exact.
- **Composition & separation:** Keep `PlotView` (typed Tk widgets, no `AttrDict`), `PlotState`, `AcquisitionRunner` / `SpectrumPipeline`, and `PlotGUI` cleanly decoupled; inject explicit callbacks instead of passing `plot_window=self`.
- **Reentrant Tk guards:** Guard programmatic widget updates (e.g., `Scrollbar.set`, control refreshes) against reentrant callback loops that trigger duplicate redraws.
- **Single sources of truth:**
  - `AppSettings` for persisted preferences; `GraphOptionsStore` for per-graph/shared graph options (keyed by `GraphType.name`).
  - `ShortcutRegistry` + `ActionSpec` + `format_shortcut_tooltip` for all keyboard shortcuts; never add text-input-conflicting bindings (`Ctrl+C`, `Ctrl+X`, `Ctrl+Left`, etc.).
  - Preserve `PlotGUI.GRAPH_TYPE_ORDER == tuple(GraphType)` with `GraphType.OVERLAY` last.
- **Hardware & threading:** Enable capture/integration controls per spectrometer capabilities (including `max_fps=0` freerun and `property_info('exposure_time')` float bounds). Update spectrometer properties through thread-safe `properties_set_many()` rather than buffering until the next frame; synchronize aggregator resets with hardware property application. Never clip dark-subtracted intensities at `0.0` (preserve negative noise so averages stay unbiased), and check `np.poly1d` calibration coefficients with `is not None` rather than truthiness.
- **Cross-platform & packaging:**
  - Support both `type:target` and Windows-friendly `type=target` via `tobes_ui/types.py` helpers, and sanitize generated filenames for all platforms.
  - Package icons under `tobes_ui/icons/*.png` and load via `importlib.resources`; keep `tests*` excluded in `pyproject.toml`.
  - Loader plugins inherit `Loader` (`from_file(cls, file: str) -> Spectrum`, optional `priority: int = 0` so generic fallbacks like `CsvLoader` at `priority=100` always run after specialized loaders), avoid shadowing stdlib module names (e.g., `plain_csv.py`), stay strict `utf-8-sig` for text formats (no `latin-1`/`cp1252` fallback), and reject malformed/ambiguous inputs cleanly.

## Misc
- **Spectral overlays & standards:**
  - Use **ISO 20473** spectral boundaries consistently everywhere: UVC `100–280`, UVB `280–315`, UVA `315–380`, VIS `380–780`, NIR `780–1400`, SWIR `1400–3000`, MWIR `3000–8000` nm.
  - Place background spectral band underlays at negative `zorder` so they render beneath `GraphSpectrum._im` (`zorder=0`).
  - Call `ReferenceOverlayLayer.refresh_band_labels()` on both legend sync (including hide/removal) and resize so top spectral band labels shift to `BAND_LABEL_BOTTOM_Y` instead of colliding with an upper-right legend.
