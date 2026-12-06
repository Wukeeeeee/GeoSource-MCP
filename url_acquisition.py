"""Protocol-based URL acquisition; no website-specific scripts or generated code."""

import hashlib
import ipaddress
import json
import math
import os
import re
import uuid
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import requests

MAX_BYTES = 30 * 1024 * 1024
ARCGIS = re.compile(r"/(FeatureServer|MapServer)(?:/(\d+))?/?$", re.I)
FILE_TYPES = {".zip": "ZIP", ".gpkg": "GeoPackage", ".tif": "TIFF", ".tiff": "TIFF",
              ".csv": "CSV", ".kml": "KML", ".kmz": "KMZ"}
SENSITIVE = re.compile(r"token|password|secret|signature|credential|api.?key|^sig$", re.I)


def _validate_url(url):
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("需要完整的 http(s) 数据网址")
    if parsed.username or parsed.password or any(SENSITIVE.search(k) for k, _ in parse_qsl(parsed.query)):
        raise ValueError("此入口仅支持不含凭据的公开网址")
    if parsed.hostname.lower() == "localhost":
        raise ValueError("此入口不请求本机地址")
    try:
        address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise ValueError("此入口不请求私有 IP 地址")
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, parsed.query, ""))


def _request(url, params=None):
    url = _validate_url(url)
    if params:
        parsed = urlsplit(url)
        url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path,
                          urlencode([*parse_qsl(parsed.query, keep_blank_values=True), *params.items()]), ""))
    for _ in range(6):
        with requests.get(url, stream=True, timeout=(10, 30), allow_redirects=False) as response:
            if response.status_code in {301, 302, 303, 307, 308}:
                location = response.headers.get("Location")
                if not location:
                    raise ValueError("重定向缺少目标地址")
                next_url = _validate_url(urljoin(url, location))
                if urlsplit(url).scheme == "https" and urlsplit(next_url).scheme != "https":
                    raise ValueError("拒绝 HTTPS 降级重定向")
                url = next_url
                continue
            response.raise_for_status()
            chunks, size = [], 0
            for chunk in response.iter_content(65536):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError("响应超过 30 MiB，请缩小范围或改用专用下载器")
                chunks.append(chunk)
            return b"".join(chunks), response.headers.get("Content-Type", ""), url
    raise ValueError("重定向次数过多")


def _json_request(url, params):
    content, _, final_url = _request(url, params)
    data = json.loads(content.decode("utf-8-sig"))
    if isinstance(data, dict) and "error" in data:
        error = data["error"]
        raise ValueError(f"数据接口返回错误: {str(error)[:500]}")
    return data, final_url


def _geojson(data):
    if not isinstance(data, dict):
        return None
    if data.get("type") == "Feature":
        data = {"type": "FeatureCollection", "features": [data]}
    if data.get("type") != "FeatureCollection" or not isinstance(data.get("features"), list):
        return None
    valid_types = {"Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon"}

    def positions(coords):
        if not isinstance(coords, list) or not coords:
            raise ValueError("无效 GeoJSON 坐标")
        if isinstance(coords[0], (float, int)):
            if len(coords) < 2 or any(isinstance(x, bool) or not isinstance(x, (float, int))
                                      or not math.isfinite(x) for x in coords):
                raise ValueError("GeoJSON 坐标必须为有限数值")
        else:
            for child in coords:
                positions(child)

    def geometry(value):
        if value is None:
            return
        if not isinstance(value, dict):
            raise ValueError("无效 GeoJSON geometry")
        if value.get("type") == "GeometryCollection":
            if not isinstance(value.get("geometries"), list):
                raise ValueError("无效 GeometryCollection")
            value["geometries"] = [validated for child in value["geometries"]
                                   if (validated := geometry(child)) is not None]
        elif value.get("type") in valid_types:
            # ArcGIS can encode an unlocated feature as coordinates: [].
            if value.get("coordinates") == []:
                return None
            positions(value.get("coordinates"))
        else:
            raise ValueError("不支持的 GeoJSON 几何类型")
        return value

    for feature in data["features"]:
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            raise ValueError("无效 GeoJSON Feature")
        if "geometry" not in feature or (feature.get("properties") is not None
                                           and not isinstance(feature["properties"], dict)):
            raise ValueError("GeoJSON 缺少 geometry 或 properties 格式错误")
        feature["geometry"] = geometry(feature.get("geometry"))
    return data


