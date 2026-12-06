"""Download the case inputs without a GIS runtime or extra packages."""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

CENSUS = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer/1/query"
STAC = "https://earth-search.aws.element84.com/v1/collections/sentinel-2-l2a/items/S2A_10SEG_20250709_0_L2A"
SOURCES = {
    "county.geojson": CENSUS + "?" + urlencode({
        "where": "GEOID='06075'", "outFields": "GEOID,NAME,AREALAND,AREAWATER",
        "f": "geojson", "outSR": 4326,
    }),
    "collisions.geojson": "https://data.sf.gov/resource/ubvf-ztfx.geojson?$limit=100",
    "districts.geojson": "https://data.sf.gov/resource/f2zs-jevy.geojson?$limit=100",
    "roads.zip": "https://www2.census.gov/geo/tiger/TIGER2025/ROADS/tl_2025_06075_roads.zip",
    "dem.tif": "https://s3.amazonaws.com/elevation-tiles-prod/geotiff/12/654/1583.tif",
    "stac.json": STAC,
}

def download(url):
    request = Request(url, headers={"User-Agent": "GeoSource-MCP-reproducibility-case/1.0"})
    for attempt in range(1, 4):
        try:
            with urlopen(request, timeout=45) as response:
                return response.read(), response.url
        except (URLError, TimeoutError) as error:
            if attempt == 3 or (
                isinstance(error, HTTPError) and error.code not in {429, 500, 502, 503, 504}
            ):
                raise
            print(f"Attempt {attempt} {url}: {error}; retrying", file=sys.stderr, flush=True)
            time.sleep(attempt)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    target = parser.parse_args().run_dir / "input"
    target.mkdir(parents=True, exist_ok=False)
    manifest = []
    for name, url in SOURCES.items():
        try:
            raw, final_url = download(url)
            path = target / name
            path.write_bytes(raw)
            record = {"file": name, "request": url, "source": final_url,
                      "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
            manifest.append(record)
            print(json.dumps(record), flush=True)
        except (OSError, ValueError) as error:
            raise SystemExit(f"{name}: {error}") from error
    (target / "sources.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

if __name__ == "__main__":
    main()
