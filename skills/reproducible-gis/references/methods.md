# Method and validation checks

Use only the section relevant to the task. For each check, select a tolerance appropriate to the dataset rather than assuming example values are universal.

## Vector: buffer, overlay, CRS

- Choose distance/area units and CRS before processing. For a point buffer with no dissolve, check that the source point is contained, that feature counts are preserved, and that the area is near πr² within the polygon approximation error.
- Match before/after features by a stable ID when checking reprojected points; test sampled round trips and extent in addition to reading the resulting CRS tag. A round trip does not establish that the original CRS assignment was correct.
- Clip preserves input attributes; intersection can add overlay attributes and split features. For an overlay with non-overlapping zones, compare total area of the two products; test containment and preserved IDs independently when needed. Do not infer topology correctness from area alone.

## Raster: terrain and vegetation

- For slope/aspect compare horizontal and elevation units, record the derivative method, and decide how flats and edges should be represented. Sample a few 3×3 neighborhoods and compare to a separate calculation.
- For NDVI compare red and NIR grid/CRS, apply each band's scale **and offset** before the ratio, preserve NoData, and define a cloud/shadow/quality mask and zero-denominator handling. Recompute sampled values from original band values; a range of [-1,1] is necessary but not sufficient.

## Network: reachability

- Declare travel mode, cost, units, topology, snap tolerance, access/one-way/speed assumptions, and disconnected segments. A Euclidean buffer is not a service area. Distance-only on a road centerline graph is not calibrated travel time.
- For metric distance, no reachable vertex should be farther than the cost budget in straight-line distance. This is only a necessary condition; use reference routes or an independently constructed graph for stronger validation. On QGIS versions requiring a project for Processing, pass `project_path` in the documented JSON stdin structure.

## Presentation and provenance

- Reopen the project from disk; check relative layer sources, valid layers, project CRS and layout. Open the rendered map as an image, not just an existing file. Include extent, legend or equivalent symbology explanation, scale where relevant, and attribution.
- A source hash establishes byte identity, not accuracy, completeness, or redistribution permission. An endpoint marked as previously reachable does not guarantee present access.
