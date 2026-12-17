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
DEFAULT_HULL_RATIO = 1.0
LONLAT = "EPSG:4326"

# Distance between the points added along the edges of a boundary, in metres.
_BOUNDARY_STEP = 50_000.0


def footprint_from_points(lons, lats, crs=DEFAULT_CRS, hull_ratio=DEFAULT_HULL_RATIO, points_crs=LONLAT):
    """Compute the footprint of data from points located on it, e.g. its tie points or ground control points.

    The footprint is the hull of the points in the projection `crs`. `hull_ratio` is the ratio of
    the hull: 1, the default, gives the convex hull, which leaves no point out. Lower values give a
    concave hull that follows the points more closely, but can cut into the data.
    The points are longitudes and latitudes, unless `points_crs` says otherwise.

    Returns None when the points do not describe an area.
    """
    xs, ys = _project(lons, lats, points_crs, crs)
    if len(xs) < 3:
        return None
    hull = shapely.concave_hull(shapely.MultiPoint(np.column_stack([xs, ys])), ratio=hull_ratio)
    return _describe(hull, crs)


def footprint_from_grid(rows, cols, lons, lats, crs=DEFAULT_CRS, points_crs=LONLAT):
    """Compute the footprint of data from points located on a grid of rows and columns of its image.

    `rows` and `cols` place each point in the image, as ground control points do. The footprint is
    the outline of the grid in the projection `crs`: the points of its first and last rows and
    columns, joined in order. It follows the edges of the data however skewed or curved they are,
    and leaves no part of the grid out. The points are longitudes and latitudes, unless
    `points_crs` says otherwise.

    Returns None when the points are not all valid or do not fill a grid, or when the outline they
    draw is not a proper area: the footprint is then to be found another way.
    """
    rows, cols, xs, ys = (np.asarray(values, dtype=float).ravel() for values in (rows, cols, lons, lats))
    if not all(np.isfinite(values).all() for values in (rows, cols, xs, ys)):
        return None
    grid_rows, row_indices = np.unique(rows, return_inverse=True)
    grid_cols, col_indices = np.unique(cols, return_inverse=True)
    shape = (len(grid_rows), len(grid_cols))
    if min(shape) < 2 or len(rows) != shape[0] * shape[1]:
        return None
    places = row_indices * shape[1] + col_indices
    if len(np.unique(places)) != len(places):
        return None
    order = np.argsort(places)
    xs, ys = Transformer.from_crs(points_crs, crs, always_xy=True).transform(xs[order], ys[order])
    if not (np.isfinite(xs).all() and np.isfinite(ys).all()):
        return None
    outline = shapely.Polygon(np.column_stack([_around(xs.reshape(shape)), _around(ys.reshape(shape))]))
    if not outline.is_valid:
        return None
    return _describe(outline, crs)


def _around(grid):
    """List the values on the edge of a grid, going once around it."""
    return np.concatenate([grid[0, :], grid[1:, -1], grid[-1, -2::-1], grid[-2:0:-1, 0]])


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
