"""Headless unit tests for ActionSpec, action widgets, graph type buttons, and PlotGUI shortcuts."""

from dataclasses import FrozenInstanceError
from importlib import resources
import tkinter as tk
from tkinter import ttk

import pytest

from tobes_ui.types import GraphType, RefreshType
from tobes_ui.ui_elements import (
    ActionSpec,
    Button,
    GRAPH_TYPE_SPECS,
    ShortcutRegistry,
    ToggleButton,
    _load_icon,
    create_action_widget,
    format_shortcut_tooltip,
    format_shortcuts,
)

from tests.gui_helpers import HeadlessRoot as _FakeRoot, make_headless_plot_gui

# pylint: disable=missing-function-docstring,missing-class-docstring,protected-access
# pylint: disable=too-few-public-methods,too-many-public-methods,too-many-lines


class _FakeChildFrame:
    """Minimal parent frame stub pointing to a headless root via winfo_toplevel()."""

    def __init__(self, root):
        self._root = root

    def winfo_toplevel(self):
        return self._root


class _FakeBoolVar:
    """Headless stand-in for tk.BooleanVar."""

    def __init__(self, value=False):
        self._value = bool(value)

    def get(self):
        return self._value

    def set(self, value):
        self._value = bool(value)


def _patch_headless_tk_buttons(monkeypatch):
    """Patch Tk base initializers so real Button/ToggleButton work without a display."""

    tooltips = []
    commands = {}

    def _fake_widget_init(self, parent, **kwargs):
        self.parent = parent
        commands[self] = kwargs.get('command')
        self._states = set()

    def _state(self, statespec=None):
        if statespec is None:
            return tuple(sorted(self._states))
        for spec in statespec:
            if spec.startswith('!'):
                self._states.discard(spec[1:])
            else:
                self._states.add(spec)
        return ()

    def _instate(self, statespec):
        for spec in statespec:
            if spec.startswith('!'):
                if spec[1:] in self._states:
                    return False
            elif spec not in self._states:
                return False
        return True

    monkeypatch.setattr('tobes_ui.ui_elements._load_icon', lambda _name: None)
    monkeypatch.setattr(
        'tobes_ui.ui_elements.ToolTip',
        lambda widget, text=None: tooltips.append((widget, text)),
    )
    monkeypatch.setattr('tobes_ui.ui_elements.tk.BooleanVar', _FakeBoolVar)
    monkeypatch.setattr(ttk.Button, '__init__', _fake_widget_init)
    monkeypatch.setattr(ttk.Button, 'state', _state)
    monkeypatch.setattr(ttk.Button, 'instate', _instate)
    monkeypatch.setattr(ttk.Checkbutton, '__init__', _fake_widget_init)
    monkeypatch.setattr(ttk.Checkbutton, 'state', _state)
    monkeypatch.setattr(ttk.Checkbutton, 'instate', _instate)
    return tooltips, commands


# ---------------------------------------------------------------------------
# 1. ActionSpec + create_action_widget + Button/ToggleButton disabled guards
# ---------------------------------------------------------------------------


def test_action_spec_defaults_and_immutability():
    spec = ActionSpec(
        name='demo',
        icon='snapshot',
        tooltip='Demo tooltip',
        callback=lambda: None,
    )
    assert isinstance(spec.shortcuts, tuple) and not spec.shortcuts
    assert spec.toggle is False
    assert spec.default_value is False
    assert not hasattr(spec, 'allow_in_text_input')
    with pytest.raises(FrozenInstanceError):
        spec.name = 'mutated'


def test_format_shortcut_tooltip_covers_modifiers_special_keys_and_dedup():
    assert format_shortcut_tooltip('Plain', ()) == 'Plain'
    assert format_shortcut_tooltip('Refresh', ('<Control-r>', '<Control-R>')) == (
        'Refresh\n(key: Ctrl+R)'
    )
    assert format_shortcut_tooltip('Quit', ('<Control-Escape>', '<Control-q>', '<Control-Q>')) == (
        'Quit\n(keys: Ctrl+Esc, Ctrl+Q)'
    )
    assert format_shortcut_tooltip('Rename', ('<Control-Return>',)) == 'Rename\n(key: Ctrl+Enter)'
    assert format_shortcut_tooltip('Line', ('<Control-Key-1>',)) == 'Line\n(key: Ctrl+1)'
    assert format_shortcut_tooltip('Opts', ('<Shift-F4>',)) == 'Opts\n(key: Shift+F4)'
    assert format_shortcut_tooltip('Clear', ('<Control-F12>',)) == 'Clear\n(key: Ctrl+F12)'
    assert format_shortcut_tooltip('Remove', ('<F12>',)) == 'Remove\n(key: F12)'
    assert format_shortcut_tooltip('Oneshot', ('<F5>', '<Control-g>', '<Control-G>')) == (
        'Oneshot\n(keys: F5, Ctrl+G)'
    )
    assert format_shortcut_tooltip('Start', ('<Alt-Up>', '<Alt-Home>')) == (
        'Start\n(keys: Alt+Up (↑), Alt+Home)'
    )
    assert format_shortcut_tooltip('End', ('<Alt-Down>', '<Alt-End>')) == (
        'End\n(keys: Alt+Down (↓), Alt+End)'
    )
    assert format_shortcut_tooltip('Back', ('<Alt-Left>', '<Control-Prior>')) == (
        'Back\n(keys: Alt+Left (←), Ctrl+PgUp)'
    )
    assert format_shortcut_tooltip('Forward', ('<Alt-Right>', '<Control-Next>')) == (
        'Forward\n(keys: Alt+Right (→), Ctrl+PgDn)'
    )


