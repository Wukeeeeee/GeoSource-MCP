"""DataV downloads, independent of GISWTB UI state.

GCJ conversion adapted from GIS-WORKTABLE geo_coords.py.
Copyright (c) 2026 Wukeeeeee, MIT (see LICENSE).
"""

import hashlib
import json
import math
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests

BASE_URL = "https://geo.datav.aliyun.com/areas_v3/bound"
INDEX_URL = f"{BASE_URL}/all.json"
CRS_REFERENCE = "https://help.aliyun.com/zh/datav/datav-7-0/user-guide/map-data-format-1"
MAX_BYTES = 30 * 1024 * 1024


def _get_json(url):
    # Fixed provider URLs only; no arbitrary URL fetching or redirects.
    with requests.get(url, timeout=(10, 30), stream=True, allow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError(f"DataV HTTP {response.status_code}: {url}")
        chunks, size = [], 0
        for chunk in response.iter_content(65536):
            size += len(chunk)
            if size > MAX_BYTES:
                raise ValueError("DataV response exceeds 30 MiB")
            chunks.append(chunk)
    # Decode bytes explicitly: DataV's JSON content type may imply the wrong encoding.
    return json.loads(b"".join(chunks).decode("utf-8-sig"))


def _short_name(name):
    return re.sub(r"(特别行政区|维吾尔自治区|壮族自治区|回族自治区|自治区|自治州|省|市|区|县)$", "", name)


def _resolve(region):
    query = str(region).strip()
    if not query or len(query) > 100:
        raise ValueError("请输入行政区名称或六位行政区代码")
    rows = _get_json(INDEX_URL)
    if not isinstance(rows, list) or not rows:
        raise ValueError("DataV 行政区索引格式异常")
    if any(not isinstance(row, dict) or "adcode" not in row or
           not isinstance(row.get("name"), str) for row in rows):
        raise ValueError("DataV 行政区索引条目异常")
    by_code = {str(row["adcode"]): row for row in rows}
    exact, aliases = [], []
    for row in rows:
        parts, current, seen = [], row, set()
        while current and str(current["adcode"]) not in seen:
            seen.add(str(current["adcode"]))
            if current.get("level") != "country":
                parts.insert(0, current["name"])
            current = by_code.get(str(current.get("parent")))
        label = "".join(parts) or row["name"]
        candidate = {"name": row["name"], "adcode": str(row["adcode"]),
                     "label": label, "level": row.get("level"), "parent": row.get("parent")}
        names = {row["name"], label}
        names.update("".join(parts[i:]) for i in range(len(parts)))
        if query == candidate["adcode"] or query in names:
            exact.append(candidate)
        elif query in {_short_name(row["name"]), *(
            "".join(_short_name(p) for p in parts[i:]) for i in range(len(parts))
        )}:
            aliases.append(candidate)
    matches = exact or aliases
    status = "resolved" if len(matches) == 1 else "ambiguous" if matches else "not_found"
    result = {"status": status, "requested_region": query, "provider": "DataV",
              "index_url": INDEX_URL, "candidate_count": len(matches), "candidates": matches[:20]}
    if status == "resolved":
        result["region"] = matches[0]
    else:
        result["message"] = "请提供完整地名或行政区代码；不会自动换成其他地区。"
    return result


def resolve_region(region):
    try:
        return _resolve(region)
    except (ValueError, KeyError, TypeError, requests.RequestException) as exc:
        return {"status": "error", "error": str(exc), "provider": "DataV"}


def _gcj_to_wgs(lng, lat):
    if not (72.004 <= lng <= 137.8347 and 0.8293 <= lat <= 55.8271):
        return lng, lat

    def forward(x, y):
        dx, dy = x - 105, y - 35
        a = -100 + 2 * dx + 3 * dy + .2 * dy * dy + .1 * dx * dy + .2 * math.sqrt(abs(dx))
        b = 300 + dx + 2 * dy + .1 * dx * dx + .1 * dx * dy + .1 * math.sqrt(abs(dx))
        wave = (20 * math.sin(6 * dx * math.pi) + 20 * math.sin(2 * dx * math.pi)) * 2 / 3
        a += wave + (20 * math.sin(dy * math.pi) + 40 * math.sin(dy / 3 * math.pi)) * 2 / 3
        a += (160 * math.sin(dy / 12 * math.pi) + 320 * math.sin(dy * math.pi / 30)) * 2 / 3
        b += wave + (20 * math.sin(dx * math.pi) + 40 * math.sin(dx / 3 * math.pi)) * 2 / 3
        b += (150 * math.sin(dx / 12 * math.pi) + 300 * math.sin(dx / 30 * math.pi)) * 2 / 3
        radians = y / 180 * math.pi
        magic = 1 - .00669342162296594323 * math.sin(radians) ** 2
        a = a * 180 / ((6378245 * (1 - .00669342162296594323)) / (magic * math.sqrt(magic)) * math.pi)
        b = b * 180 / (6378245 / math.sqrt(magic) * math.cos(radians) * math.pi)
        return x + b, y + a

    x, y = lng, lat
    for _ in range(5):
        gx, gy = forward(x, y)
        x, y = x - (gx - lng), y - (gy - lat)
    return x, y


def _coordinates(coords, convert):
    if not isinstance(coords, list) or not coords:
        raise ValueError("边界存在空或无效坐标")
    if isinstance(coords[0], (int, float)):
        if len(coords) < 2 or any(isinstance(v, bool) or not isinstance(v, (int, float))
                                  or not math.isfinite(v) for v in coords):
            raise ValueError("边界坐标必须为有限数值")
        if not (-180 <= coords[0] <= 180 and -90 <= coords[1] <= 90):
            raise ValueError("边界经纬度超出范围")
        return list(_gcj_to_wgs(*coords[:2])) + coords[2:] if convert else coords
    return [_coordinates(c, convert) for c in coords]


def fetch_boundary(region, output_dir=None, include_children=False, target_crs="WGS84"):
    """Fetch an exact region; never substitute its parent or return GeoJSON in tool text."""
    try:
        if target_crs not in {"WGS84", "source"}:
            raise ValueError("target_crs 只支持 WGS84 或 source")
        resolved = _resolve(region)
        if resolved["status"] != "resolved":
            return resolved
        selected = resolved["region"]
        suffix = "_full" if include_children else ""
        url = f"{BASE_URL}/{selected['adcode']}{suffix}.json"
        data = _get_json(url)
        if not isinstance(data, dict) or data.get("type") != "FeatureCollection" or not data.get("features"):
            raise ValueError("DataV 未返回非空 GeoJSON FeatureCollection")
        if not isinstance(data["features"], list):
            raise ValueError("GeoJSON features 格式异常")
        convert = target_crs == "WGS84"
        for feature in data["features"]:
            if not isinstance(feature, dict) or feature.get("type") != "Feature":
                raise ValueError("无效的 GeoJSON Feature")
            geometry = feature.get("geometry") or {}
            if not isinstance(geometry, dict):
                raise ValueError("GeoJSON geometry 格式异常")
            if geometry.get("type") not in {"Polygon", "MultiPolygon"}:
                raise ValueError("行政边界必须是 Polygon 或 MultiPolygon")
            coords = geometry.get("coordinates")
            polygons = [coords] if geometry["type"] == "Polygon" else coords
            if not isinstance(polygons, list) or not polygons:
                raise ValueError("边界缺少多边形")
            for polygon in polygons:
                if not isinstance(polygon, list) or not polygon:
                    raise ValueError("边界缺少坐标环")
                for ring in polygon:
                    if not isinstance(ring, list) or len(ring) < 4 or ring[0] != ring[-1]:
                        raise ValueError("多边形坐标环必须闭合且至少有四个位置")
                    if any(not isinstance(position, list) or len(position) < 2 for position in ring):
                        raise ValueError("多边形位置必须包含经纬度")
            props = feature.get("properties") or {}
            if not isinstance(props, dict):
                raise ValueError("GeoJSON properties 格式异常")
            actual_code = str(props.get("adcode", ""))
            parent = props.get("parent")
            parent_code = str(parent.get("adcode")) if isinstance(parent, dict) else str(parent)
            matches_region = (not include_children and actual_code == selected["adcode"])
            matches_child = (include_children and actual_code != selected["adcode"]
                             and parent_code == selected["adcode"])
            if not (matches_region or matches_child):
                raise ValueError("返回区域与请求不符，拒绝保存")
            geometry["coordinates"] = _coordinates(geometry.get("coordinates"), convert)
            geometry.pop("bbox", None)
            feature.pop("bbox", None)
            if convert:
                # DataV embeds additional geographic positions in properties.
                for field in ("center", "centroid"):
                    if props.get(field) is not None:
                        props[field] = _coordinates(props[field], True)
        data.pop("bbox", None)
        data.pop("crs", None)
        content = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        directory = Path(output_dir or os.environ.get("GEOSOURCE_OUTPUT_DIR") or
                         Path.home() / ".local" / "share" / "geosource" / "downloads").expanduser().resolve()
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"datav_{selected['adcode']}{suffix}_{target_crs}_{uuid.uuid4().hex[:12]}.geojson"
        manifest = path.with_suffix(".provenance.json")
        result = {
            "status": "success", "execution_method": "geosource_mcp_provider",
            "tool": "fetch_admin_boundary", "provider": "DataV",
            "requested_region": str(region), "region": selected, "include_children": include_children,
            "source_url": url, "index_url": INDEX_URL, "file_path": str(path),
            "provenance_path": str(manifest), "format": "GeoJSON",
            "feature_count": len(data["features"]), "bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "crs": "EPSG:4326" if convert else "GCJ-02",
            "source_crs_assumption": "GCJ-02 (DataV convention; response is not CRS-certified)",
            "coordinate_operation": "approximate iterative GCJ-02 to WGS-84" if convert else "none",
            "crs_reference": CRS_REFERENCE,
            "license": "Not established by this endpoint; verify source terms before redistribution",
        }
        # Unique exclusive filenames prevent replacing existing user files.
        created = []
        try:
            with path.open("xb") as handle:
                created.append(path)
                handle.write(content)
            with manifest.open("x", encoding="utf-8") as handle:
                created.append(manifest)
                json.dump(result, handle, ensure_ascii=False, indent=2)
        except OSError:
            for created_path in created:
                created_path.unlink(missing_ok=True)
            raise
        return result
    except (ValueError, KeyError, TypeError, OSError, requests.RequestException) as exc:
        return {"status": "error", "error": str(exc), "provider": "DataV",
                "tool": "fetch_admin_boundary", "requested_region": str(region)}
