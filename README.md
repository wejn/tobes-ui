# tobes-ui: **To**tally **Be**arable **S**pectrometer **UI**

A (G)UI for several spectrometers:
- [Torch Bearer](https://www.torchbearer.tech/) Spectrometer (`Y21B7W10034CCPD`)
  available on Amazon and AliExpress ([TB Store](https://www.aliexpress.com/store/1104401209))
- Ocean Optics Flame-S, USB4000, and possibly others

It also supports visualization of data in several formats:
- its own `json` saves;
-  `csv` or `ohs` from another Chinese spectrometer family (Hopoocolor HPCS-320,
HPCS-330P);
- `csv` from the `HPCS-310` colorimeter
- plain delimited `csv`/`tsv`/`txt` containing `<wavelength> <counts>` pairs
  (`,`, `;`, tab, or whitespace separators; optional European decimal commas,
  `#` comments, and arbitrary header/trailer lines).

## Install

- `pipx install tobes-ui`

or:

- `pip install tobes-ui`

If you want support for Ocean Optics, you also need to install `tobes-ui[ocean]`,
and also (for Linux and Windows) follow the
[OS support instructions](https://github.com/ap--/python-seabreeze/blob/main/os_support/readme.md)
on python-seabreeze.

> Note: I develop tobes on Linux, so other platforms are strictly best effort.

## Usage

Basic invocation parameters:

```
usage: main.py [-h] [-b] [-p] [-L] [-e EXPOSURE] [-q | -t GRAPH_TYPE] [-o | -n]
               [-f FILE_TEMPLATE] [-d [DATA ...]] [-s HISTORY_SIZE] [-l LOG_LEVEL]
               [--log-file LOG_FILE] [-m MODE] [-x SET_PROPERTY]
               [input_device]

Totally Bearable Spectrometer UI

positional arguments:
  input_device          Spectrometer device; e.g. /dev/ttyUSB0, type:/dev/foo, or type=COM3
                        (Windows) (registered types: fake, fake-spectrometer, oo, ocean,
                        oceanoptics, tb, torchbearer)

options:
  -h, --help            show this help message and exit
  -b, --backends        List all spectrometer backends and exit
  -p, --properties      List all spectrometer properties and exit
  -L, --loaders         List all file loaders and exit
  -e, --exposure EXPOSURE
                        Exposure time in milliseconds (positive number) or 'auto' (default:
                        auto)
  -q, --quick-graph     Enable quick (LINE) graph mode
  -t, --graph_type GRAPH_TYPE
                        Graph type (LINE, SPECTRUM, CIE1931, CIE1960UCS, CIE1976UCS, TM30,
                        CES, CRI, OVERLAY) (default: app setting or SPECTRUM)
  -o, --oneshot         One shot mode (single good capture)
  -n, --no-refresh      Start without refresh
  -f, --file_template FILE_TEMPLATE
                        File template (without .ext) for data export (default:
                        'spectrum-{timestamp_full}{graph_type}'),
                        '{name}-{timestamp_full}{graph_type}' might be also useful
  -d, --data [DATA ...]
                        File(s) (or type:file / type=file) to load for viewing (disables
                        data refresh); (loaders: hpcs, hpcs-csv, hpcs310, hpcs310-csv, json,
                        ohs, hopoo-ohs, csv, tsv, txt)
  -s, --history-size HISTORY_SIZE
                        Size of the measurement history (default: 50)
  -l, --log-level LOG_LEVEL
                        Logging level to configure: DEBUG, INFO, WARN, ERROR, FATAL
                        (default: app setting or WARN)
  --log-file LOG_FILE   Logfile to write to (defaults to none (=console))
  -m, --mode MODE       Mode to run in: PLOT, WLC (default PLOT)
  -x, --set-property SET_PROPERTY
                        Property to set on spectrometer: name=value (can be repeated)
```

My typical use is as follows (but most of the parameters can also be tweaked at
runtime in the UI now):

``` sh
# To gather new data from Torch Bearer:
python3 -m tobes_ui.main /dev/ttyUSB0 -e auto -o
# or (if you use pipx): tobes-ui /dev/...

# To gather new data from Ocean Optics:
python3 -m tobes_ui.main oo: -e auto -o

# To "replay" existing samples:
python3 -m tobes_ui.main -d examples/*.json
# or (if you use pipx): tobes-ui -d ...

# To perform wavelength calibration (OO only):
python3 -m tobes_ui.main oo: -m wlc

# To perform wavelength calibration using fake (replay) spectrometer
python3 -m tobes_ui.main fake:examples/cali-sample.json -m wlc
```

The elements in the UI have tooltips to explain themselves.

## Screenshots

Everybody loves screenshots!

### Default spectrum graph
The first invocation from above would give you one-shot spectrum capture with
automatic exposure:

![Default graph](https://raw.githubusercontent.com/wejn/tobes-ui/master/screenshots/spectrum.png)

### Color quality graphs

There's a number of other graph types to choose from, too.

Plain CIE1976UCS:

![CIE1976UCS locus graph](https://raw.githubusercontent.com/wejn/tobes-ui/master/screenshots/cie1976ucs.png)

Other loci, e.g. CIE1931 (with shadows enabled):

![CIE1931 locus with shadows](https://raw.githubusercontent.com/wejn/tobes-ui/master/screenshots/cie1931-shadows.png)

Plus gamut / references (animated APNG cycling gamuts, blackbody locus/isotherms, and illuminants):

![CIE1931 locus with analytical bench](https://raw.githubusercontent.com/wejn/tobes-ui/master/screenshots/cie1931-analytical.png)

CRI:

![CRI graph](https://raw.githubusercontent.com/wejn/tobes-ui/master/screenshots/cri.png)

TM30-18:

![TM30-18](https://raw.githubusercontent.com/wejn/tobes-ui/master/screenshots/tm30.png)

CES Color chart (animated swatches comparing Blackbody 2026 K vs. Auto TM-30 reference, and fidelity bars):

![CES color swatches](https://raw.githubusercontent.com/wejn/tobes-ui/master/screenshots/ces-swatch.png)

![CES color fidelity bars](https://raw.githubusercontent.com/wejn/tobes-ui/master/screenshots/ces-bars.png)

### Analytical graphs

Plus analytical "overlay" graph:

![Simple overlay of three spectra](https://raw.githubusercontent.com/wejn/tobes-ui/master/screenshots/overlay-noref-log.png)

With a slightly more advanced case: referenced against one spectrum, cycling through the
Transform modes (`Match @ 550 nm`, `Ratio`, `Peak`, and `Difference`):

![Overlay transform showcase](https://raw.githubusercontent.com/wejn/tobes-ui/master/screenshots/overlay.png)

### Acquisition parameters

The acquisition parameters can also now be changed at runtime (animated APNG cycling
`Avg (1)`, `Avg (20)`, and `Max (20)` sampling):

![Capture tools (acquisition parameters)](https://raw.githubusercontent.com/wejn/tobes-ui/master/screenshots/capture-tools.png)

### Wavelength calibration

The "wavelength calibration" allows you to calibrate the wavelength scale
of supported spectrometers (currently only Ocean Optics or fake (replay)
spectrometer):

![bigger screenshot of wlc](https://raw.githubusercontent.com/wejn/tobes-ui/master/screenshots/wlc-bigger.png)

## Exported data

Sample exported data:

``` json
{
    "status": "normal",
    "exposure": "automatic",
    "time": 329.1,
    "spd": {
        "340": 0.0,
        "341": 0.0,
        "...": "......",
        "595": 0.013011,
        "596": 0.013095,
        "597": 0.013176,
        "598": 0.013251,
        "599": 0.013318,
        "600": 0.013385,
        "601": 0.01345,
        "602": 0.013515,
        "603": 0.013575,
        "604": 0.013621,
        "605": 0.013648,
        "...": "......",
        "995": 0.005143,
        "996": 0.005075,
        "997": 0.005119,
        "998": 0.004982,
        "999": 0.004944,
        "1000": 0.004859
    },
    "wavelength_range": [
        340,
        1000
    ],
    "wavelengths_raw": [
        340,
        341,
        "...",
        999,
        1000
    ],
    "spd_raw": [
        0.0,
        0.0,
        "......",
        0.013011,
        0.013095,
        0.013176,
        0.013251,
        0.013318,
        0.013385,
        0.01345,
        0.013515,
        0.013575,
        0.013621,
        0.013648,
        "......",
        0.005143,
        0.005075,
        0.005119,
        0.004982,
        0.004944,
        0.004859
    ],
    "ts": 1751704901.025932,
    "name": "my fancy spectrum",
    "y_axis": "$W\\cdot{}m^{-2}\\cdot{}nm^{-1}$",
    "device": "Y21B7W10034CCPD",
    "meta": {
        "key": "value"
    }
}
```

Meaning of the keys:

| Key | Type | Default | Meaning |
| --- | ---- | ------- | ------- |
| status | enum | **required** | Status of the exposure (normal, over, under) |
| exposure | enum | **required** | Type of the exposure (manual, automatic) |
| time | float | **required** | Time (ms) of the exposure |
| spd | dict[int, float] | **required** | Dictionary of wavelength: intensity |
| wavelength\_range | range | from spd | Range of `spd` |
| wavelengths\_raw | list[float] | None | Raw wavelengths (device-specific) |
| spd\_raw | list[float] | None | Raw intensities (device-specific) |
| ts | unix ts | **required** | Unix timestamp of the measurement |
| name | str | None | Human-readable name for the measurement |
| y\_axis | str | `"counts"` | Unit for the Y-axis |
| device | str | None | Identifier of the device that took the measurement |
| meta | dict[str, any] | `{}` | Spectrometer-specific metadata |


## Origin

Originally forked from
[ZoidTechnology/Torch-Bearer-Tools](https://github.com/ZoidTechnology/Torch-Bearer-Tools)[^1]
and improved (beyond recognition).

[^1]: Discussed in the [Software Hacks Unlock Cheap
Spectrometer](https://hackaday.com/2025/03/31/software-hacks-unlock-cheap-spectrometer/)
article.

## Use-of-LLM disclosure

This project, since commit `d6e4a449fe62456b08bf0d04b7f733867e8ea48a`, relies
heavily on the use of generative models, and since commit
`b784a591f9c8dd7e53b48cbc478efea68d19e995`[^2] goes full throttle on it.

[^2]: Or thereabouts...

Even before the first commit mentioned, LLMs were consulted for various small
bits of the design (and Python features), too.

If any of that irks you, for whatever reason, you're welcome to use something
else. Or better yet, write a comparable spectrometer UI by hand, from scratch,
and send me a link. Happy to take it for a spin.

## License

GPLv3