def test_create_action_widget_regular_button_and_disabled_guard(monkeypatch):
    tooltips, commands = _patch_headless_tk_buttons(monkeypatch)
    root = _FakeRoot()
    parent = _FakeChildFrame(root)
    calls = []

    spec = ActionSpec(
        name='snap_button',
        icon='snapshot',
        tooltip='Take snapshot',
        callback=lambda: calls.append('snap'),
        shortcuts=('<F3>',),
    )
    widget = create_action_widget(parent, spec, root=root)

    assert isinstance(widget, Button)
    assert widget.disabled is False
    assert tooltips == [(widget, 'Take snapshot\n(key: F3)')]
    assert set(root.bindings) == {'<F3>'}

    # Click command, programmatic trigger, and shortcut all fire while enabled
    commands[widget]()
    widget.trigger()
    root.fire('<F3>')
    assert calls == ['snap', 'snap', 'snap']

    # Once disabled, click command, trigger, AND shortcut must NOT fire
    widget.disabled = True
    assert widget.disabled is True
    commands[widget]()
    widget.trigger()
    root.fire('<F3>')
    assert calls == ['snap', 'snap', 'snap']

    # Re-enabling restores shortcut and trigger
    widget.disabled = False
    root.fire('<F3>')
    assert calls == ['snap', 'snap', 'snap', 'snap']


def test_create_action_widget_falls_back_to_parent_toplevel_and_handles_empty_shortcuts(
    monkeypatch,
):
    tooltips, _commands = _patch_headless_tk_buttons(monkeypatch)
    root = _FakeRoot()
    parent = _FakeChildFrame(root)
    calls = []

    spec = ActionSpec(
        name='save_plot',
        icon='plot_save',
        tooltip='Save plot',
        callback=lambda: calls.append('save_plot'),
        shortcuts=('<Shift-F2>',),
    )
    save_widget = create_action_widget(parent, spec)
    assert set(root.bindings) == {'<Shift-F2>'}
    root.fire('<Shift-F2>')
    assert calls == ['save_plot']

    no_shortcut_root = _FakeRoot()
    no_shortcut_spec = ActionSpec(
        name='plain',
        icon='snapshot',
        tooltip='Plain',
        callback=lambda: calls.append('plain'),
    )
    plain_widget = create_action_widget(no_shortcut_root, no_shortcut_spec)
    assert not no_shortcut_root.bindings
    assert tooltips == [
        (save_widget, 'Save plot\n(key: Shift+F2)'),
        (plain_widget, 'Plain'),
    ]


def test_create_action_widget_toggle_button_and_disabled_guard(monkeypatch):
    tooltips, _commands = _patch_headless_tk_buttons(monkeypatch)
    root = _FakeRoot()
    calls = []

    spec = ActionSpec(
        name='capture_options_toggle_button',
        icon='capture_opts',
        tooltip='Capture options',
        callback=calls.append,
        shortcuts=('<Shift-F4>',),
        toggle=True,
        default_value=False,
    )
    widget = create_action_widget(root, spec, root=root)

    assert isinstance(widget, ToggleButton)
    assert tooltips == [(widget, 'Capture options\n(key: Shift+F4)')]
    assert widget._var.get() is False
    assert set(root.bindings) == {'<Shift-F4>'}

    # Shortcut toggles state True -> False
    root.fire('<Shift-F4>')
    assert widget._var.get() is True
    root.fire('<Shift-F4>')
    assert widget._var.get() is False
    assert calls == [True, False]

    # Disabled guard blocks toggle(), _command(), AND shortcut without flipping state
    widget.disabled = True
    widget.toggle()
    widget._command()
    root.fire('<Shift-F4>')
    assert widget._var.get() is False
    assert calls == [True, False]

    # set_state updates without invoking callback
    widget.disabled = False
    widget.set_state(True)
    assert widget._var.get() is True
    assert calls == [True, False]


# ---------------------------------------------------------------------------
# 2. Radio ToggleButton (allow_deselect=False) and GRAPH_TYPE_SPECS metadata
# ---------------------------------------------------------------------------


def test_toggle_button_allow_deselect_false_behaves_like_radio(monkeypatch):
    _tooltips, commands = _patch_headless_tk_buttons(monkeypatch)
    root = _FakeRoot()
    changes = []

    widget = ToggleButton(
        root,
        'line_graph',
        'Line graph',
        on_change=changes.append,
        default_value=False,
        allow_deselect=False,
    )

    # Disabled toggle / click is suppressed
    widget.disabled = True
    widget.toggle()
    commands[widget]()
    assert widget._var.get() is False
    assert not changes

    # Enabling and toggling on activates and fires callback
    widget.disabled = False
    widget.toggle()
    assert widget._var.get() is True
    assert changes == [True]

    # Second shortcut toggle() on already-selected button is a no-op
    widget.toggle()
    assert widget._var.get() is True
    assert changes == [True]

    # Simulating user click on already-selected Checkbutton (Tk flips var False before command)
    widget._var.set(False)
    commands[widget]()
    assert widget._var.get() is True
    assert changes == [True]

    # Programmatic set_state(False) deselects without firing callback
    widget.set_state(False)
    assert widget._var.get() is False
    assert changes == [True]

    # Clicking unselected button activates and fires callback
    widget._var.set(True)
    commands[widget]()
    assert widget._var.get() is True
    assert changes == [True, True]


