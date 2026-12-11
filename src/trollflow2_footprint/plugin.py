"""The trollflow2 plugin adding footprints to the published messages."""
import logging

from trollflow2_footprint.footprint import (
    DEFAULT_CRS,
    DEFAULT_HULL_RATIO,
    LONLAT,
    footprint_from_boundary,
    footprint_from_extent,
    footprint_from_points,
)

logger = logging.getLogger(__name__)


def add_footprint(job):
    """Add the footprint of the data of each area to the metadata of the messages to publish.

    The footprint is computed from the ground control points of the data when the reader provides
    them, otherwise from the ``boundary`` of the input message, and otherwise from the outline of
    the grid of the data if it is on one (geocoded products). It is placed in the
    ``extra_metadata`` of the area, which the file publisher adds to the messages it sends.

    The plugin is to be run after the resampling and before the file publisher. It is configured
    in the product list (these are the defaults)::

        product_list:
          footprint:
            crs: EPSG:3575
            hull_ratio: 0.95

    """
    product_list = job["product_list"]["product_list"]
    settings = product_list.get("footprint") or {}
    crs = settings.get("crs", DEFAULT_CRS)
    hull_ratio = settings.get("hull_ratio", DEFAULT_HULL_RATIO)
    scenes = job.get("resampled_scenes", {})

    for area, area_config in product_list["areas"].items():
        if area not in scenes:
            continue
        footprint = _footprint_of_scene(scenes[area], crs, hull_ratio)
        if footprint is None:
            footprint = _footprint_of_input(job.get("input_mda", {}), crs)
        if footprint is None:
            footprint = _footprint_of_grid(scenes[area], crs)
        if footprint is None:
            logger.warning("Cannot compute a footprint for area %s: no ground control points or grid in the data "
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
            xs, ys, points_crs = points
            return footprint_from_points(xs, ys, crs=crs, hull_ratio=hull_ratio, points_crs=points_crs)
    return None


def _footprint_of_grid(scene, crs):
    """Compute the footprint from the outline of the grid of the first dataset being on one."""
    for key in scene.keys():
        area = getattr(scene[key], "attrs", {}).get("area")
        extent = getattr(area, "area_extent", None)
        grid_crs = getattr(area, "crs", None)
        if extent is not None and grid_crs is not None:
            return footprint_from_extent(extent, grid_crs, crs=crs)
    return None


def _ground_control_points(area):
    """Get the ground control points of an area as (xs, ys, crs), None if there are not any.

    The readers of satpy provide them either on the longitudes of the area, as rasterio ground
    control points along with their crs, or on the area itself as a GeoJSON feature collection.
    """
    coordinates_attrs = getattr(getattr(area, "lons", None), "attrs", {})
    gcps = coordinates_attrs.get("gcps")
    if gcps:
        return [gcp.x for gcp in gcps], [gcp.y for gcp in gcps], coordinates_attrs.get("crs") or LONLAT
    gcps = getattr(area, "attrs", {}).get("gcps")
    if gcps:
        coordinates = [feature["geometry"]["coordinates"] for feature in gcps["features"]]
        return [point[0] for point in coordinates], [point[1] for point in coordinates], LONLAT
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
