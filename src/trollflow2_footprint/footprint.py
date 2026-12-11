"""Compute the footprint of satellite data in a projection.

A footprint is the outline of the data, described in one projection by its bounds and its shape::

    {
        "crs": "EPSG:3575",
        "minx": ..., "miny": ..., "maxx": ..., "maxy": ...,
        "geometry": "POLYGON ((...))",
    }

The points are always projected first, and the shape is built in the projection: building it from
longitudes and latitudes would go wrong around the poles and across the antimeridian.
"""
import numpy as np
import shapely
from pyproj import CRS, Geod, Transformer

DEFAULT_CRS = "EPSG:3575"
DEFAULT_HULL_RATIO = 0.95
LONLAT = "EPSG:4326"

# Distance between the points added along the edges of a boundary, in metres.
_BOUNDARY_STEP = 50_000.0
# Number of points added along the longest edge of an extent.
_EXTENT_STEPS = 50


def footprint_from_points(lons, lats, crs=DEFAULT_CRS, hull_ratio=DEFAULT_HULL_RATIO, points_crs=LONLAT):
    """Compute the footprint of data from points located on it, e.g. its tie points or ground control points.

    The footprint is the concave hull of the points in the projection `crs`. `hull_ratio` is the
    ratio of the concave hull: 1 gives the convex hull, lower values follow the points more closely.
    The points are longitudes and latitudes, unless `points_crs` says otherwise.

    Returns None when the points do not describe an area.
    """
    xs, ys = _project(lons, lats, points_crs, crs)
    if len(xs) < 3:
        return None
    hull = shapely.concave_hull(shapely.MultiPoint(np.column_stack([xs, ys])), ratio=hull_ratio)
    return _describe(hull, crs)


def footprint_from_boundary(boundary, crs=DEFAULT_CRS):
    """Compute the footprint of data from its boundary, a GeoJSON polygon in longitudes and latitudes.

    The corners of the boundary are joined by great circles.
    """
    ring = np.asarray(boundary["coordinates"][0], dtype=float)[:, :2]
    geod = Geod(ellps="WGS84")
    lons, lats = [], []
    for (lon0, lat0), (lon1, lat1) in zip(ring[:-1], ring[1:], strict=True):
        distance = geod.line_length([lon0, lon1], [lat0, lat1])
        between = geod.npts(lon0, lat0, lon1, lat1, int(distance // _BOUNDARY_STEP))
        lons.extend([lon0, *(lon for lon, _ in between)])
        lats.extend([lat0, *(lat for _, lat in between)])
    xs, ys = _project(lons, lats, LONLAT, crs)
    if len(xs) < 3:
        return None
    return _describe(shapely.make_valid(shapely.Polygon(np.column_stack([xs, ys]))), crs)


def footprint_from_extent(extent, extent_crs, crs=DEFAULT_CRS):
    """Compute the footprint of data on a grid from the extent (minx, miny, maxx, maxy) of the grid in its crs.

    This is the outline of the grid: geocoded data does not usually fill it, so the footprint can
    be larger than the data.
    """
    minx, miny, maxx, maxy = extent
    outline = shapely.segmentize(shapely.box(minx, miny, maxx, maxy), max(maxx - minx, maxy - miny) / _EXTENT_STEPS)
    coordinates = shapely.get_coordinates(outline)
    xs, ys = _project(coordinates[:, 0], coordinates[:, 1], extent_crs, crs)
    if len(xs) < 3:
        return None
    return _describe(shapely.make_valid(shapely.Polygon(np.column_stack([xs, ys]))), crs)


def _project(xs, ys, src_crs, dst_crs):
    """Project points, leaving out those that are invalid or cannot be projected."""
    xs = np.asarray(xs, dtype=float).ravel()
    ys = np.asarray(ys, dtype=float).ravel()
    valid = np.isfinite(xs) & np.isfinite(ys)
    xs, ys = Transformer.from_crs(src_crs, dst_crs, always_xy=True).transform(xs[valid], ys[valid])
    valid = np.isfinite(xs) & np.isfinite(ys)
    return xs[valid], ys[valid]


def _describe(shape, crs):
    """Describe a shape as a footprint, None if it is not an area."""
    if shape.is_empty or shape.area == 0:
        return None
    geographic = CRS.from_user_input(crs).is_geographic
    tolerance, decimals = (1e-3, 5) if geographic else (100.0, 0)
    simplified = shape.simplify(tolerance)
    if not simplified.is_empty and simplified.area > 0:
        shape = simplified
    minx, miny, maxx, maxy = (float(bound) for bound in shape.bounds)
    return {
        "crs": crs,
        "minx": minx, "miny": miny, "maxx": maxx, "maxy": maxy,
        "geometry": shapely.to_wkt(shape, rounding_precision=decimals),
    }