def test_graph_type_specs_ordering_and_ces_metadata():
    graph_keys = tuple(spec.graph_key for spec in GRAPH_TYPE_SPECS)
    assert graph_keys == tuple(GraphType)
    assert graph_keys[-1] is GraphType.OVERLAY

    tm30_idx = graph_keys.index(GraphType.TM30)
    ces_spec = GRAPH_TYPE_SPECS[tm30_idx + 1]
    assert ces_spec.graph_key is GraphType.CES
    assert ces_spec.name == 'CES'
    assert ces_spec.tooltip == 'CES color chart'
    assert ces_spec.shortcuts == ()
    assert ces_spec.button_name == 'graph_type_ces'

    assert {spec.button_name for spec in GRAPH_TYPE_SPECS} == {
        f'graph_type_{gt.name.lower()}' for gt in GraphType
    }


# ---------------------------------------------------------------------------
# 3. PlotGUI declarative action specs, unique non-conflicting shortcuts, dispatch
# ---------------------------------------------------------------------------


def _make_action_probe_gui(refresh_type=RefreshType.NONE):
    return make_headless_plot_gui(refresh_type=refresh_type)


def test_plot_gui_action_specs_completeness_icons_and_unique_safe_shortcuts():  # pylint: disable=too-many-locals
    gui = _make_action_probe_gui(refresh_type=RefreshType.NONE)
    toolbar_groups = gui._toolbar_action_groups()
    history_groups = gui._history_action_groups()

    toolbar_specs = [
        item for group in toolbar_groups for item in group if isinstance(item, ActionSpec)
    ]
    history_specs = [
        item for group in history_groups for item in group if isinstance(item, ActionSpec)
    ]
    all_specs = toolbar_specs + history_specs

    graph_type_names = {spec.button_name for spec in GRAPH_TYPE_SPECS}
    assert {s.name for s in toolbar_specs} == {
        'name_button',
        'plot_save_button',
        'raw_save_button',
        'history_toggle_button',
        'auto_capture_button',
        'snap_button',
        'capture_options_toggle_button',
        'refresh_toggle_button',
        'oneshot_button',
        'graph_options_toggle_button',
        *graph_type_names,
        'app_options_button',
        'power_button',
    }
    assert {s.name for s in history_specs} == {
        'last_spectrum_button',
        'history_start_button',
        'history_back_button',
        'history_forward_button',
        'history_end_button',
        'add_spectra_button',
        'remove_button',
        'clear_button',
    }
    assert len(toolbar_specs) == 21
    assert len(history_specs) == 8
    assert len(all_specs) == 29

    # No dropdown tuple factories remain in toolbar groups
    assert not [
        item for group in toolbar_groups for item in group if isinstance(item, tuple)
    ]

    # Graph options button precedes all graph type radio buttons in toolbar order
    toolbar_order = [s.name for s in toolbar_specs]
    opts_idx = toolbar_order.index('graph_options_toggle_button')
    graph_indices = [toolbar_order.index(spec.button_name) for spec in GRAPH_TYPE_SPECS]
    assert all(idx > opts_idx for idx in graph_indices)
    assert graph_indices == list(range(graph_indices[0], graph_indices[0] + len(GRAPH_TYPE_SPECS)))

    # Graph type ActionSpecs are radio-style non-deselectable toggles
    specs_by_name = {s.name: s for s in all_specs}
    for spec in GRAPH_TYPE_SPECS:
        action = specs_by_name[spec.button_name]
        assert action.toggle is True
        assert action.allow_deselect is False

    # Every referenced icon PNG exists on disk and every spec defines plain tooltip
    # (and non-empty shortcuts except CES which intentionally has none).
    icons_dir = resources.files('tobes_ui').joinpath('icons')
    for spec in all_specs:
        assert icons_dir.joinpath(f'{spec.icon}.png').is_file(), f'Missing icon: {spec.icon}.png'
        assert spec.tooltip
        assert '\n(key' not in spec.tooltip
        if spec.name == 'graph_type_ces':
            assert not spec.shortcuts
        else:
            assert spec.shortcuts

    # Verify the 8 refactored shortcuts and formatted tooltips explicitly
    expected_refactored = {
        'capture_options_toggle_button': (
            ('<Shift-F4>',),
            'Capture options\n(key: Shift+F4)',
        ),
        'plot_save_button': (
            ('<Shift-F2>',),
            'Save plot data as png\n(key: Shift+F2)',
        ),
        'history_toggle_button': (
            ('<F6>',),
            'Show history panel\n(key: F6)',
        ),
        'add_spectra_button': (
            ('<Control-o>', '<Control-O>'),
            'Load spectrum files into history\n(key: Ctrl+O)',
        ),
        'remove_button': (
            ('<F12>',),
            'Remove the current spectrum data\n(key: F12)',
        ),
        'history_start_button': (
            ('<Alt-Up>', '<Alt-Home>', '<Control-Home>'),
            'Go to the start of history\n(keys: Alt+Up (↑), Alt+Home, Ctrl+Home)',
        ),
        'history_back_button': (
            ('<Alt-Left>', '<Control-Left>', '<Control-Prior>', '<Prior>'),
            'Go back in history\n(keys: Alt+Left (←), Ctrl+Left (←), Ctrl+PgUp, PgUp)',
        ),
        'history_forward_button': (
            ('<Alt-Right>', '<Control-Right>', '<Control-Next>', '<Next>'),
            'Go forward in history\n(keys: Alt+Right (→), Ctrl+Right (→), Ctrl+PgDn, PgDn)',
        ),
        'history_end_button': (
            ('<Alt-Down>', '<Alt-End>', '<Control-End>'),
            'Go to the end of history\n(keys: Alt+Down (↓), Alt+End, Ctrl+End)',
        ),
    }
    for name, (expected_shortcuts, expected_tooltip) in expected_refactored.items():
        spec = specs_by_name[name]
        assert spec.shortcuts == expected_shortcuts
        assert format_shortcut_tooltip(spec.tooltip, spec.shortcuts) == expected_tooltip

    # Collect every PlotGUI shortcut (29 buttons including graph types + F7/F8) and assert unique
    all_keys = [
        *(key for spec in all_specs for key in spec.shortcuts),
        '<F7>',
        '<F8>',
    ]
    assert len(all_keys) == len(set(all_keys)), 'Duplicate shortcuts detected!'
    registered = set(all_keys)

    # None of the text-input-conflicting shortcuts may remain
    assert registered.isdisjoint({
        '<Control-c>',
        '<Control-C>',
        '<Control-e>',
        '<Control-E>',
        '<Control-h>',
        '<Control-H>',
        '<Control-x>',
        '<Control-X>',
        '<Control-Delete>',
        '<Shift-Delete>',
        '<Control-Up>',
        '<Control-Down>',
    })

    # Spot-check safe & refactored key shortcuts across all groups
    assert {
        '<Control-Return>',
        '<Shift-F2>',
        '<Shift-F4>',
        '<Control-o>',
        '<Control-s>',
        '<F2>',
        '<F3>',
        '<F4>',
        '<F5>',
        '<F6>',
        '<F7>',
        '<F8>',
        '<F9>',
        '<F10>',
        '<F11>',
        '<F12>',
        '<Control-r>',
        '<Control-g>',
        '<Control-l>',
        '<Control-F12>',
        '<Control-q>',
        '<Control-Escape>',
        '<Alt-Left>',
        '<Alt-Right>',
        '<Alt-Up>',
        '<Alt-Down>',
        '<Alt-Home>',
        '<Alt-End>',
        '<Control-Left>',
        '<Control-Right>',
        '<Control-Home>',
        '<Control-End>',
        '<Control-Prior>',
        '<Control-Next>',
        '<Prior>',
        '<Next>',
        '<Control-Key-1>',
        '<Control-Key-4>',
        '<Control-Key-9>',
    }.issubset(registered)


