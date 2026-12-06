# San Francisco: real-data GIS verification

This case uses local QGIS LTR for vector processing and mapping, and GDAL for raster work. It does not need an agent, model key, MCP registration, or a QGIS Desktop window. Tested with PowerShell 7, OSGeo4W QGIS 3.44.10, bundled Python 3.12.13, GDAL 3.12.4 and PROJ 9.8.1 on Windows. Use the directory containing `qgis_process-qgis-ltr.bat` and `python-qgis-ltr.bat` for `-QgisBin`.

From the repository root:

```powershell
$run = Join-Path $env:TEMP ("geosource-sf-" + (Get-Date -Format 'yyyyMMdd-HHmmss'))
python examples/san-francisco/fetch_inputs.py $run
pwsh -File examples/san-francisco/run_case.ps1 -RunDir $run -QgisBin 'D:/Qgis/bin'
Get-Content "$run/logs/verify.log"
```

The first command writes URLs, byte counts and SHA-256 values to `input/sources.json`. The Processing runner writes per-step commands, argument values, elapsed time, stderr/stdout and exit status under `logs/`. The raster log includes the exact Sentinel COG URLs and crop bounds. Use a fresh directory for each run or copy a preserved `input/` directory to replay a fixed snapshot. The live collision query explicitly samples 100 rows; it has no sort/version pin and may change even within one day. STAC item ID and TIGER/Line release are fixed; external bytes and coverage are not guaranteed immutable. Do not use the 100 points to infer crash rates.

## Add GeoSource MCP for the boundary

After registering the server, call:

```json
{
  "url": "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer/1",
  "where": "GEOID = '06075'",
  "fields": "GEOID,NAME,AREALAND,AREAWATER"
}
```

Use `fetch_data`; optionally pass `output_dir`. Check `feature_count=1`, `truncated=false`, and the SHA-256 and GEOID before using the file. The standalone runner uses the publisher's equivalent GeoJSON query so it can be reproduced without an MCP client. An API call to the HTTP endpoint and a stdio MCP tool call were each exercised.

## Sources and outputs

| Input | Publisher and use |
|---|---|
| `county.geojson` | [US Census TIGERweb](https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer/1), GEOID 06075; administrative geography, not a legal/survey boundary |
| `collisions.geojson`, `districts.geojson` | DataSF [traffic crashes resulting in injury](https://data.sf.gov/api/views/ubvf-ztfx) (PDDL; SFPD/SFDPH) and [Supervisor Districts (2022)](https://data.sf.gov/api/views/f2zs-jevy) (CC0); accident point sample, not POI or full census of incidents |
| `roads.zip` | [US Census TIGER/Line 2025 roads](https://www2.census.gov/geo/tiger/TIGER2025/ROADS/), San Francisco County; centerlines, not a routing-grade travel-mode graph |
| `dem.tif` | [Mapzen Terrain Tiles](https://registry.opendata.aws/terrain-tiles/), z/x/y 12/654/1583; review source-specific attribution before redistribution |
| `stac.json` | [Sentinel-2 L2A on AWS](https://registry.opendata.aws/sentinel-2-l2a-cogs/), via [Earth Search item](https://earth-search.aws.element84.com/v1/collections/sentinel-2-l2a/items/S2A_10SEG_20250709_0_L2A); B04, B08 and SCL |

Deliverables are GeoPackages, slope/aspect and masked NDVI GeoTIFFs, a QGIS project and PNG/PDF map under `output/`. Keep the three relative GeoPackage references beside the QGZ if you move it. The Windows layout uses Qt's native font backend without opening Desktop; the offscreen backend on this build produced unreadable glyphs. The 1 km network result is distance-only, with bidirectional edges and no travel-mode, traffic or turn rules. See the [acceptance results](../../docs/gis-agent-validation.md).
