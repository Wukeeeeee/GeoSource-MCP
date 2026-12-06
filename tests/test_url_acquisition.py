import copy
import hashlib
import json
from pathlib import Path

import pytest

import url_acquisition as acquisition
from server import fetch_data, inspect_data_url

BASE = "https://data.example.org"
LAYER = BASE + "/arcgis/rest/services/Example/FeatureServer/0"


def collection(ids=(1, 2, 3)):
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "id": number, "properties": {"OBJECTID": number},
         "geometry": {"type": "Point", "coordinates": [113.2, 23.1]}} for number in ids
    ]}


@pytest.fixture
def transport(monkeypatch, request):
    calls = []
    layer = getattr(request, "param", LAYER)
    payloads = {
        BASE + "/data.geojson": collection(),
        BASE + "/page": '<html><title>数据</title><a href="/data.geojson">下载</a>'
                        '<a href="javascript:alert(1)">bad</a><a href="http://127.0.0.1/private.json">bad</a></html>',
        BASE + "/unknown": {"items": [1]},
        BASE + "/file.zip": b"PK\x03\x04example",
        layer: {"name": "Example", "maxRecordCount": 2, "objectIdField": "OBJECTID",
                "geometryType": "esriGeometryPoint", "capabilities": "Map, Query",
                "supportedQueryFormats": "JSON, geoJSON, PBF"},
        layer.rsplit("/", 1)[0]: {"layers": [{"id": 0, "name": "Example"}]},
    }

    def request(url, params=None):
        calls.append((url, copy.deepcopy(params)))
        if url == layer + "/query":
            if params.get("returnCountOnly"):
                value = {"count": 3}
            elif params.get("returnIdsOnly"):
                value = {"objectIds": [3, 1, 2], "objectIdFieldName": "OBJECTID"}
            else:
                value = collection([int(x) for x in params["objectIds"].split(",")])
        else:
            value = payloads[url]
        if isinstance(value, bytes):
            return value, "application/octet-stream", url
        if isinstance(value, str):
            return value.encode("utf-8"), "text/html; charset=utf-8", url
        return json.dumps(value).encode("utf-8"), "application/json", url

    monkeypatch.setattr(acquisition, "_request", request)
    return calls, payloads


def test_inspection_is_summary_only(transport):
    result = json.loads(inspect_data_url(BASE + "/data.geojson"))
    assert result["kind"] == "geojson" and result["status"] == "ready"
    assert result["feature_count"] == 3
    assert "features" not in result and "file_path" not in result


def test_geojson_download_records_subset_and_hash(transport, tmp_path):
    result = json.loads(fetch_data(BASE + "/data.geojson", str(tmp_path), max_features=2))
    assert result["status"] == "success"
    assert result["truncated"] is True
    assert result["source_feature_count"] == 3 and result["feature_count"] == 2
    content = Path(result["file_path"]).read_bytes()
    assert hashlib.sha256(content).hexdigest() == result["sha256"]
    assert json.loads(Path(result["provenance_path"]).read_text("utf-8")) == result
    assert json.loads(content)["features"][0]["geometry"]["coordinates"] == [113.2, 23.1]


def test_html_handoff_never_claims_download_or_browser_execution(transport, tmp_path):
    result = acquisition.fetch_url(BASE + "/page", tmp_path)
    assert result["status"] == "browser_required"
    assert result["candidate_urls"] == [BASE + "/data.geojson"]
    assert result["browser_executed"] is False
    assert result["page_content_is_untrusted"] is True
    assert not list(tmp_path.iterdir())


def test_plain_json_is_not_silently_saved_as_geojson(transport, tmp_path):
    result = acquisition.fetch_url(BASE + "/unknown", tmp_path)
    assert result["status"] == "unsupported" and result["kind"] == "json_api"
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("transport", [LAYER, LAYER.replace("FeatureServer", "MapServer")], indirect=True)
def test_arcgis_service_requires_layer_selection(transport, tmp_path, request):
    layer = next(url for url in transport[1] if url.endswith("/0"))
    result = acquisition.fetch_url(layer.rsplit("/", 1)[0], tmp_path)
    assert result["status"] == "selection_required"
    assert result["layers"][0]["url"] == layer
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("transport", [LAYER, LAYER.replace("FeatureServer", "MapServer")], indirect=True)
def test_arcgis_batches_ids_and_applies_filters(transport, tmp_path):
    layer = next(url for url in transport[1] if url.endswith("/0"))
    result = acquisition.fetch_url(layer, tmp_path, where="POP > 10",
                                   bbox=[113, 22, 114, 24], fields="POP", max_features=3)
    assert result["status"] == "success"
    assert result["feature_count"] == 3 and result["truncated"] is False
    pages = [params for url, params in transport[0] if params and params.get("f") == "geojson"]
    assert [page["objectIds"] for page in pages] == ["1,2", "3"]
    assert all(page["outSR"] == "4326" and page["inSR"] == "4326" for page in pages)
    assert pages[0]["where"] == "POP > 10" and pages[0]["outFields"] == "POP,OBJECTID"