def test_plot_gui_action_specs_dispatch_to_expected_handlers(monkeypatch):
    gui = _make_action_probe_gui(refresh_type=RefreshType.NONE)
    calls = []

    monkeypatch.setattr(gui, 'action_rename', lambda uids: calls.append(('rename', uids)))
    monkeypatch.setattr(gui, 'action_plot_save', lambda: calls.append(('plot_save',)))
    monkeypatch.setattr(gui, 'action_save', lambda uids: calls.append(('save', uids)))
    monkeypatch.setattr(
        gui, 'action_show_history_panel', lambda v: calls.append(('history_panel', v))
    )
    monkeypatch.setattr(
        gui, 'action_auto_capture_into_history', lambda v: calls.append(('auto_capture', v))
    )
    monkeypatch.setattr(
        gui, 'action_snapshot_current_spectrum', lambda: calls.append(('snapshot',))
    )
    monkeypatch.setattr(
        gui, 'action_show_capture_options_panel', lambda v: calls.append(('capture_panel', v))
    )
    monkeypatch.setattr(gui, 'action_set_refresh', lambda rt: calls.append(('refresh', rt)))
    monkeypatch.setattr(
        gui, 'action_show_graph_options_panel', lambda v: calls.append(('graph_panel', v))
    )
    monkeypatch.setattr(gui, 'action_quit', lambda: calls.append(('quit',)))
    monkeypatch.setattr(
        gui, 'action_set_graph_type', lambda gt: calls.append(('graph_type', gt))
    )
    monkeypatch.setattr(gui, 'action_show_live_capture', lambda: calls.append(('live',)))
    monkeypatch.setattr(
        gui,
        'action_history_move',
        lambda relative=None, absolute=None: calls.append(('move', relative, absolute)),
    )
    monkeypatch.setattr(
        gui, 'action_add_more_saved_files', lambda: calls.append(('add_files',))
    )
    monkeypatch.setattr(gui, 'action_delete', lambda uids: calls.append(('delete', uids)))
    monkeypatch.setattr(gui, '_action_app_options', lambda: calls.append(('app_options',)))
    monkeypatch.setattr(gui, '_update_status', lambda msg: calls.append(('status', msg)))

    specs = {
        item.name: item
        for group in gui._toolbar_action_groups() + gui._history_action_groups()
        for item in group
        if isinstance(item, ActionSpec)
    }

    specs['name_button'].callback()
    specs['plot_save_button'].callback()
    specs['raw_save_button'].callback()
    specs['history_toggle_button'].callback(True)
    specs['auto_capture_button'].callback(False)
    specs['snap_button'].callback()
    specs['capture_options_toggle_button'].callback(True)
    specs['refresh_toggle_button'].callback(True)
    specs['refresh_toggle_button'].callback(False)
    specs['oneshot_button'].callback()
    specs['graph_options_toggle_button'].callback(True)
    for spec in GRAPH_TYPE_SPECS:
        specs[spec.button_name].callback(False)
        specs[spec.button_name].callback(True)
    specs['app_options_button'].callback()
    specs['power_button'].callback()
    specs['last_spectrum_button'].callback()
    specs['history_start_button'].callback()
    specs['history_back_button'].callback()
    specs['history_forward_button'].callback()
    specs['history_end_button'].callback()
    specs['add_spectra_button'].callback()
    specs['remove_button'].callback()
    specs['clear_button'].callback()

    assert calls == [
        ('rename', 'current'),
        ('plot_save',),
        ('save', 'current'),
        ('history_panel', True),
        ('auto_capture', False),
        ('snapshot',),
        ('capture_panel', True),
        ('refresh', RefreshType.CONTINUOUS),
        ('refresh', RefreshType.NONE),
        ('refresh', RefreshType.ONESHOT),
        ('graph_panel', True),
        *(('graph_type', spec.graph_key) for spec in GRAPH_TYPE_SPECS),
        ('app_options',),
        ('quit',),
        ('live',),
        ('move', None, 0),
        ('move', -1, None),
        ('move', 1, None),
        ('move', None, -1),
        ('add_files',),
        ('delete', 'current'),
        ('delete', 'all'),
    ]


