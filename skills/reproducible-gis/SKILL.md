---
name: reproducible-gis
description: Plan, run, and independently check GIS analyses on real vector, raster, or network data. Use for deliverables such as GeoPackages, GeoTIFFs, maps, and QGIS projects when source suitability, CRS, units, coverage, or reproducibility matter. Not for GIS definitions or map styling alone.
license: MIT
---

# Reproducible GIS

1. Translate the request into a study area, date or vintage, distance/time or resolution, and deliverable. Ask only when an unresolved choice materially changes the result; otherwise state the assumption.
2. Prefer the authoritative publisher for administrative and regulatory data. For discovery or supported downloads, use GeoSource MCP if available; direct publisher endpoints, official CLIs, STAC, and OGC APIs are valid alternatives. A catalog listing is not a successful download. Keep the query, source URL, date, license or unknown status, and input hashes. Report truncation and missing coverage.
3. Inspect the actual data before computing. Verify CRS and axis order, extent, units, geometry validity, and nulls. Do not assign a missing CRS without evidence. Use a suitable projected CRS for local metric geometry, or a deliberate geodesic method. For rasters also check grid, band metadata, scale/offset, and NoData. Read [methods](references/methods.md) for the relevant analysis.
4. Prefer `qgis_process` for Processing, GDAL CLI for format and raster operations, and PyQGIS for layouts and project files. Check algorithm help for the installed version. Use Python for checks or uncovered operations; use the GUI when visual interpretation or manual editing is required. Do not add another model or framework to perform GIS algorithms.
5. On failure, preserve the error and check algorithm availability, input metadata, and parameters before retrying. If switching data source or algorithm changes the meaning, state the change. Do not silently replace an exact region, sample a complete dataset, or present a fallback as equivalent.
6. Reopen each result. Check a spatial or numerical invariant independent of the execution status, and document what it does not prove. Deliver outputs plus input identifiers/hashes, exact commands or script, tool versions, parameters, and checks. Label each result as verified against stated checks, ran but insufficiently verified, third-party evidence only, untested, or failed.
