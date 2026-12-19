"""Tests for UiState, UiStateStore, and PlotGUI UI-state persistence."""

import json

from tobes_ui.ui_state import UI_STATE_SCHEMA_VERSION, UiState, UiStateStore

# pylint: disable=missing-function-docstring,protected-access


def test_ui_state_serialization_and_validation():
    defaults = UiState()
    assert defaults.to_dict() == {
        'version': UI_STATE_SCHEMA_VERSION,
        'history_open': False,
        'capture_options_open': False,
        'graph_options_open': False,
    }
    assert UiState.from_dict(defaults.to_dict()) == defaults

    custom = UiState(
        history_open=True,
        capture_options_open=True,
        graph_options_open=True,
        history_sash=320,
    )
    assert custom.to_dict() == {
        'version': UI_STATE_SCHEMA_VERSION,
        'history_open': True,
        'capture_options_open': True,
        'graph_options_open': True,
        'history_sash': 320,
    }
    assert UiState.from_dict(custom.to_dict()) == custom

    # Non-mapping or invalid field values fall back cleanly per field
    assert UiState.from_dict(None) == defaults
    assert UiState.from_dict([]) == defaults
    assert UiState.from_dict({
        'history_open': 'yes',
        'capture_options_open': True,
        'graph_options_open': 1,
        'history_sash': -10,
    }) == UiState(capture_options_open=True, history_sash=None)
    assert UiState.from_dict({'history_sash': True}).history_sash is None
    assert UiState.from_dict({'history_sash': 0}).history_sash is None
    assert UiState.from_dict({'history_sash': 99999}).history_sash is None


def test_ui_state_store_round_trip_corrupt_and_remove(tmp_path):
    unbacked = UiStateStore()
    assert unbacked.path is None
    assert unbacked.load() == UiState()
    unbacked.save(UiState(history_open=True, history_sash=250))
    assert unbacked.remove() is False

    path = tmp_path / 'cfg' / 'ui_state.json'
    store = UiStateStore(path)
    assert store.load() == UiState()

    state = UiState(history_open=True, graph_options_open=True, history_sash=310)
    store.save(state)
    assert path.exists()
    assert not list(path.parent.glob('*.tmp'))
    assert json.loads(path.read_text(encoding='utf-8'))['version'] == UI_STATE_SCHEMA_VERSION
    assert store.load() == state

    path.write_text('{bad json', encoding='utf-8')
    assert store.load() == UiState()

    path.write_text('[1, 2, 3]', encoding='utf-8')
    assert store.load() == UiState()

    assert store.remove() is True
    assert not path.exists()
    assert store.remove() is False