def test_plot_gui_icon_frame_and_button_groups_bind_directly_on_root(monkeypatch):
    tooltips, _commands = _patch_headless_tk_buttons(monkeypatch)

    class _FrameStub:
        def __init__(self, parent, **_kw):
            self._parent = parent

        def grid(self, **_kw):
            pass

        def grid_columnconfigure(self, *_a, **_kw):
            pass

        def winfo_toplevel(self):
            return self._parent.winfo_toplevel()

    class _SeparatorStub:
        def __init__(self, _parent, **_kw):
            pass

        def grid(self, **_kw):
            pass

    monkeypatch.setattr('tobes_ui.plot_view.tk.Frame', _FrameStub)
    monkeypatch.setattr('tobes_ui.plot_view.Separator', _SeparatorStub)
    monkeypatch.setattr(Button, 'grid', lambda *_a, **_kw: None)
    monkeypatch.setattr(ToggleButton, 'grid', lambda *_a, **_kw: None)

    gui = _make_action_probe_gui(refresh_type=RefreshType.NONE)
    events = []
    monkeypatch.setattr(
        gui, 'action_switch_graph_type', lambda prev: events.append(('switch', prev))
    )
    monkeypatch.setattr(
        gui, 'action_set_graph_type', lambda gt: events.append(('graph', gt))
    )
    monkeypatch.setattr(
        gui,
        'action_show_capture_options_panel',
        lambda val: events.append(('capture_opts', val)),
    )
    monkeypatch.setattr(gui, 'action_plot_save', lambda: events.append(('plot_save',)))
    monkeypatch.setattr(gui, 'action_delete', lambda uids: events.append(('delete', uids)))
    monkeypatch.setattr(
        gui,
        'action_history_move',
        lambda relative=None, absolute=None: events.append(('move', relative, absolute)),
    )

    from tobes_ui.plot_view import PlotView  # pylint: disable=import-outside-toplevel

    view = PlotView(gui._root)
    view.build_icon_frame(
        _FrameStub(gui._root), gui._toolbar_action_groups(), gui._navigation_action_specs()
    )
    hist_created = view.create_button_groups(
        _FrameStub(gui._root), gui._history_action_groups(), stretch_sep_last=False
    )

    assert set(view.toolbar.graph_type_buttons) == set(GraphType)
    tooltip_by_widget = dict(tooltips)
    assert tooltip_by_widget[view.toolbar.refresh_toggle_button] == (
        'Keep refreshing data\n(key: Ctrl+R)'
    )
    assert tooltip_by_widget[view.toolbar.buttons['power_button']] == (
        'Quit application\n(keys: Ctrl+Esc, Ctrl+Q)'
    )
    assert tooltip_by_widget[hist_created['history_back_button']] == (
        'Go back in history\n(keys: Alt+Left (←), Ctrl+Left (←), Ctrl+PgUp, PgUp)'
    )
    for spec in GRAPH_TYPE_SPECS:
        btn = view.toolbar.graph_type_buttons[spec.graph_key]
        assert tooltip_by_widget[btn] == format_shortcut_tooltip(spec.tooltip, spec.shortcuts)
    assert tooltip_by_widget[view.toolbar.graph_type_buttons[GraphType.CES]] == 'CES color chart'

    # Dispatch representative bindings directly through root
    gui._root.fire('<F7>')
    gui._root.fire('<F8>')
    gui._root.fire('<Shift-F4>')
    gui._root.fire('<Shift-F2>')
    gui._root.fire('<F12>')
    gui._root.fire('<Alt-Left>')
    gui._root.fire('<Control-Left>')
    gui._root.fire('<Control-Right>')
    gui._root.fire('<Control-Home>')
    gui._root.fire('<Control-End>')
    gui._root.fire('<Prior>')
    gui._root.fire('<Next>')
    gui._root.fire('<Control-Key-8>')

    assert events == [
        ('switch', True),
        ('switch', False),
        ('capture_opts', True),
        ('plot_save',),
        ('delete', 'current'),
        ('move', -1, None),
        ('move', -1, None),
        ('move', 1, None),
        ('move', None, 0),
        ('move', None, -1),
        ('move', -1, None),
        ('move', 1, None),
        ('graph', GraphType.TM30),
    ]


def test_setup_icon_frame_replay_mode_omits_double_separator(monkeypatch):
    _patch_headless_tk_buttons(monkeypatch)

    gridded = []
    col_configs = []

    class _FrameStub:
        def __init__(self, parent, **_kw):
            self._parent = parent

        def grid(self, **kw):
            gridded.append(('stretch', kw.get('column')))

        def grid_columnconfigure(self, col, **kw):
            col_configs.append((col, kw))

        def winfo_toplevel(self):
            return self._parent.winfo_toplevel()

    class _SeparatorStub:
        def __init__(self, _parent, **_kw):
            pass

        def grid(self, **kw):
            gridded.append(('sep', kw.get('column')))

    monkeypatch.setattr('tobes_ui.plot_view.tk.Frame', _FrameStub)
    monkeypatch.setattr('tobes_ui.plot_view.Separator', _SeparatorStub)
    monkeypatch.setattr(Button, 'grid', lambda _s, **kw: gridded.append(('button', kw['column'])))
    monkeypatch.setattr(
        ToggleButton, 'grid', lambda _s, **kw: gridded.append(('toggle', kw['column']))
    )

    from tobes_ui.plot_view import PlotView  # pylint: disable=import-outside-toplevel

    gui = _make_action_probe_gui(refresh_type=RefreshType.DISABLED)
    PlotView(gui._root).build_icon_frame(
        _FrameStub(gui._root), gui._toolbar_action_groups(), gui._navigation_action_specs()
    )

    assert gridded == [
        ('button', 0),
        ('button', 1),
        ('button', 2),
        ('sep', 3),
        ('toggle', 4),
        ('sep', 5),
        ('toggle', 6),
        ('sep', 7),
        *(('toggle', col) for col in range(8, 8 + len(GRAPH_TYPE_SPECS))),
        ('stretch', 17),
        ('button', 18),
        ('button', 19),
    ]
    assert col_configs == [(17, {'weight': 1})]


