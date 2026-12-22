"""Outils MCP, avec un faux Leboncoin a la place du reseau."""

import json
from pathlib import Path

import lbc
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from leboncoin_mcp import __version__, server
from leboncoin_mcp.leboncoin import LeboncoinError

from .conftest import make_raw_ad

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


class FakeContext:
    def __init__(self):
        self.progress = []

    async def report_progress(self, progress, total=None, message=None):
        self.progress.append((progress, total))


def fake_page(ids, max_pages=10):
    raw = {"total": 1234, "total_private": 1000, "total_pro": 234, "max_pages": max_pages}
    search = lbc.Search._build(raw | {"ads": [make_raw_ad(ad_id=i) for i in ids]}, client=None)
    return search


async def test_tools_are_listed_with_lbc_choices():
    tools = {tool.name: tool for tool in await server.mcp.list_tools()}
    assert set(tools) == {"search_ads", "get_ad", "get_seller", "list_filters", "check_watch", "delete_watch"}
    schema = tools["search_ads"].input_schema
    assert "ELECTRONIQUE_CONSOLES" in str(schema["properties"]["category"])
    assert "ctx" not in schema["properties"]


async def test_search_walks_pages_dedups_and_stops_at_last_page(monkeypatch):
    pages = {1: fake_page([1, 2], max_pages=2), 2: fake_page([2, 3], max_pages=2)}
    calls = []

    def search_page(prepared, limit, page):
        calls.append(page)
        return pages[page]

    monkeypatch.setattr(server.gateway, "search_page", search_page)
    ctx = FakeContext()
    result = await server.search_ads(ctx, query="switch", departments=["69"], limit=2, pages=5)

    assert calls == [1, 2]
    assert [ad["id"] for ad in result["ads"]] == [1, 2, 3]
    assert result["next_page"] is None
    assert result["total"] == 1234
    assert ctx.progress == [(1, 5), (2, 5)]


async def test_search_keeps_what_it_has_when_blocked_midway(monkeypatch):
    def search_page(prepared, limit, page):
        if page == 2:
            raise LeboncoinError("bloque")
        return fake_page([page * 10, page * 10 + 1])

    monkeypatch.setattr(server.gateway, "search_page", search_page)
    result = await server.search_ads(FakeContext(), query="switch", limit=2, pages=3)

    assert result["returned"] == 2
    assert result["next_page"] == 2
    assert "bloque" in result["notes"][0]


async def test_search_fails_cleanly_when_first_page_is_blocked(monkeypatch):
    def search_page(prepared, limit, page):
        raise LeboncoinError("bloque")

    monkeypatch.setattr(server.gateway, "search_page", search_page)
    with pytest.raises(ToolError, match="bloque"):
        await server.search_ads(FakeContext(), query="switch")


async def test_large_inline_request_is_redirected_to_export():
    with pytest.raises(ToolError, match="export_format"):
        await server.search_ads(FakeContext(), query="switch", limit=35, pages=10)


async def test_page_size_is_capped_at_the_real_one():
    """lbc calcule offset = limit * (page - 1) : un limit superieur a la taille
    de page reelle fait sauter des annonces d'une page a l'autre."""
    tools = {tool.name: tool for tool in await server.mcp.list_tools()}
    limit = tools["search_ads"].input_schema["properties"]["limit"]
    assert limit["maximum"] == server.MAX_PAGE_SIZE == 35


async def test_short_page_is_reported(monkeypatch):
    """Si l'API renvoie moins que demande sans etre a la derniere page, la
    taille de page reelle est plus petite : on le dit au lieu de le taire."""
    monkeypatch.setattr(
        server.gateway,
        "search_page",
        lambda prepared, limit, page: fake_page(range(page * 100, page * 100 + 20), max_pages=10),
    )
    result = await server.search_ads(FakeContext(), query="switch", limit=35, pages=2)

    assert any("taille de page reelle" in note for note in result["notes"])


async def test_export_returns_file_and_sample(monkeypatch, tmp_path):
    monkeypatch.setenv("LBC_EXPORT_DIR", str(tmp_path))
    monkeypatch.setattr(
        server.gateway, "search_page", lambda prepared, limit, page: fake_page(range(page * 100, page * 100 + limit))
    )
    result = await server.search_ads(
        FakeContext(), query="switch", limit=35, pages=10, export_format="csv"
    )
    assert result["returned"] == 350
    assert len(result["sample"]) == 5
    assert "ads" not in result
    assert result["export_file"].startswith(str(tmp_path))