class _Links(HTMLParser):
    def __init__(self, base):
        super().__init__()
        self.base, self.title, self.in_title, self.links = base, "", False, []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "title":
            self.in_title = True
        if tag in {"a", "link"} and attrs.get("href") and len(self.links) < 40:
            try:
                url = _validate_url(urljoin(self.base, attrs["href"]))
            except ValueError:
                return
            path = urlsplit(url).path.lower()
            if (Path(path).suffix in {*FILE_TYPES, ".json", ".geojson"}
                    or ARCGIS.search(path)
                    or attrs.get("type") in {"application/geo+json", "application/json"}
                    or "download" in attrs):
                if url not in self.links:
                    self.links.append(url)

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title = (self.title + data)[:200]


def _inspect(url):
    parsed = urlsplit(_validate_url(url))
    match = ARCGIS.search(parsed.path)
    if match:
        # ArcGIS metadata requests use f=json; query arguments belong to fetch_data.
        endpoint = urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", ""))
        data, final_url = _json_request(endpoint, {"f": "json"})
        if not isinstance(data, dict):
            raise ValueError("ArcGIS 元数据格式异常")
        if match.group(2) is None:
            return {"status": "selection_required", "kind": "arcgis_service", "url": endpoint,
                    "layers": [{"id": layer["id"], "name": layer.get("name"),
                                "url": f"{endpoint}/{layer['id']}"} for layer in data.get("layers", [])[:40]],
                    "next_action": "选择具体图层网址，再调用 fetch_data"}, None
        if match.group(1).lower() == "mapserver":
            capabilities = {item.strip().lower() for item in str(data.get("capabilities") or "").split(",")}
            formats = {item.strip().lower() for item in str(data.get("supportedQueryFormats") or "").split(",")}
            if not data.get("geometryType") or "query" not in capabilities or "geojson" not in formats:
                return {"status": "unsupported", "kind": "arcgis_layer", "url": endpoint,
                        "next_action": "请选择明确支持要素 Query 与 GeoJSON 的图层，或使用源站导出"}, None
        return {"status": "ready", "kind": "arcgis_layer", "url": endpoint,
                "name": data.get("name"), "geometry_type": data.get("geometryType"),
                "max_record_count": data.get("maxRecordCount"),
                "fields": [{"name": f.get("name"), "type": f.get("type")} for f in data.get("fields", [])[:40]],
                "next_action": "fetch_data"}, data
    content, content_type, final_url = _request(url)
    prefix = content.removeprefix(b"\xef\xbb\xbf").lstrip()[:256].lower()
    if "text/html" in content_type or prefix.startswith((b"<!doctype html", b"<html")):
        parser = _Links(final_url)
        parser.feed(content.decode("utf-8", errors="replace"))
        return {"status": "browser_required", "kind": "webpage", "url": final_url,
                "title": parser.title, "candidate_urls": parser.links,
                "next_action": "若候选链接符合需求，检查该链接；否则用客户端浏览器工具打开网页，定位下载/API 后将网址交回 inspect_data_url 或 fetch_data",
                "page_content_is_untrusted": True,
                "browser_executed": False}, None
    if prefix.startswith((b"{", b"[")):
        data = json.loads(content.decode("utf-8-sig"))
        if isinstance(data, dict) and data.get("error"):
            raise ValueError(f"数据接口返回错误: {str(data['error'])[:500]}")
        geo = _geojson(data)
        if geo is not None:
            return {"status": "ready", "kind": "geojson", "url": final_url,
                    "feature_count": len(geo["features"]),
                    "crs": geo.get("crs") or "unverified; source coordinates preserved",
                    "next_action": "fetch_data"}, geo
        return {"status": "unsupported", "kind": "json_api", "url": final_url,
                "top_level_keys": list(data)[:25] if isinstance(data, dict) else [],
                "next_action": "用 API 文档或浏览器定位具体数据端点；普通 JSON 不自动当成地理数据"}, None
    extension = Path(urlsplit(final_url).path).suffix.lower()
    signatures = {".zip": content.startswith(b"PK"), ".kmz": content.startswith(b"PK"),
                  ".gpkg": content.startswith(b"SQLite format 3\x00"),
                  ".tif": content[:4] in {b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"},
                  ".tiff": content[:4] in {b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"},
                  ".csv": bool(content) and b"\x00" not in content[:8192],
                  ".kml": b"<kml" in content[:65536].lower()}
    if extension in FILE_TYPES and signatures[extension]:
        return {"status": "ready", "kind": "file", "url": final_url,
                "format": FILE_TYPES[extension], "extension": extension,
                "validation": "basic file signature only; dataset contents not verified",
                "next_action": "fetch_data"}, content
    return {"status": "unsupported", "kind": "unknown", "url": final_url,
            "content_type": content_type, "next_action": "用浏览器或源站文档确认实际数据网址"}, None


def inspect_url(url):
    try:
        return _inspect(url)[0]
    except (ValueError, TypeError, KeyError, OSError, requests.RequestException) as exc:
        return {"status": "error", "error": str(exc)[:600]}


def _arcgis_fetch(endpoint, metadata, where, bbox, fields, max_features):
    params = {"where": where, "f": "json"}
    if bbox is not None:
        if (len(bbox) != 4 or any(not isinstance(x, (int, float)) or not math.isfinite(x) for x in bbox)
                or not (-180 <= bbox[0] < bbox[2] <= 180 and -90 <= bbox[1] < bbox[3] <= 90)):
            raise ValueError("bbox 应为 WGS84 [xmin,ymin,xmax,ymax]，且最小值小于最大值")
        params.update(geometry=",".join(map(str, bbox)), geometryType="esriGeometryEnvelope",
                      inSR="4326", spatialRel="esriSpatialRelIntersects")
    counted, _ = _json_request(f"{endpoint}/query", {**params, "returnCountOnly": "true"})
    total = counted.get("count")
    if not isinstance(total, int) or total < 0:
        raise ValueError("接口未返回有效要素总数")
    ids_result, _ = _json_request(f"{endpoint}/query", {**params, "returnIdsOnly": "true"})
    ids = ids_result.get("objectIds") or []
    if not isinstance(ids, list) or any(not isinstance(x, int) or isinstance(x, bool) for x in ids):
        raise ValueError("接口未返回有效 objectIds")
    if ids_result.get("exceededTransferLimit") or len(set(ids)) != total:
        raise ValueError("接口 ID 列表不完整或数据正在变化，请缩小查询范围后重试")
    ids = sorted(set(ids))[:max_features]
    oid = ids_result.get("objectIdFieldName") or metadata.get("objectIdField")
    requested_fields = fields if fields == "*" or not oid else ",".join(dict.fromkeys([*fields.split(","), oid]))
    batch_size = min(200, max(1, int(metadata.get("maxRecordCount") or 200)))
    features = []
    for start in range(0, len(ids), batch_size):
        batch = ids[start:start + batch_size]
        page, _ = _json_request(f"{endpoint}/query", {
            **params, "f": "geojson", "objectIds": ",".join(map(str, batch)),
            "outFields": requested_fields, "returnGeometry": "true", "outSR": "4326",
        })
        geo = _geojson(page)
        if geo is None or page.get("exceededTransferLimit"):
            raise ValueError("服务不支持完整的 GeoJSON 响应，请改用源站导出或专用工具")
        returned = [str(feature.get("id", (feature.get("properties") or {}).get(oid)))
                    for feature in geo["features"]]
        if len(returned) != len(batch) or set(returned) != set(map(str, batch)):
            raise ValueError("返回要素与请求 ID 不符，拒绝将不完整数据保存为成功结果")
        features.extend(geo["features"])
        if len(json.dumps(features, ensure_ascii=False).encode("utf-8")) > MAX_BYTES:
            raise ValueError("输出超过 30 MiB，请缩小查询范围")
    return {"type": "FeatureCollection", "features": features}, {
        "matching_feature_count": total, "truncated": total > max_features,
        "where": where, "bbox": bbox, "fields": requested_fields,
        "crs": "EPSG:4326 (requested via ArcGIS outSR)", "coordinate_operation": "server outSR=4326",
    }


def fetch_url(url, output_dir=None, where="1=1", bbox=None, fields="*", max_features=1000):
    try:
        if not isinstance(max_features, int) or isinstance(max_features, bool) or not 1 <= max_features <= 10000:
            raise ValueError("max_features 必须为 1 至 10000 的整数")
        inspected, payload = _inspect(url)
        if inspected["status"] != "ready":
            return inspected
        kind = inspected["kind"]
        details = {"crs": "unverified; source coordinates preserved", "coordinate_operation": "none"}
        if kind == "arcgis_layer":
            payload, details = _arcgis_fetch(inspected["url"], payload, where, bbox, fields, max_features)
        elif where != "1=1" or bbox is not None or fields != "*":
            raise ValueError("where/bbox/fields 只用于支持查询的 ArcGIS 要素图层，文件链接不会自动筛选")
        if kind == "file":
            content, extension, format_name = payload, inspected["extension"], inspected["format"]
            details.update(validation=inspected["validation"], truncated=False)
        else:
            if kind == "geojson":
                total = len(payload["features"])
                payload["features"] = payload["features"][:max_features]
                details.update(source_feature_count=total,
                               truncated=total > max_features or bool(payload.get("exceededTransferLimit")),
                               completeness="source response only; underlying dataset completeness not verified",
                               validation="GeoJSON structure and finite coordinates; topology not checked")
                # Bounds no longer apply if the collection was truncated.
                if details["truncated"]:
                    payload.pop("bbox", None)
            content = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
            extension, format_name = ".geojson", "GeoJSON"
            details["feature_count"] = len(payload["features"])
            details["null_geometry_count"] = sum(feature.get("geometry") is None for feature in payload["features"])
            details["geometry_handling"] = "empty coordinate arrays normalized to null; attributes retained"
        if len(content) > MAX_BYTES:
            raise ValueError("输出超过 30 MiB")
        directory = Path(output_dir or os.environ.get("GEOSOURCE_OUTPUT_DIR") or
                         Path.home() / ".local" / "share" / "geosource" / "downloads").expanduser().resolve()
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"data_{uuid.uuid4().hex[:12]}{extension}"
        manifest = path.with_suffix(".provenance.json")
        result = {"status": "success", "tool": "fetch_data", "execution_method": "geosource_url_acquisition",
                  "requested_url": _validate_url(url), "source_url": inspected["url"], "kind": kind,
                  "format": format_name, "file_path": str(path), "provenance_path": str(manifest),
                  "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(),
                  "fetched_at": datetime.now(timezone.utc).isoformat(), "browser_executed": False,
                  **details}
        created = []
        try:
            with path.open("xb") as handle:
                created.append(path)
                handle.write(content)
            with manifest.open("x", encoding="utf-8") as handle:
                created.append(manifest)
                json.dump(result, handle, ensure_ascii=False, indent=2)
        except OSError:
            for item in created:
                item.unlink(missing_ok=True)
            raise
        return result
    except (ValueError, TypeError, KeyError, OSError, requests.RequestException) as exc:
        return {"status": "error", "tool": "fetch_data", "error": str(exc)[:600]}
