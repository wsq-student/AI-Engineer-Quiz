import csv
import io
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from keepstack import search
from keepstack.app import app, require_user
from keepstack.db import SCHEMA


@pytest.fixture
def catalog(monkeypatch):
    conn = sqlite3.connect(':memory:', check_same_thread=False)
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


def test_keyword_uses_requested_time_order_and_excludes_inactive(catalog):
    catalog.execute("UPDATE assets SET created_at='2023' WHERE id=2")
    catalog.execute("UPDATE assets SET created_at='2027' WHERE id=3")
    catalog.execute("UPDATE assets SET status='deleted' WHERE id=4")
    oldest = search.search(q='harbor', sort='oldest')
    newest = search.search(q='harbor', sort='newest')
    assert [a['uuid'] for a in oldest['items']] == ['2', '1', '3']
    assert [a['uuid'] for a in newest['items']] == ['3', '1', '2']
    assert [a['uuid'] for a, _ in search.export_rows(q='harbor', sort='newest')] == ['3', '1', '2']


def test_export_includes_results_beyond_maximum_list_page(catalog):
    for i in range(5, 211):
        catalog.execute('''INSERT INTO assets (id, uuid, sha256, filename, title, media_type, storage_key,
                        created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'image', ?, '2025', '2025')''',
                        (i, str(i), str(i), f'{i}.jpg', f'harbor {i}', str(i)))
    first = search.search(sort='oldest', limit=200, offset=0)
    second = search.search(sort='oldest', limit=200, offset=200)
    exported = search.export_rows(sort='oldest')
    assert first['total'] == 210 and len(first['items']) == 200 and len(second['items']) == 10
    assert [asset['uuid'] for asset, _ in exported] == [a['uuid'] for a in first['items'] + second['items']]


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


def test_csv_export_matches_all_pages_and_preserves_special_fields(catalog):
    catalog.execute('UPDATE assets SET title=?, description=? WHERE id=1',
                    ('中文, "标题"', '第一行\n第二行, "引用"'))
    catalog.execute('INSERT INTO tags (name) VALUES (?)', ('中文,标签',))
    catalog.execute('INSERT INTO asset_tags (asset_id, tag_id) SELECT 1, id FROM tags WHERE name=?', ('中文,标签',))
    app.dependency_overrides[require_user] = lambda: {'id': 1}
    try:
        client = TestClient(app)
        params = [('include_tags', 'approved'), ('exclude_tags', 'internal'), ('sort', 'oldest')]
        page1 = client.get('/api/assets', params=params + [('limit', 1), ('offset', 0)]).json()
        page2 = client.get('/api/assets', params=params + [('limit', 1), ('offset', 1)]).json()
        page3 = client.get('/api/assets', params=params + [('limit', 1), ('offset', 2)]).json()
        response = client.get('/api/assets/export.csv', params=params)
        assert response.status_code == 200
        assert response.content.startswith(b'\xef\xbb\xbf')
        rows = list(csv.DictReader(io.StringIO(response.content.decode('utf-8-sig'), newline='')))
        assert [r['uuid'] for r in rows] == [p['items'][0]['uuid'] for p in (page1, page2, page3)]
        assert rows[0]['title'] == '中文, "标题"'
        assert rows[0]['description'] == '第一行\n第二行, "引用"'
        assert '中文,标签' in json.loads(rows[0]['tags'])
        empty = client.get('/api/assets/export.csv', params={'include_tags': 'absent'})
        assert list(csv.reader(io.StringIO(empty.content.decode('utf-8-sig')))) == [
            ['uuid', 'title', 'description', 'filename', 'media_type', 'tags', 'created_at']]
    finally:
        app.dependency_overrides.pop(require_user, None)


def test_csv_export_requires_login():
    assert TestClient(app).get('/api/assets/export.csv').status_code == 401


def test_edits_update_search_and_export(catalog, monkeypatch):
    import importlib
    from keepstack import audit, db, ingest
    app_module = importlib.import_module('keepstack.app')
    original_require_user = app_module.require_user
    user = {'id': None, 'username': 'test-admin', 'role': 'admin'}
    for module in (app_module, db, ingest, audit):
        monkeypatch.setattr(module, 'get_conn', lambda: catalog)
    monkeypatch.setattr(app_module, 'require_user', lambda request: user)
    app.dependency_overrides[original_require_user] = lambda: user
    try:
        client = TestClient(app)
        updated = client.patch('/api/assets/1', json={'title': 'Newtitle', 'description': 'Newdescription'})
        assert updated.status_code == 200, updated.text
        assert client.post('/api/assets/1/tags', json={'name': 'Newtag'}).status_code == 200
        for keyword in ('newtitle', 'newdescription', 'newtag'):
            result = client.get('/api/assets', params={'q': keyword}).json()
            assert [item['uuid'] for item in result['items']] == ['1']
        response = client.get('/api/assets/export.csv', params={'include_tags': 'newtag'})
        rows = list(csv.DictReader(io.StringIO(response.content.decode('utf-8-sig'))))
        assert len(rows) == 1 and rows[0]['title'] == 'Newtitle'
        assert rows[0]['description'] == 'Newdescription' and 'newtag' in json.loads(rows[0]['tags'])
        assert client.delete('/api/assets/1/tags/newtag').status_code == 200
        assert client.get('/api/assets', params={'q': 'newtag'}).json()['total'] == 0
        assert client.get('/api/assets', params={'include_tags': 'newtag'}).json()['total'] == 0
        assert len(list(csv.DictReader(io.StringIO(client.get('/api/assets/export.csv',
            params={'include_tags': 'newtag'}).content.decode('utf-8-sig'))))) == 0
    finally:
        app.dependency_overrides.pop(original_require_user, None)