def test_create_button_groups_skips_empty_groups_at_all_positions(monkeypatch):
    from tobes_ui.plot_view import PlotView  # pylint: disable=import-outside-toplevel

    gui = _make_action_probe_gui(refresh_type=RefreshType.DISABLED)

    def _run_case(groups, *, stretch_sep_last=True):
        gridded = []
        stretch_cols = []

        class _FrameStub:
            def __init__(self, _parent=None, **_kw):
                pass

            def grid(self, **kw):
                gridded.append(('stretch', kw['column']))

            def grid_columnconfigure(self, col, **kw):
                if kw.get('weight') == 1:
                    stretch_cols.append(col)

        class _SeparatorStub:
            def __init__(self, _parent, **_kw):
                pass

            def grid(self, **kw):
                gridded.append(('sep', kw['column']))

        class _ItemStub:
            def __init__(self, name):
                self._name = name

            def grid(self, **kw):
                gridded.append((self._name, kw['column']))

        monkeypatch.setattr('tobes_ui.plot_view.tk.Frame', _FrameStub)
        monkeypatch.setattr('tobes_ui.plot_view.Separator', _SeparatorStub)

        def _make_tool(name):
            return (name, lambda _parent, n=name: _ItemStub(n))

        tool_groups = [[_make_tool(name) for name in group] for group in groups]
        PlotView(gui._root).create_button_groups(
            _FrameStub(), tool_groups, stretch_sep_last=stretch_sep_last
        )
        return gridded, stretch_cols

    assert _run_case([[], ['a'], ['b']], stretch_sep_last=False) == (
        [('a', 0), ('sep', 1), ('b', 2)],
        [],
    )
    assert _run_case([['a'], [], [], ['b'], ['c']], stretch_sep_last=True) == (
        [('a', 0), ('sep', 1), ('b', 2), ('stretch', 3), ('c', 4)],
        [3],
    )
    assert _run_case([['a'], ['b'], []], stretch_sep_last=True) == (
        [('a', 0), ('stretch', 1), ('b', 2)],
        [1],
    )
    assert _run_case([[], ['a'], []], stretch_sep_last=True) == (
        [('a', 0)],
        [],
    )
    assert _run_case([[], []], stretch_sep_last=True) == ([], [])


def test_load_icon_missing_raises_file_not_found():
    with pytest.raises(FileNotFoundError):
        _load_icon('nonexistent_icon_name')


def test_load_icon_loads_all_packaged_ui_and_tool_icons():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.withdraw()

    try:
        gui = _make_action_probe_gui(refresh_type=RefreshType.NONE)
        action_icons = [
            item.icon
            for group in (*gui._toolbar_action_groups(), *gui._history_action_groups())
            for item in group
            if isinstance(item, ActionSpec)
        ]
        for icon_name in action_icons:
            img = _load_icon(icon_name)
            assert isinstance(img, tk.PhotoImage)
            assert img.width() > 0 and img.height() > 0
    finally:
        root.destroy()


def test_shortcut_registry_rejects_same_scope_duplicates_but_allows_distinct_targets():
    root = _FakeRoot()
    other_target = _FakeRoot()
    reg = ShortcutRegistry()

    called = []
    spec1 = ActionSpec('act1', '', 'Act 1', lambda: called.append('act1'), ('<Control-r>', '<R>'))
    spec_dup = ActionSpec('act_dup', '', 'Dup', lambda: called.append('dup'), ('<Control-r>',))
    spec_other_scope = ActionSpec(
        'act_other', '', 'Other', lambda: called.append('other'), ('<Control-r>',)
    )

    reg.register(root, spec1)
    with pytest.raises(ValueError, match="Duplicate shortcut '<Control-r>'"):
        reg.register(root, spec_dup)

    # Distinct target widget scope is allowed to bind the same sequence
    reg.register(other_target, spec_other_scope)

    assert reg.sequences_for(root) == {'<Control-r>', '<R>'}
    assert reg.sequences_for(other_target) == {'<Control-r>'}
    assert reg.all_sequences() == {'<Control-r>', '<R>'}
    assert [s.name for s in reg.entries(root)] == ['act1']
    assert [s.name for s in reg.entries(other_target)] == ['act_other']
    assert [s.name for s in reg.entries()] == ['act1', 'act_other']

    root.fire('<Control-r>')
    other_target.fire('<Control-r>')
    assert called == ['act1', 'other']


def test_shortcut_bindings_return_break(monkeypatch):
    _patch_headless_tk_buttons(monkeypatch)
    root = _FakeRoot()
    reg = ShortcutRegistry()
    called = []

    spec = ActionSpec('act', '', 'Act', lambda: called.append('reg'), ('<Alt-Left>',))
    reg.register(root, spec)
    assert root.fire('<Alt-Left>') == 'break'

    spec_fallback = ActionSpec(
        'act_fb', 'icon', 'Act FB', lambda: called.append('fb'), ('<F10>',)
    )
    create_action_widget(_FakeChildFrame(root), spec_fallback, root=root, registry=None)
    assert root.fire('<F10>') == 'break'

    spec_custom = ActionSpec('act_custom', '', 'Custom', lambda: 'custom', ('<F9>',))
    reg.register(root, spec_custom)
    assert root.fire('<F9>') == 'custom'

    assert called == ['reg', 'fb']


