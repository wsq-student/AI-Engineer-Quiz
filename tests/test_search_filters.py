import sqlite3

import pytest
from fastapi.testclient import TestClient

from keepstack import search
from keepstack.app import app, require_user
from keepstack.db import SCHEMA


@pytest.fixture
def catalog(monkeypatch):
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    monkeypatch.setattr(search, 'get_conn', lambda: conn)
    conn.execute("INSERT INTO collections (id, uuid, name, created_at) VALUES (1, 'c', 'Campaign', '2025')")
    for tag in ('approved', 'campaign', 'internal'):
        conn.execute('INSERT INTO tags (name) VALUES (?)', (tag,))
    for i, tags in enumerate((('approved', 'campaign'), ('approved', 'campaign', 'internal'),
                              ('approved',), ('approved', 'campaign')), 1):
        conn.execute('''INSERT INTO assets (id, uuid, sha256, filename, title, media_type, storage_key,
                        created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'image', ?, '2025', '2025')''',
                     (i, str(i), str(i), f'{i}.jpg', f'harbor {i}', str(i)))
        conn.execute('INSERT INTO asset_fts (rowid, title) VALUES (?, ?)', (i, f'harbor {i}'))
        for tag in tags:
            conn.execute('INSERT INTO asset_tags (asset_id, tag_id) SELECT ?, id FROM tags WHERE name=?', (i, tag))
        if i != 4:
            conn.execute("INSERT INTO collection_assets (collection_id, asset_id, added_at) VALUES (1, ?, '2025')", (i,))
    yield conn
    conn.close()


def test_combined_filters_and_overlapping_tags(catalog):
    result = search.search(q='harbor', collection_id=1, media_type='image',
                           include_tags=['APPROVED', 'campaign', 'approved'], exclude_tags=['internal'])
    assert result['total'] == 1
    assert [item['uuid'] for item in result['items']] == ['1']
    assert search.search(include_tags=['approved'], exclude_tags=['APPROVED'])['total'] == 0
    assert search.search(q='!!!')['total'] == 0


def test_stable_pagination_with_equal_times_and_keyword(catalog):
    first = search.search(q='harbor', sort='oldest', limit=2, offset=0)
    second = search.search(q='harbor', sort='oldest', limit=2, offset=2)
    assert first['total'] == second['total'] == 4
    assert [x['uuid'] for x in first['items'] + second['items']] == ['1', '2', '3', '4']


def test_api_rejects_invalid_pagination_and_accepts_repeated_tags(monkeypatch):
    from keepstack.app import search as search_module
    calls = []
    monkeypatch.setattr(search_module, 'search', lambda **kwargs: calls.append(kwargs) or {'items': []})
    app.dependency_overrides[require_user] = lambda: {'id': 1}
    try:
        client = TestClient(app)
        assert client.get('/api/assets?limit=0').status_code == 422
        assert client.get('/api/assets?offset=-1').status_code == 422
        assert client.get('/api/assets?include_tags=approved&include_tags=campaign&exclude_tags=internal').status_code == 200
        assert calls[0]['include_tags'] == ['approved', 'campaign']
        assert calls[0]['exclude_tags'] == ['internal']
    finally:
        app.dependency_overrides.pop(require_user, None)