async def test_list_filters_reports_range_and_enum_keys(monkeypatch):
    monkeypatch.setattr(
        server.gateway, "search_page", lambda prepared, limit, page: fake_page([1, 2], max_pages=1)
    )
    result = await server.list_filters("ELECTRONIQUE_CONSOLES")

    assert result["category"] == "ELECTRONIQUE_CONSOLES"
    assert result["filters"]["condition"]["type"] == "enum"
    assert "profile_picture_url" not in result["filters"]


async def test_list_filters_is_cached(monkeypatch):
    server._filters_cache.clear()
    calls = []

    def search_page(prepared, limit, page):
        calls.append(page)
        return fake_page([1], max_pages=1)

    monkeypatch.setattr(server.gateway, "search_page", search_page)
    await server.list_filters("ELECTRONIQUE_CONSOLES")
    avant = len(calls)
    await server.list_filters("electronique_consoles")   # meme cle, casse differente
    assert len(calls) == avant


async def test_watch_is_created_then_reports_only_new_ads(monkeypatch, tmp_path):
    monkeypatch.setenv("LBC_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(
        server.gateway, "search_page", lambda prepared, limit, page: fake_page([1, 2], max_pages=1)
    )
    created = await server.search_ads(
        FakeContext(), query="switch", sort="newest", watch_as="switch"
    )
    assert created["watch"]["known_ads"] == 2

    # Rien de neuf : les deux annonces sont deja connues.
    assert (await server.check_watch("switch"))["new_count"] == 0

    # Une troisieme annonce, publiee plus tard, doit remonter.
    recente = lbc.Search._build(
        {"max_pages": 1, "ads": [make_raw_ad(ad_id=3, first_publication_date="2026-09-05 10:00:00")]},
        client=None,
    )
    monkeypatch.setattr(server.gateway, "search_page", lambda prepared, limit, page: recente)
    checked = await server.check_watch("switch")
    assert checked["new_count"] == 1
    assert checked["new"][0]["id"] == 3


async def test_check_watch_without_a_name_lists_the_watches(monkeypatch, tmp_path):
    monkeypatch.setenv("LBC_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(
        server.gateway, "search_page", lambda prepared, limit, page: fake_page([1], max_pages=1)
    )
    await server.search_ads(FakeContext(), query="velo", sort="newest", watch_as="velo")

    listed = await server.check_watch()
    assert [w["name"] for w in listed["watches"]] == ["velo"]


async def test_unknown_watch_is_a_clean_error(monkeypatch, tmp_path):
    monkeypatch.setenv("LBC_STATE_DIR", str(tmp_path))
    with pytest.raises(ToolError, match="inconnu"):
        await server.check_watch("jamais-cree")


async def test_annotations_match_what_each_tool_really_does():
    """search_ads et check_watch ecrivent, delete_watch efface : les annoncer
    en lecture seule tromperait le client. Les lectures pures, elles, sont idempotentes."""
    tools = {tool.name: tool for tool in await server.mcp.list_tools()}
    for name in ("search_ads", "check_watch"):
        assert tools[name].annotations.read_only_hint is False
        assert tools[name].annotations.destructive_hint is False
    assert tools["delete_watch"].annotations.read_only_hint is False
    assert tools["delete_watch"].annotations.destructive_hint is True
    for name in ("get_ad", "get_seller", "list_filters"):
        assert tools[name].annotations.read_only_hint is True
        assert tools[name].annotations.idempotent_hint is True


async def test_every_parameter_is_described():
    tools = await server.mcp.list_tools()
    for tool in tools:
        for name, prop in tool.input_schema["properties"].items():
            assert prop.get("description"), f"{tool.name}.{name} sans description"


@pytest.fixture
def state(monkeypatch, tmp_path):
    monkeypatch.setenv("LBC_STATE_DIR", str(tmp_path))


def dated_page(ads, max_pages=10):
    """Page d'annonces donnees par (id, date de publication)."""
    raw = [make_raw_ad(ad_id=i, first_publication_date=date) for i, date in ads]
    return lbc.Search._build({"max_pages": max_pages, "ads": raw}, client=None)


