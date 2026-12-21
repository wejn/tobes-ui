"""Headless unit tests for ActionSpec, action widgets, dropdowns, and PlotGUI shortcuts."""

from dataclasses import FrozenInstanceError
from importlib import resources
import tkinter as tk
from tkinter import ttk

import pytest

from tobes_ui.icon_dropdown import IconDropdown
from tobes_ui.types import GraphType, RefreshType
from tobes_ui.ui_elements import (
    ActionSpec,
    Button,
    GraphTypeDropdown,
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


def _patch_headless_icon_dropdown(monkeypatch):
    """Patch Tk primitives used by IconDropdown.__init__ so it runs headlessly."""

    class _FakeStyle:
        def __init__(self, _widget):
            pass

        def configure(self, *_args, **_kwargs):
            pass

        def map(self, *_args, **_kwargs):
            pass

    class _FakeDropdownButton:
        def __init__(self, parent, **kwargs):
            self.parent = parent
            self.kwargs = kwargs
            self._states = set()
            self.configured = {}

        def grid(self, **_kwargs):
            pass

        def configure(self, **kwargs):
            self.configured.update(kwargs)

        def update_idletasks(self):
            pass

        def winfo_reqwidth(self):
            return 80

        def state(self, statespec=None):
            if statespec is None:
                return tuple(sorted(self._states))
            for spec in statespec:
                if spec.startswith('!'):
                    self._states.discard(spec[1:])
                else:
                    self._states.add(spec)
            return ()

        def instate(self, statespec):
            for spec in statespec:
                if spec.startswith('!'):
                    if spec[1:] in self._states:
                        return False
                elif spec not in self._states:
                    return False
            return True

    def _fake_frame_init(self, parent, **_kwargs):
        self.parent = parent

    monkeypatch.setattr('tobes_ui.ui_elements._load_icon', lambda _name: None)
    monkeypatch.setattr('tobes_ui.icon_dropdown.ttk.Frame.__init__', _fake_frame_init)
    monkeypatch.setattr(
        'tobes_ui.icon_dropdown.ttk.Frame.grid_rowconfigure', lambda *_a, **_k: None
    )
    monkeypatch.setattr(
        'tobes_ui.icon_dropdown.ttk.Frame.grid_columnconfigure', lambda *_a, **_k: None
    )
    monkeypatch.setattr('tobes_ui.icon_dropdown.ttk.Frame.bind', lambda *_a, **_k: None)
    monkeypatch.setattr('tobes_ui.icon_dropdown.ttk.Style', _FakeStyle)
    monkeypatch.setattr('tobes_ui.icon_dropdown.ttk.Button', _FakeDropdownButton)
    monkeypatch.setattr('tobes_ui.icon_dropdown.ToolTip', lambda *_a, **_k: None)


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
# 2. IconDropdown and GraphTypeDropdown direct bindings and disabled guard
# ---------------------------------------------------------------------------


def test_graph_type_dropdown_direct_bindings_and_disabled_guard(monkeypatch):
    _patch_headless_icon_dropdown(monkeypatch)
    root = _FakeRoot()
    parent = _FakeChildFrame(root)
    selected_types = []

    dropdown = GraphTypeDropdown(
        parent,
        on_change=selected_types.append,
    )

    expected_keys = {
        '<Control-Key-1>',
        '<Control-Key-2>',
        '<Control-Key-3>',
        '<Control-Key-4>',
        '<Control-Key-6>',
        '<Control-Key-7>',
        '<Control-Key-8>',
        '<Control-Key-9>',
        '<F11>',
    }
    assert set(root.bindings) == expected_keys

    # Dispatching a shortcut invokes on_change with the GraphType enum value
    root.fire('<Control-Key-4>')
    assert selected_types == [GraphType.CRI]
    root.fire('<Control-Key-8>')
    assert selected_types == [GraphType.CRI, GraphType.TM30]

    # Suppressed when dropdown is disabled
    dropdown.disabled = True
    root.fire('<F11>')
    assert selected_types == [GraphType.CRI, GraphType.TM30]
    assert dropdown.selected['graph_key'] == GraphType.TM30

    # Re-enabled + shortcut works again, and set_active(suppress_callback=True) skips callback
    dropdown.disabled = False
    root.fire('<F11>')
    assert selected_types == [GraphType.CRI, GraphType.TM30, GraphType.OVERLAY]

    dropdown.set_active(GraphType.CIE1931, suppress_callback=True)
    assert dropdown.selected['graph_key'] == GraphType.CIE1931
    assert selected_types == [GraphType.CRI, GraphType.TM30, GraphType.OVERLAY]

    graph_keys = [entry['graph_key'] for entry in GraphTypeDropdown.GRAPHS]
    tm30_idx = graph_keys.index(GraphType.TM30)
    assert graph_keys[tm30_idx + 1] is GraphType.CES
    ces_entry = GraphTypeDropdown.GRAPHS[tm30_idx + 1]
    assert ces_entry['name'] == 'CES'
    assert ces_entry['tooltip'] == 'CES color chart'
    assert ces_entry['key_shortcuts'] == []
    dropdown.set_active(GraphType.CES, suppress_callback=True)
    assert dropdown.selected['graph_key'] is GraphType.CES

    with pytest.raises(ValueError, match='not known'):
        dropdown.set_active('invalid_graph_type')


def test_icon_dropdown_bind_shortcuts_disabled_guard_and_false(monkeypatch):
    _patch_headless_icon_dropdown(monkeypatch)
    items = [
        {'name': 'One', 'icon': lambda: None, 'key_shortcuts': ['<Control-Key-1>']},
        {'name': 'Two', 'icon': lambda: None, 'key_shortcuts': ['<Control-Key-2>']},
    ]

    # Default mode binds directly on toplevel and honors disabled state
    root = _FakeRoot()
    chosen = []
    dropdown = IconDropdown(root, items, on_change=lambda item: chosen.append(item['name']))
    assert set(root.bindings) == {'<Control-Key-1>', '<Control-Key-2>'}
    root.fire('<Control-Key-2>')
    assert chosen == ['Two']

    dropdown.disabled = True
    root.fire('<Control-Key-1>')
    assert chosen == ['Two']
    assert dropdown.selected['name'] == 'Two'

    # bind_shortcuts=False binds nothing
    root_unbound = _FakeRoot()
    IconDropdown(root_unbound, items, bind_shortcuts=False)
    assert not root_unbound.bindings


# ---------------------------------------------------------------------------
# 3. PlotGUI declarative action specs, unique non-conflicting shortcuts, dispatch
# ---------------------------------------------------------------------------


def _make_action_probe_gui(refresh_type=RefreshType.NONE):
    return make_headless_plot_gui(refresh_type=refresh_type)


def test_plot_gui_action_specs_completeness_icons_and_unique_safe_shortcuts():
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
    assert len(all_specs) == 20

    # Dropdown factory is present in toolbar groups
    assert [
        item[0] for group in toolbar_groups for item in group if isinstance(item, tuple)
    ] == ['graph_type_dropdown']

    # Every referenced icon PNG exists on disk and every spec defines plain tooltip + shortcuts
    icons_dir = resources.files('tobes_ui').joinpath('icons')
    for spec in all_specs:
        assert icons_dir.joinpath(f'{spec.icon}.png').is_file(), f'Missing icon: {spec.icon}.png'
        assert spec.tooltip
        assert '\n(key' not in spec.tooltip
        assert spec.shortcuts

    # Verify the 8 refactored shortcuts and formatted tooltips explicitly
    specs_by_name = {s.name: s for s in all_specs}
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

    # Collect every PlotGUI shortcut (20 buttons + 8 graph types + F7/F8) and assert uniqueness
    all_keys = [
        *(key for spec in all_specs for key in spec.shortcuts),
        *(key for graph in GraphTypeDropdown.GRAPHS for key in graph['key_shortcuts']),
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
    _patch_headless_icon_dropdown(monkeypatch)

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
    monkeypatch.setattr(GraphTypeDropdown, 'grid', lambda *_a, **_kw: None)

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
    _patch_headless_icon_dropdown(monkeypatch)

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
    monkeypatch.setattr(
        GraphTypeDropdown, 'grid', lambda _s, **kw: gridded.append(('dropdown', kw['column']))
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
        ('dropdown', 6),
        ('toggle', 7),
        ('stretch', 8),
        ('button', 9),
        ('button', 10),
    ]
    assert col_configs == [(8, {'weight': 1})]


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

        for entry in GraphTypeDropdown.GRAPHS:
            img = entry['icon']()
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


def test_graph_type_dropdown_tooltips_derived_via_format_shortcut_tooltip():
    assert format_shortcuts(('<Delete>', '<KeyPress-Delete>')) == ['Del']
    for entry, (_name, _icon, tooltip_base, shortcuts, _gt) in zip(
        GraphTypeDropdown.GRAPHS, GraphTypeDropdown._GRAPH_DEFS
    ):
        assert entry['tooltip'] == format_shortcut_tooltip(tooltip_base, shortcuts)
        assert entry['key_shortcuts'] == list(shortcuts)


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
        expected_root.update(
            seq for entry in GraphTypeDropdown.GRAPHS for seq in entry['key_shortcuts']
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
    assert len(pngs) == 29
    for path in pngs:
        with Image.open(path) as img:
            assert img.size == (96, 96), f'{path.name} has size {img.size}'
            assert img.mode == 'RGBA', f'{path.name} has mode {img.mode}'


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

        # Verify Button.reload_icon, ToggleButton.reload_icon, and IconDropdown.reload_icons
        btn = Button(root, 'app_opts', 'App')
        tbtn = ToggleButton(root, 'history', 'Hist')
        dd = GraphTypeDropdown(root)

        monkeypatch.setattr('tobes_ui.ui_elements.icon_pixel_size', lambda _w=None: 48)
        btn.reload_icon()
        tbtn.reload_icon()
        dd.reload_icons()
        assert (btn._image_holder.width(), btn._image_holder.height()) == (48, 48)
        assert (tbtn._image_holder.width(), tbtn._image_holder.height()) == (48, 48)
        assert all((im.width(), im.height()) == (48, 48) for im in dd._images)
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


@pytest.mark.parametrize('theme', ['default', 'aqua'])
def test_icon_dropdown_setup_styles_theme_variants(monkeypatch, theme):
    configured = {}
    mapped = {}
    layouts = {}
    toolbutton_layout = [('Toolbutton.border', {'sticky': 'nswe', 'children': []})]

    class _StyleStub:
        def __init__(self, _widget):
            pass

        def theme_use(self, themename=None):
            assert themename is None
            return theme

        def layout(self, style_name, layoutspec=None):
            if layoutspec is None:
                assert style_name == 'Toolbutton'
                return toolbutton_layout
            layouts[style_name] = layoutspec
            return None

        def lookup(self, style_name, option):
            assert style_name == '.'
            return {
                'background': '#f0f0f0',
                'foreground': '#111111',
                'selectbackground': '#3366cc',
                'selectforeground': '#fefefe',
            }.get(option, '')

        def configure(self, style_name, **kwargs):
            configured[style_name] = kwargs

        def map(self, style_name, **kwargs):
            mapped[style_name] = kwargs

    monkeypatch.setattr('tobes_ui.icon_dropdown.ttk.Style', _StyleStub)
    dropdown = object.__new__(IconDropdown)
    dropdown.winfo_rgb = lambda _color: (0, 0, 0)

    dropdown._setup_styles()

    if theme == 'aqua':
        assert layouts[IconDropdown.STYLE] == toolbutton_layout
        assert configured[IconDropdown.STYLE] == {
            'anchor': 'w',
            'padding': (IconDropdown.AQUA_PAD_X, IconDropdown.AQUA_PAD_Y),
            'width': 0,
        }
        assert layouts[IconDropdown.ROW_STYLE][0][0] == 'Row.IconDropdown.field'
        assert configured[IconDropdown.ROW_STYLE] == {
            'anchor': 'w',
            'padding': (IconDropdown.PAD_X, IconDropdown.PAD_Y),
            'width': 0,
            'fieldbackground': '#f0f0f0',
            'foreground': '#111111',
        }
        assert mapped[IconDropdown.ROW_STYLE] == {
            'fieldbackground': [
                ('active', 'systemSelectedContentBackgroundColor'),
                ('pressed', 'systemSelectedContentBackgroundColor'),
            ],
            'foreground': [
                ('active', 'systemAlternateSelectedControlTextColor'),
                ('pressed', 'systemAlternateSelectedControlTextColor'),
            ],
        }
    else:
        assert not layouts
        assert configured[IconDropdown.STYLE] == {
            'anchor': 'w',
            'padding': (IconDropdown.PAD_X, IconDropdown.PAD_Y),
            'relief': 'flat',
        }
        assert configured[IconDropdown.ROW_STYLE] == {'relief': 'flat'}
        assert mapped[IconDropdown.ROW_STYLE] == {
            'relief': [('pressed', 'flat'), ('!pressed', 'flat')],
        }


def test_icon_dropdown_setup_styles_aqua_highlight_fallback(monkeypatch):
    mapped = {}
    configured = {}

    class _StyleStub:
        def __init__(self, _widget):
            pass

        def theme_use(self, themename=None):
            assert themename is None
            return 'aqua'

        def layout(self, _style_name, layoutspec=None):
            if layoutspec is None:
                return [('Toolbutton.border', {'children': []})]
            return None

        def lookup(self, _style_name, option):
            return {
                'selectbackground': '#224488',
                'selectforeground': '#ffffff',
            }.get(option, '')

        def configure(self, style_name, **kwargs):
            configured[style_name] = kwargs

        def map(self, style_name, **kwargs):
            mapped[style_name] = kwargs

    def _fail_rgb(_color):
        raise tk.TclError('unknown color name')

    monkeypatch.setattr('tobes_ui.icon_dropdown.ttk.Style', _StyleStub)
    dropdown = object.__new__(IconDropdown)
    dropdown.winfo_rgb = _fail_rgb

    dropdown._setup_styles()

    assert configured[IconDropdown.ROW_STYLE]['fieldbackground'] == 'systemWindowBackgroundColor'
    assert configured[IconDropdown.ROW_STYLE]['foreground'] == 'systemLabelColor'
    assert mapped[IconDropdown.ROW_STYLE] == {
        'fieldbackground': [('active', '#224488'), ('pressed', '#224488')],
        'foreground': [('active', '#ffffff'), ('pressed', '#ffffff')],
    }