def test_graph_type_specs_tooltips_derived_via_format_shortcut_tooltip():
    assert format_shortcuts(('<Delete>', '<KeyPress-Delete>')) == ['Del']
    for spec in GRAPH_TYPE_SPECS:
        formatted = format_shortcut_tooltip(spec.tooltip, spec.shortcuts)
        if spec.shortcuts:
            assert '\n(key' in formatted
        else:
            assert formatted == spec.tooltip


def test_plot_gui_shortcuts_fully_registered_in_view_registry():
    from tobes_ui.new_plot import PlotGUI  # pylint: disable=import-outside-toplevel

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.withdraw()

    from tobes_ui.graph_options import (  # pylint: disable=import-outside-toplevel
        GraphOptionsStore,
    )

    gui = PlotGUI(
        root,
        None,
        refresh_type=RefreshType.NONE,
        graph_type=GraphType.LINE,
        graph_options_store=GraphOptionsStore(),
    )
    try:
        root.update_idletasks()
        reg = gui._view.shortcuts

        expected_root = {
            seq
            for group in (*gui._toolbar_action_groups(), *gui._history_action_groups())
            for item in group
            if isinstance(item, ActionSpec)
            for seq in item.shortcuts
        }
        expected_root.update(
            seq for spec in gui._navigation_action_specs() for seq in spec.shortcuts
        )

        assert reg.sequences_for(root) == expected_root

        tree = gui._view.history.table
        assert tree is not None
        expected_tree = {
            seq for _n, _l, _m, seqs, _sh in tree.SHORTCUT_DEFS for seq in seqs
        }
        assert reg.sequences_for(tree) == expected_tree
        assert reg.all_sequences() == expected_root | expected_tree
    finally:
        gui._on_close()


def test_packaged_icons_are_96x96_rgba():
    from pathlib import Path  # pylint: disable=import-outside-toplevel
    from PIL import Image  # pylint: disable=import-outside-toplevel

    icon_dir = Path('tobes_ui/icons')
    pngs = sorted(icon_dir.glob('*.png'))
    app_icon = icon_dir / 'app_icon.png'
    assert app_icon in pngs
    with Image.open(app_icon) as img:
        assert img.size == (256, 256), f'{app_icon.name} has size {img.size}'
        assert img.mode == 'RGBA', f'{app_icon.name} has mode {img.mode}'
        alpha_min, alpha_max = img.getchannel('A').getextrema()
        assert alpha_min == 0 and alpha_max == 255

    ui_pngs = [p for p in pngs if p.name != 'app_icon.png']
    assert len(ui_pngs) == 29
    for path in ui_pngs:
        with Image.open(path) as img:
            assert img.size == (96, 96), f'{path.name} has size {img.size}'
            assert img.mode == 'RGBA', f'{path.name} has mode {img.mode}'


def test_load_app_icon_photos_returns_descending_hidpi_sizes():
    from tobes_ui.ui_elements import (  # pylint: disable=import-outside-toplevel
        APP_ICON_SIZES,
        load_app_icon_photos,
    )

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.withdraw()
    try:
        photos = load_app_icon_photos(root)
        assert len(photos) == len(APP_ICON_SIZES)
        dims = [(p.width(), p.height()) for p in photos]
        assert dims == [(s, s) for s in APP_ICON_SIZES]
        assert APP_ICON_SIZES == tuple(sorted(APP_ICON_SIZES, reverse=True))
        assert APP_ICON_SIZES[0] == 256
        assert APP_ICON_SIZES[-1] == 16
    finally:
        root.destroy()


def test_load_app_icon_photos_uses_optical_small_icon(monkeypatch):
    from tobes_ui import ui_elements  # pylint: disable=import-outside-toplevel

    calls: list[tuple[str, int]] = []
    real_icon_bytes = ui_elements._icon_png_bytes

    def _spy(name: str, size: int) -> bytes:
        calls.append((name, size))
        return real_icon_bytes(name, size)

    monkeypatch.setattr(ui_elements, '_icon_png_bytes', _spy)
    monkeypatch.setattr(
        tk,
        'PhotoImage',
        lambda data, master=None: (len(data), master),
    )

    sentinel = object()
    ui_elements.load_app_icon_photos(sentinel)
    assert calls == [
        (
            ui_elements.APP_ICON_SMALL_NAME
            if size <= ui_elements.APP_ICON_SMALL_MAX_SIZE
            else ui_elements.APP_ICON_NAME,
            size,
        )
        for size in ui_elements.APP_ICON_SIZES
    ]

    calls.clear()
    ui_elements.load_app_icon_photos(sentinel, name='line_graph')
    assert calls == [('line_graph', size) for size in ui_elements.APP_ICON_SIZES]


