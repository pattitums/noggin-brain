from app.plugins.notion import client as notion


def test_notion_build_properties():
    schema = {"Name": {"type": "title"}, "Tags": {"type": "multi_select"}, "Due": {"type": "date"},
              "Done": {"type": "checkbox"}, "Status": {"type": "status"}}
    props = notion.build_properties(schema, {"Name": "Buy milk", "Tags": "home, errands", "Due": "2026-12-05",
                                             "Done": "true", "Status": "Not started", "Unknown": "x"})
    assert props["Name"]["title"][0]["text"]["content"] == "Buy milk"
    assert [o["name"] for o in props["Tags"]["multi_select"]] == ["home", "errands"]
    assert props["Done"] == {"checkbox": True}
    assert "Unknown" not in props


def test_date_range_property():
    props = notion.build_properties({"Covered": {"type": "date"}}, {"Covered": "2026-11-01/2026-11-30"})
    assert props["Covered"] == {"date": {"start": "2026-11-01", "end": "2026-11-30"}}


def test_date_as_shown_in_the_table_round_trips():
    props = notion.build_properties({"Covered": {"type": "date"}}, {"Covered": "2026-11-01 → 2026-11-30"})
    assert props["Covered"] == {"date": {"start": "2026-11-01", "end": "2026-11-30"}}


def test_empty_values_clear_only_on_update():
    schema = {"Name": {"type": "title"}, "Notes": {"type": "rich_text"}, "Due": {"type": "date"},
              "Kind": {"type": "select"}, "Tags": {"type": "multi_select"}, "Amount": {"type": "number"},
              "Status": {"type": "status"}, "Done": {"type": "checkbox"}}
    values = {"Name": "", "Notes": "", "Due": None, "Kind": "", "Tags": [], "Amount": "", "Status": "", "Done": False}
    assert notion.build_properties(schema, values) == {"Done": {"checkbox": False}}
    assert notion.build_properties(schema, values, clear=True) == {
        "Notes": {"rich_text": []}, "Due": {"date": None}, "Kind": {"select": None},
        "Tags": {"multi_select": []}, "Amount": {"number": None}, "Done": {"checkbox": False}}


def test_update_sends_only_named_properties(monkeypatch):
    import asyncio

    ds = {"id": "ds1", "properties": {"Name": {"id": "t", "type": "title"},
                                      "Status": {"id": "s", "type": "status", "status": {"options": [{"name": "Done"}]}}}}
    sent = {}

    async def fake_ds(database):
        return ds

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def patch(self, path, json):
            sent.update(path=path, json=json)
            import httpx
            return httpx.Response(200, json={"id": "p1", "url": "https://notion.so/p1"},
                                  request=httpx.Request("PATCH", "https://api.notion.com/v1" + path))

    monkeypatch.setattr(notion, "data_source", fake_ds)
    monkeypatch.setattr(notion, "_client", lambda: FakeClient())
    page = asyncio.run(notion.update_page("Tasks", "p1", {"Status": "Done"}))
    assert page["id"] == "p1"
    assert sent == {"path": "/pages/p1", "json": {"properties": {"Status": {"status": {"name": "Done"}}}}}


def test_update_with_nothing_to_change_is_refused(monkeypatch):
    import asyncio

    import pytest

    from app.core.errors import ConnectorError

    async def fake_ds(database):
        return {"id": "ds1", "properties": {"Name": {"id": "t", "type": "title"}}}

    monkeypatch.setattr(notion, "data_source", fake_ds)
    with pytest.raises(ConnectorError):
        asyncio.run(notion.update_page("Tasks", "p1", {"Nope": "x"}))


def test_column_order_setting():
    from app.plugins.notion.settings import NotionSettings

    s = NotionSettings(columns="Expenses=Date, Expense ,Amount; Tasks=Due,Name;Broken=")
    assert s.column_map == {"Expenses": ["Date", "Expense", "Amount"], "Tasks": ["Due", "Name"]}
    assert NotionSettings(columns="").column_map == {}


def test_link_search_uses_the_synced_copy():
    import asyncio

    from app.core import db
    from app.plugins.notion import links

    db.upsert_document("notion", "row-1", "Electric bill", "Database: Bills\nAmount: 10", "https://www.notion.so/row1")
    try:
        assert asyncio.run(links.link_search("elec", 5)) == [
            {"title": "Electric bill", "url": "https://www.notion.so/row1", "subtitle": "Bills"}]
    finally:
        db.delete_documents("notion")


def test_property_names_match_any_case_and_unknown_ones_are_refused():
    import pytest
    from app.core.errors import ConnectorError
    schema = {"Name": {"type": "title"}, "Status": {"type": "status"}}
    assert notion.match_names(schema, {"name": "Buy milk", "STATUS": "Done", "Notes": None}) == \
        {"Name": "Buy milk", "Status": "Done"}
    with pytest.raises(ConnectorError, match="no property 'Priority'.*Name, Status"):
        notion.match_names(schema, {"Name": "x", "Priority": "High"})


def test_shared_databases_for_the_setup_guide(monkeypatch):
    import asyncio

    import httpx

    results = [
        {"object": "data_source", "id": "ds1", "title": [{"plain_text": "Expense Tracker"}],
         "parent": {"type": "database_id", "database_id": "aaaa-bbbb"}},
        {"object": "data_source", "id": "ds2", "title": [{"plain_text": "Expense Tracker 2"}],
         "parent": {"type": "database_id", "database_id": "aaaa-bbbb"}},  # a second source of the same database
        {"object": "data_source", "id": "ds3", "title": [{"plain_text": "Books"}],
         "parent": {"type": "database_id", "database_id": "cccc"}},
        {"object": "data_source", "id": "ds4", "title": [], "in_trash": True,
         "parent": {"type": "database_id", "database_id": "dddd"}},
    ]

    def handler(request):
        assert request.url.path == "/v1/search"
        return httpx.Response(200, json={"results": results, "has_more": False})

    monkeypatch.setenv("NOTION_TOKEN", "made-up")
    from app.core import overrides
    overrides.clear_caches()
    real = httpx.AsyncClient
    monkeypatch.setattr(notion.httpx, "AsyncClient", lambda **kw: real(**{**kw, "transport": httpx.MockTransport(handler)}))
    out = asyncio.run(notion.shared_databases())
    assert [(d["name"], d["value"]) for d in out] == [("Books", "cccc"), ("Expense Tracker", "aaaabbbb")]
