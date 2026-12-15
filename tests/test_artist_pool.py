"""Headless unit tests for ArtistPool and ColorAllocator."""

from dataclasses import dataclass

from tobes_ui.artist_pool import ArtistPool, ColorAllocator, PoolSyncResult

# pylint: disable=missing-function-docstring,missing-class-docstring


@dataclass
class _DummyArtist:
    label: str
    removed: bool = False

    def remove(self):
        self.removed = True


def test_color_allocator_stability_slot_reuse_and_reset():
    alloc = ColorAllocator(palette=('#aaa', '#bbb', '#ccc'))
    assert alloc.palette == ('#aaa', '#bbb', '#ccc')

    assert alloc.acquire() == (0, '#aaa')
    assert alloc.acquire() == (1, '#bbb')
    assert alloc.acquire() == (2, '#ccc')
    # Next wraps back to lowest-index minimum count (all at 1 -> slot 0)
    assert alloc.acquire() == (0, '#aaa')

    # Releasing slot 1 brings count 1 -> 0, so next acquire picks slot 1
    alloc.release(1)
    assert alloc.acquire() == (1, '#bbb')

    # Releasing slot 0 twice brings count 2 -> 0, clamping at 0 on extra release
    alloc.release(0)
    alloc.release(0)
    alloc.release(0)
    assert alloc.acquire() == (0, '#aaa')

    # Out-of-range release is a safe no-op; reset restores lowest-index slot 0
    alloc.release(-1)
    alloc.release(99)
    alloc.reset()
    assert alloc.acquire() == (0, '#aaa')


def test_color_allocator_default_and_empty_palette_fallback(monkeypatch):
    default_alloc = ColorAllocator()
    assert len(default_alloc.palette) >= 1

    import matplotlib as mpl  # pylint: disable=import-outside-toplevel
    from cycler import cycler  # pylint: disable=import-outside-toplevel

    monkeypatch.setitem(
        mpl.rcParams,
        'axes.prop_cycle',
        cycler(color=[(0.1, 0.2, 0.3), (0.4, 0.5, 0.6)]),
    )
    tuple_alloc = ColorAllocator()
    assert all(isinstance(c, str) and c.startswith('#') for c in tuple_alloc.palette)
    assert tuple_alloc.acquire() == (0, tuple_alloc.palette[0])

    empty_alloc = ColorAllocator(palette=())
    assert len(empty_alloc.palette) == 10
    assert empty_alloc.acquire() == (0, '#1f77b4')


def test_artist_pool_create_reuse_update_evict_order_and_clear():
    pool = ArtistPool()
    events = []

    def create_fn(key, payload):
        artist = _DummyArtist(f'art:{key}')
        events.append(('create', key, payload))
        return artist, {'tag': payload['tag']}

    def update_data_fn(entry, payload):
        events.append(('data', entry.key, payload['data']))
        entry.meta['data'] = payload['data']

    def update_style_fn(entry, payload):
        events.append(('style', entry.key, payload['style']))
        entry.meta['style'] = payload['style']

    # 1. Create two items (with duplicate key skipped preserving first occurrence)
    res1 = pool.sync(
        [
            ('k1', 'd1', 's1', {'tag': 't1', 'data': 1, 'style': 'bold'}),
            ('k2', 'd2', 's2', {'tag': 't2', 'data': 2, 'style': 'thin'}),
            ('k1', 'd9', 's9', {'tag': 'dup', 'data': 9, 'style': 'dup'}),
        ],
        create_fn=create_fn,
        update_data_fn=update_data_fn,
        update_style_fn=update_style_fn,
    )
    assert res1 == PoolSyncResult(created=('k1', 'k2'))
    assert len(pool) == 2
    assert 'k1' in pool and 'k2' in pool
    assert list(pool.keys()) == ['k1', 'k2']
    assert pool.get('k1').meta == {'tag': 't1', 'data': 1, 'style': 'bold'}
    a1 = pool.get('k1').artist
    a2 = pool.get('k2').artist

    # 2. Unchanged tokens -> no callbacks fired at all
    events.clear()
    res2 = pool.sync(
        [
            ('k1', 'd1', 's1', {'tag': 't1', 'data': 1, 'style': 'bold'}),
            ('k2', 'd2', 's2', {'tag': 't2', 'data': 2, 'style': 'thin'}),
        ],
        create_fn=create_fn,
        update_data_fn=update_data_fn,
        update_style_fn=update_style_fn,
    )
    assert res2 == PoolSyncResult()
    assert not events

    # 3. Style-only update on k1, data-only update on k2, reorder k2 before k1
    res3 = pool.sync(
        [
            ('k2', 'd2_new', 's2', {'tag': 't2', 'data': 22, 'style': 'thin'}),
            ('k1', 'd1', 's1_new', {'tag': 't1', 'data': 1, 'style': 'dashed'}),
        ],
        create_fn=create_fn,
        update_data_fn=update_data_fn,
        update_style_fn=update_style_fn,
    )
    assert res3 == PoolSyncResult(data_updated=('k2',), style_updated=('k1',))
    assert events == [('data', 'k2', 22), ('style', 'k1', 'dashed')]
    assert list(pool.keys()) == ['k2', 'k1']
    assert pool.get('k1').artist is a1
    assert pool.get('k2').artist is a2

    # 4. Evict k1 and add k3
    events.clear()
    res4 = pool.sync(
        [
            ('k2', 'd2_new', 's2', {'tag': 't2', 'data': 22, 'style': 'thin'}),
            ('k3', 'd3', 's3', {'tag': 't3', 'data': 3, 'style': 'solid'}),
        ],
        create_fn=create_fn,
        update_data_fn=update_data_fn,
        update_style_fn=update_style_fn,
    )
    assert res4 == PoolSyncResult(created=('k3',), removed=('k1',))
    assert a1.removed is True
    assert a2.removed is False
    assert 'k1' not in pool
    assert [v.key for v in pool.values()] == ['k2', 'k3']
    assert [k for k, _v in pool.items()] == ['k2', 'k3']

    # 5. Clear with custom remove_fn
    custom_removed = []
    pool.clear(remove_fn=lambda entry: custom_removed.append(entry.key))
    assert custom_removed == ['k2', 'k3']
    assert len(pool) == 0


def test_artist_pool_supports_bare_artist_create_fn():
    pool = ArtistPool()
    bare = _DummyArtist('bare')

    pool.sync(
        [('only', 'd', 's', None)],
        create_fn=lambda _k, _p: bare,
        update_data_fn=lambda _e, _p: None,
        update_style_fn=lambda _e, _p: None,
    )
    entry = pool.get('only')
    assert entry is not None
    assert entry.artist is bare
    assert entry.meta == {}