def test_icon_pixel_size_scales_with_dpi_and_falls_back_cleanly(monkeypatch):
    from tobes_ui.ui_elements import (  # pylint: disable=import-outside-toplevel
        get_icon_size,
        icon_pixel_size,
        set_icon_size,
    )

    class _FakeWidget:
        def __init__(self, dpi):
            self._dpi = dpi

        def winfo_fpixels(self, spec):
            assert spec == '1i'
            if isinstance(self._dpi, Exception):
                raise self._dpi
            return self._dpi

    assert icon_pixel_size(_FakeWidget(72.0)) == 24
    assert icon_pixel_size(_FakeWidget(96.0)) == 24
    assert icon_pixel_size(_FakeWidget(144.0)) == 36
    assert icon_pixel_size(_FakeWidget(192.0)) == 48
    assert icon_pixel_size(_FakeWidget(288.0)) == 72
    assert icon_pixel_size(_FakeWidget(tk.TclError('bad'))) == 24

    prev = get_icon_size()
    try:
        with pytest.raises(ValueError, match='Icon size'):
            set_icon_size('jumbo')
        assert set_icon_size('small') == 'small'
        assert get_icon_size() == 'small'
        assert icon_pixel_size(_FakeWidget(96.0)) == 16
        assert icon_pixel_size(_FakeWidget(138.0)) == 23
        assert icon_pixel_size(_FakeWidget(192.0)) == 32

        assert set_icon_size('huge') == 'huge'
        assert icon_pixel_size(_FakeWidget(96.0)) == 32
        assert icon_pixel_size(_FakeWidget(138.0)) == 46
        assert icon_pixel_size(_FakeWidget(192.0)) == 64

        assert icon_pixel_size(_FakeWidget(96.0), size='normal') == 24
    finally:
        set_icon_size(prev)

    monkeypatch.setattr(tk, '_default_root', None)
    assert icon_pixel_size() == 24


def test_load_icon_and_reload_methods_scale_for_dpi(monkeypatch):
    from tobes_ui.ui_elements import icon_pixel_size  # pylint: disable=import-outside-toplevel

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.withdraw()
    try:
        expected = icon_pixel_size(root)
        img = _load_icon('app_opts', widget=root)
        assert (img.width(), img.height()) == (expected, expected)

        # Simulate 96 DPI then 192 DPI widget queries
        class _DpiStub:
            def __init__(self, dpi):
                self._dpi = dpi
                self.tk = root.tk

            def winfo_fpixels(self, _spec):
                return self._dpi

        img_96 = _load_icon('app_opts', widget=_DpiStub(96.0))
        img_192 = _load_icon('app_opts', widget=_DpiStub(192.0))
        assert (img_96.width(), img_96.height()) == (24, 24)
        assert (img_192.width(), img_192.height()) == (48, 48)

        # Verify Button.reload_icon and ToggleButton.reload_icon
        btn = Button(root, 'app_opts', 'App')
        tbtn = ToggleButton(root, 'history', 'Hist')

        monkeypatch.setattr('tobes_ui.ui_elements.icon_pixel_size', lambda _w=None: 48)
        btn.reload_icon()
        tbtn.reload_icon()
        assert (btn._image_holder.width(), btn._image_holder.height()) == (48, 48)
        assert (tbtn._image_holder.width(), tbtn._image_holder.height()) == (48, 48)
    finally:
        root.destroy()


def test_button_and_toggle_button_use_zero_width(monkeypatch):
    seen_kwargs = []

    def _capture_init(self, parent, **kwargs):
        self.parent = parent
        seen_kwargs.append((type(self).__name__, kwargs))
        self._states = set()

    monkeypatch.setattr('tobes_ui.ui_elements._load_icon', lambda _name: None)
    monkeypatch.setattr('tobes_ui.ui_elements.ToolTip', lambda *_a, **_k: None)
    monkeypatch.setattr('tobes_ui.ui_elements.tk.BooleanVar', _FakeBoolVar)
    monkeypatch.setattr(ttk.Button, '__init__', _capture_init)
    monkeypatch.setattr(ttk.Checkbutton, '__init__', _capture_init)

    root = _FakeRoot()
    Button(root, 'snapshot', 'Snap')
    ToggleButton(root, 'history', 'Hist')

    assert len(seen_kwargs) == 2
    assert seen_kwargs[0][1]['width'] == 0
    assert seen_kwargs[0][1]['style'] == 'Flat.TButton'
    assert seen_kwargs[1][1]['width'] == 0
    assert seen_kwargs[1][1]['style'] == 'Flat.TCheckbutton'


def test_plot_gui_graph_type_radio_buttons_live_tk():
    from tobes_ui.graph_options import (  # pylint: disable=import-outside-toplevel
        GraphOptionsStore,
    )
    from tobes_ui.new_plot import PlotGUI  # pylint: disable=import-outside-toplevel

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    root.withdraw()

    gui = PlotGUI(
        root,
        None,
        refresh_type=RefreshType.NONE,
        graph_type=GraphType.LINE,
        graph_options_store=GraphOptionsStore(),
    )
    try:
        buttons = gui._view.toolbar.graph_type_buttons
        assert set(buttons) == set(GraphType)

        def _selected_types():
            return [gt for gt, btn in buttons.items() if btn.instate(['selected'])]

        # Initial graph type button is selected, all others are deselected
        assert _selected_types() == [GraphType.LINE]
        assert gui._graph_type is GraphType.LINE

        # Clicking another button switches graph type and updates selection exclusively
        buttons[GraphType.CRI].invoke()
        assert gui._graph_type is GraphType.CRI
        assert _selected_types() == [GraphType.CRI]
        cri_graph = gui._graph

        # Clicking the already-selected button keeps it selected without replacing graph
        buttons[GraphType.CRI].invoke()
        assert gui._graph_type is GraphType.CRI
        assert _selected_types() == [GraphType.CRI]
        assert gui._graph is cri_graph

        # F7 / F8 cycling updates the selected button
        gui.action_switch_graph_type(prev=True)
        assert gui._graph_type is GraphType.CES
        assert _selected_types() == [GraphType.CES]

        gui.action_switch_graph_type(prev=False)
        assert gui._graph_type is GraphType.CRI
        assert _selected_types() == [GraphType.CRI]

        # Unknown graph type raises ValueError
        with pytest.raises(ValueError, match='not known'):
            gui._view.set_active_graph_type('invalid_graph_type')  # type: ignore[arg-type]
    finally:
        gui._on_close()