async def test_delete_watch_removes_only_that_watch(monkeypatch, state):
    monkeypatch.setattr(server.gateway, "search_page", lambda prepared, limit, page: fake_page([1]))
    for name in ("velo", "switch"):
        await server.search_ads(FakeContext(), query=name, sort="newest", watch_as=name)

    def no_network(*args):
        raise AssertionError("delete_watch ne doit pas contacter Leboncoin")

    monkeypatch.setattr(server.gateway, "search_page", no_network)
    assert await server.delete_watch("switch") == {"deleted": "switch", "remaining": ["velo"]}
    with pytest.raises(ToolError, match="velo"):
        await server.delete_watch("switch")


@pytest.mark.parametrize("name", ["velo", "  "])
async def test_a_refused_watch_name_costs_no_request(monkeypatch, state, name):
    calls = []

    def search_page(prepared, limit, page):
        calls.append(page)
        return fake_page([1])

    monkeypatch.setattr(server.gateway, "search_page", search_page)
    await server.search_ads(FakeContext(), query="velo", sort="newest", watch_as="velo")
    calls.clear()
    with pytest.raises(ToolError):
        await server.search_ads(FakeContext(), query="autre", watch_as=name)
    assert calls == []


async def test_a_bumped_ad_does_not_hide_new_ones_on_the_next_page(monkeypatch, state):
    """Une annonce connue, remontee en tete, arretait la veille a la page 1 : les
    nouveautes de la page 2 etaient ensuite perdues pour de bon."""
    monkeypatch.setattr(server.gateway, "search_page", lambda prepared, limit, page: fake_page([1]))
    await server.search_ads(FakeContext(), query="velo", sort="newest", watch_as="velo")

    pages = {
        1: dated_page([(1, "2026-09-01 10:00:00"), (2, "2026-09-05 10:00:00")]),
        2: dated_page([(3, "2026-09-04 10:00:00")]),
        3: dated_page([(1, "2026-09-01 10:00:00")]),
    }
    monkeypatch.setattr(server.gateway, "search_page", lambda prepared, limit, page: pages[page])
    checked = await server.check_watch(" velo ")
    assert [ad["id"] for ad in checked["new"]] == [2, 3]
    assert "notes" not in checked


async def test_check_watch_says_when_it_could_not_read_everything(monkeypatch, state):
    monkeypatch.setattr(server.gateway, "search_page", lambda prepared, limit, page: fake_page([1]))
    await server.search_ads(FakeContext(), query="velo", sort="newest", watch_as="velo")

    def endless(prepared, limit, page):
        return dated_page([(page * 100 + i, "2026-09-05 10:00:00") for i in range(limit)], 90)

    monkeypatch.setattr(server.gateway, "search_page", endless)
    checked = await server.check_watch("velo")
    assert checked["new_count"] == server.MAX_PAGE_SIZE * server.WATCH_MAX_PAGES
    assert "manquees" in checked["notes"][0]


async def test_a_watch_made_from_a_url_is_read_newest_first(monkeypatch, state):
    urls = []

    def search_page(prepared, limit, page):
        urls.append(prepared.kwargs["url"])
        return fake_page([1], max_pages=1)

    monkeypatch.setattr(server.gateway, "search_page", search_page)
    url = "https://www.leboncoin.fr/recherche?text=velo&sort=price&order=asc"
    await server.search_ads(FakeContext(), url=url, watch_as="velo")
    await server.check_watch("velo")
    assert "sort=price" in urls[0]
    assert all("sort=time&order=desc" in later for later in urls[1:])


async def test_an_unwritable_export_folder_is_a_clean_error(monkeypatch, tmp_path):
    (tmp_path / "fichier").write_text("")
    monkeypatch.setenv("LBC_EXPORT_DIR", str(tmp_path / "fichier" / "export"))
    monkeypatch.setattr(server.gateway, "search_page", lambda prepared, limit, page: fake_page([1]))
    with pytest.raises(ToolError, match="fichier impossible"):
        await server.search_ads(FakeContext(), query="velo", export_format="csv")


def test_the_server_announces_its_version():
    """Le client doit voir la version du paquet, pas une chaine vide."""
    assert server.mcp.version == __version__


def test_registry_file_matches_the_package():
    """Le registre MCP verifie que le README contient exactement ce nom, casse comprise."""
    root = Path(__file__).parent.parent
    if not (root / "server.json").exists():
        pytest.skip("server.json absent (image Docker)")
    manifest = json.loads((root / "server.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "io.github.BPiroga/leboncoin-mcp"
    assert f"mcp-name: {manifest['name']} " in (root / "README.md").read_text(encoding="utf-8")
    assert manifest["version"] == manifest["packages"][0]["version"] == __version__
    assert len(manifest["description"]) <= 100
