"""Provider contracts, with no real network calls or GIS UI dependencies."""
import copy
import hashlib
import json
from pathlib import Path

import pytest
import requests

import datav_provider as provider
from server import fetch_admin_boundary, mcp


INDEX = [
    {"adcode": 440000, "name": "广东省", "level": "province", "parent": 100000},
    {"adcode": 440100, "name": "广州市", "level": "city", "parent": 440000},
    {"adcode": 440103, "name": "荔湾区", "level": "district", "parent": 440100},
    {"adcode": 320100, "name": "南京市", "level": "city", "parent": 320000},
    {"adcode": 320106, "name": "鼓楼区", "level": "district", "parent": 320100},
    {"adcode": 350100, "name": "福州市", "level": "city", "parent": 350000},
    {"adcode": 350102, "name": "鼓楼区", "level": "district", "parent": 350100},
]
RING = [[113.2, 23.1], [113.3, 23.1], [113.3, 23.2], [113.2, 23.1]]


def collection(code=440100, parent=440000):
    return {"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"adcode": code, "parent": {"adcode": parent},
                                            "center": [113.2, 23.1]},
        "geometry": {"type": "Polygon", "coordinates": [copy.deepcopy(RING)]},
    }]}


@pytest.fixture
def responses(monkeypatch):
    calls = []
    payloads = {provider.INDEX_URL: INDEX, f"{provider.BASE_URL}/440100.json": collection(),
                f"{provider.BASE_URL}/440100_full.json": collection(440103, 440100)}

    def get(url):
        calls.append(url)
        return copy.deepcopy(payloads[url])

    monkeypatch.setattr(provider, "_get_json", get)
    return calls, payloads


@pytest.mark.parametrize("query,code", [("广州市", "440100"), ("广州", "440100"),
                                        ("广东省广州市荔湾区", "440103"), ("南京鼓楼", "320106"),
                                        ("440100", "440100")])
def test_resolve_exact_or_qualified(query, code, responses):
    result = provider.resolve_region(query)
    assert result["status"] == "resolved"
    assert result["region"]["adcode"] == code


@pytest.mark.parametrize("query,status", [("鼓楼区", "ambiguous"), ("不存在的区域", "not_found")])
def test_no_silent_region_substitution(query, status, responses, tmp_path):
    result = provider.fetch_boundary(query, tmp_path)
    assert result["status"] == status
    assert responses[0] == [provider.INDEX_URL]
    assert not list(tmp_path.iterdir())


def test_download_returns_verifiable_provenance_not_geometry(responses, tmp_path):
    result = json.loads(fetch_admin_boundary("广州", str(tmp_path)))
    assert result["status"] == "success"
    assert result["execution_method"] == "geosource_mcp_provider"
    assert "features" not in result
    content = Path(result["file_path"]).read_bytes()
    assert hashlib.sha256(content).hexdigest() == result["sha256"]
    assert json.loads(Path(result["provenance_path"]).read_text("utf-8")) == result
    feature = json.loads(content)["features"][0]
    assert feature["geometry"]["coordinates"][0][0] != RING[0]
    assert feature["properties"]["center"] != [113.2, 23.1]
    assert "approximate" in result["coordinate_operation"]
    second = provider.fetch_boundary("440100", tmp_path)
    assert second["file_path"] != result["file_path"]
    assert Path(result["file_path"]).read_bytes() == content


def test_subdivisions_and_preserving_source_coordinates(responses, tmp_path):
    result = provider.fetch_boundary("广州", tmp_path, True, "source")
    assert result["status"] == "success"
    assert result["source_url"].endswith("440100_full.json")
    assert result["crs"] == "GCJ-02"
    data = json.loads(Path(result["file_path"]).read_text("utf-8"))
    assert data["features"][0]["geometry"]["coordinates"][0] == RING


@pytest.mark.parametrize("bad", ["wrong_region", "empty", "open_ring", "nan", "null_geometry"])
def test_rejects_bad_data_without_writing(bad, responses, tmp_path):
    payload = responses[1][f"{provider.BASE_URL}/440100.json"]
    feature = payload["features"][0]
    if bad == "wrong_region":
        feature["properties"]["adcode"] = 440000
    elif bad == "empty":
        payload["features"] = []
    elif bad == "open_ring":
        feature["geometry"]["coordinates"][0][-1] = [114, 24]
    elif bad == "nan":
        feature["geometry"]["coordinates"][0][1][0] = float("nan")
    else:
        feature["geometry"] = None
    assert provider.fetch_boundary("广州", tmp_path)["status"] == "error"
    assert not list(tmp_path.iterdir())


def test_network_failure_is_explicit(monkeypatch, tmp_path):
    def fail(url):
        raise requests.Timeout("simulated timeout")
    monkeypatch.setattr(provider, "_get_json", fail)
    assert provider.fetch_boundary("广州", tmp_path)["status"] == "error"
    assert not list(tmp_path.iterdir())


def test_subdivisions_cannot_silently_return_parent(responses, tmp_path):
    responses[1][f"{provider.BASE_URL}/440100_full.json"] = collection()
    assert provider.fetch_boundary("广州", tmp_path, True)["status"] == "error"
    assert not list(tmp_path.iterdir())


def test_json_transport_decodes_utf8_and_rejects_large_response(monkeypatch):
    class Response:
        status_code = 200
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def iter_content(self, size):
            yield json.dumps(INDEX, ensure_ascii=False).encode("utf-8")
    monkeypatch.setattr(requests, "get", lambda *a, **kw: Response())
    assert provider._get_json(provider.INDEX_URL)[0]["name"] == "广东省"
    monkeypatch.setattr(provider, "MAX_BYTES", 2)
    with pytest.raises(ValueError, match="30 MiB"):
        provider._get_json(provider.INDEX_URL)


def test_tools_registered_with_write_annotations():
    import asyncio
    tools = {tool.name: tool for tool in asyncio.run(mcp.list_tools())}
    assert tools["resolve_admin_region"].annotations.readOnlyHint is True
    assert tools["fetch_admin_boundary"].annotations.readOnlyHint is False