@pytest.mark.parametrize("transport", [LAYER.replace("FeatureServer", "MapServer")], indirect=True)
@pytest.mark.parametrize("missing_capability", ["geometryType", "capabilities", "supportedQueryFormats"])
def test_mapserver_rejects_non_queryable_or_non_geojson_layers(transport, tmp_path, missing_capability):
    calls, fixtures = transport
    layer = LAYER.replace("FeatureServer", "MapServer")
    fixtures[layer].pop(missing_capability)
    assert acquisition.fetch_url(layer, tmp_path)["status"] == "unsupported"
    assert calls == [(layer, {"f": "json"})]
    assert not list(tmp_path.iterdir())


def test_arcgis_limit_is_explicit(transport, tmp_path):
    result = acquisition.fetch_url(LAYER, tmp_path, max_features=1)
    assert result["status"] == "success" and result["truncated"] is True
    assert result["matching_feature_count"] == 3 and result["feature_count"] == 1


def test_missing_arcgis_records_is_failure_not_success(monkeypatch, transport, tmp_path):
    original = acquisition._request
    def missing(url, params=None):
        if params and params.get("f") == "geojson":
            return json.dumps(collection([1])).encode(), "application/json", url
        return original(url, params)
    monkeypatch.setattr(acquisition, "_request", missing)
    result = acquisition.fetch_url(LAYER, tmp_path)
    assert result["status"] == "error"
    assert not list(tmp_path.iterdir())


def test_geojson_filters_are_not_silently_ignored(transport, tmp_path):
    result = acquisition.fetch_url(BASE + "/data.geojson", tmp_path, bbox=[113, 22, 114, 24])
    assert result["status"] == "error"
    assert not list(tmp_path.iterdir())


def test_binary_download_preserves_bytes(transport, tmp_path):
    result = acquisition.fetch_url(BASE + "/file.zip", tmp_path)
    assert result["status"] == "success" and result["format"] == "ZIP"
    assert Path(result["file_path"]).read_bytes() == transport[1][BASE + "/file.zip"]
    assert "signature only" in result["validation"]


def test_empty_geometry_is_preserved_as_unlocated_feature(transport, tmp_path):
    transport[1][BASE + "/data.geojson"]["features"][0]["geometry"]["coordinates"] = []
    result = acquisition.fetch_url(BASE + "/data.geojson", tmp_path)
    assert result["status"] == "success" and result["null_geometry_count"] == 1
    data = json.loads(Path(result["file_path"]).read_text("utf-8"))
    assert data["features"][0]["geometry"] is None
    assert data["features"][0]["properties"]["OBJECTID"] == 1


@pytest.mark.parametrize("url", ["file:///tmp/file", "http://127.0.0.1/a", "http://localhost/a",
                                  "https://user:password@example.org/", BASE + "/a?token=secret"])
def test_invalid_or_credential_urls_fail_before_request(monkeypatch, url):
    def forbidden(*args, **kwargs):
        pytest.fail("URL validation must precede HTTP requests")
    monkeypatch.setattr(acquisition.requests, "get", forbidden)
    assert acquisition.inspect_url(url)["status"] == "error"


def test_http_transport_validates_redirect_and_bounds(monkeypatch):
    class Response:
        def __init__(self, status=200, headers=None):
            self.status_code, self.headers = status, headers or {}
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def raise_for_status(self):
            pass
        def iter_content(self, size):
            yield b"1234"
    monkeypatch.setattr(acquisition.requests, "get", lambda *a, **kw:
                        Response(302, {"Location": "http://127.0.0.1/private"}))
    assert acquisition.inspect_url(BASE + "/redirect")["status"] == "error"
    monkeypatch.setattr(acquisition.requests, "get", lambda *a, **kw: Response())
    monkeypatch.setattr(acquisition, "MAX_BYTES", 3)
    with pytest.raises(ValueError, match="30 MiB"):
        acquisition._request(BASE + "/large")
