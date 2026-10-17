---
name: geosource-datav
description: Fetch Chinese administrative boundaries through GeoSource MCP, with exact region matching and download provenance. Use for DataV province, city, and district boundary requests.
---

Use the connected GeoSource MCP tools, discovered by their names or descriptions.

- `resolve_admin_region(region)` matches a name or six-digit administrative code. If ambiguous, present candidates and obtain a full name or code; do not pick the first match.
- `fetch_admin_boundary(region, output_dir, include_children, target_crs)` writes a GeoJSON and provenance JSON. `include_children=false` means the region's own outline; `true` means its immediate subdivisions. Default `target_crs="WGS84"` applies an approximate conversion assuming DataV's GCJ-02 convention; `"source"` preserves source coordinates. Report that assumption when accuracy matters.
- Only `status="success"` confirms download. Report `file_path`, `source_url`, feature count, and coordinate operation. A catalog result, URL, Markdown instruction, or generated script alone does not confirm acquisition.
- To display the result, pass the returned local file to an available QGIS, GISWTB, or GeoLibre loading tool. GeoSource does not register map layers. Remote GIS processes may require transferring the file first.
- On errors or missing subdivisions, report the actual failure. Do not silently substitute the parent region, generate approximate geometry, or switch to an unrelated data source.
- If GeoSource is unavailable and a separate script is used, explicitly describe it as a separate acquisition method; do not attribute it to this MCP tool.

Example: Guangzhou districts → `fetch_admin_boundary(region="440100", include_children=true)` → load the returned file in the connected GIS.

Adapted from GIS-WORKTABLE's `skills/datav.md`; UI-specific registration and fallback behavior are intentionally replaced by explicit file output and provenance.
