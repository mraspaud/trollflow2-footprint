"""The trollflow2 plugin adding footprints to the published messages."""
import logging

from trollflow2_footprint.footprint import (
    DEFAULT_CRS,
    LONLAT,
    footprint_from_boundary,
    footprint_from_grid,
    footprint_from_points,
)

logger = logging.getLogger(__name__)


def add_footprint(job):
    """Add the footprint of the data of each area to the metadata of the messages to publish.

    The footprint is computed from the ground control points of the data when the reader provides
    them, and otherwise from the ``boundary`` of the input message. It is placed in the
    ``extra_metadata`` of the area, which the file publisher adds to the messages it sends.

    The ground control points give the outline of the grid they form in the image, or their convex
    hull if they do not form one. With a ``hull_ratio``, they give their hull of that ratio instead.

    The plugin is to be run after the resampling and before the file publisher. It is configured
    in the product list (``crs`` is shown with its default, ``hull_ratio`` is not set by default)::

        product_list:
          footprint:
            crs: EPSG:3575
            hull_ratio: 0.95

    """
    product_list = job["product_list"]["product_list"]
    settings = product_list.get("footprint") or {}
    crs = settings.get("crs", DEFAULT_CRS)
    hull_ratio = settings.get("hull_ratio")
    scenes = job.get("resampled_scenes", {})

    for area, area_config in product_list["areas"].items():
        if area not in scenes:
            continue
        footprint = _footprint_of_scene(scenes[area], crs, hull_ratio)
        if footprint is None:
            footprint = _footprint_of_input(job.get("input_mda", {}), crs)
        if footprint is None:
            logger.warning("Cannot compute a footprint for area %s: no ground control points in the data "
                           "and no boundary in the input message.", area)
            continue
        extra_metadata = {**product_list.get("extra_metadata", {}), **area_config.get("extra_metadata", {})}
        extra_metadata["footprint"] = footprint
        area_config["extra_metadata"] = extra_metadata
        logger.debug("Footprint for area %s: %s", area, footprint)


def _footprint_of_scene(scene, crs, hull_ratio):
    """Compute the footprint from the ground control points of the first dataset having some."""
    for key in scene.keys():
        area = getattr(scene[key], "attrs", {}).get("area")
        points = _ground_control_points(area)
        if points is not None:
            return _footprint_of_points(*points, crs, hull_ratio)
    return None


def _footprint_of_points(places, xs, ys, points_crs, crs, hull_ratio):
    """Compute the footprint from ground control points: the outline of their grid, or their hull.

    A `hull_ratio` asks for the hull of that ratio. Without one, the hull is the convex hull, for
    the points that do not form a grid.
    """
    if hull_ratio is not None:
        return footprint_from_points(xs, ys, crs=crs, hull_ratio=hull_ratio, points_crs=points_crs)
    footprint = None
    if places is not None:
        rows, cols = places
        footprint = footprint_from_grid(rows, cols, xs, ys, crs=crs, points_crs=points_crs)
    return footprint or footprint_from_points(xs, ys, crs=crs, points_crs=points_crs)


def _ground_control_points(area):
    """Get the ground control points of an area as (places, xs, ys, crs), None if there are not any.

    The places are the rows and columns of the points in the image, None when they are not known.

    The readers of satpy provide the points either on the longitudes of the area, as rasterio ground
    control points along with their crs, or on the area itself as a GeoJSON feature collection.
    """
    coordinates_attrs = getattr(getattr(area, "lons", None), "attrs", {})
    gcps = coordinates_attrs.get("gcps")
    if gcps:
        places = [gcp.row for gcp in gcps], [gcp.col for gcp in gcps]
        return places, [gcp.x for gcp in gcps], [gcp.y for gcp in gcps], coordinates_attrs.get("crs") or LONLAT
    gcps = getattr(area, "attrs", {}).get("gcps")
    if gcps:
        features = gcps["features"]
        coordinates = [feature["geometry"]["coordinates"] for feature in features]
        return _places_of(features), [point[0] for point in coordinates], [point[1] for point in coordinates], LONLAT
    return None


def _places_of(features):
    """Get the rows and columns of GeoJSON ground control points, None unless they all have them."""
    properties = [feature.get("properties") or {} for feature in features]
    if all("row" in place and "col" in place for place in properties):
        return [place["row"] for place in properties], [place["col"] for place in properties]
    return None


def _footprint_of_input(input_mda, crs):
    """Compute the footprint from the boundary given in the input message."""
    boundary = input_mda.get("boundary")
    if not boundary:
        return None
    try:
        return footprint_from_boundary(boundary, crs=crs)
    except (KeyError, IndexError, TypeError, ValueError):
        logger.exception("Cannot compute a footprint from the boundary of the input message: %s", boundary)
        return None
