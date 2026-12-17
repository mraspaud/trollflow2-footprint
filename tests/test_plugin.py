"""Tests for the trollflow2 plugin."""
import logging
from types import SimpleNamespace

import pytest
import shapely
from pyproj import CRS, Transformer

from trollflow2_footprint import add_footprint
from trollflow2_footprint.footprint import footprint_from_boundary, footprint_from_grid, footprint_from_points

from .test_footprint import NEAR_SVALBARD, RS2_BOUNDARY, bowed_swath, swath


def dataset_with_gcps(lons, lats, crs=None):
    """Fake dataset as the SAR readers of satpy provide: the tie points are on the coordinates of its area."""
    gcps = [SimpleNamespace(row=0, col=0, x=lon, y=lat, z=0.0) for lon, lat in zip(lons, lats, strict=True)]
    attrs = {"gcps": gcps}
    if crs is not None:
        attrs["crs"] = crs
    coordinates = SimpleNamespace(attrs=attrs)
    return SimpleNamespace(attrs={"area": SimpleNamespace(lons=coordinates, lats=coordinates, attrs={})})


def dataset_with_geojson_gcps(lons, lats):
    """Fake dataset as the Sentinel-1 reader of satpy provides: the tie points are on the area, as GeoJSON."""
    features = [{"type": "Feature", "properties": {"row": 0, "col": 0},
                 "geometry": {"type": "Point", "coordinates": [lon, lat, 0.0]}}
                for lon, lat in zip(lons, lats, strict=True)]
    coordinates = SimpleNamespace(attrs={})
    area = SimpleNamespace(lons=coordinates, lats=coordinates,
                           attrs={"gcps": {"type": "FeatureCollection", "features": features}})
    return SimpleNamespace(attrs={"area": area})


def dataset_without_gcps():
    return SimpleNamespace(attrs={"area": SimpleNamespace(lons=SimpleNamespace(attrs={}), attrs={})})


def make_job(scene, area=None, settings=None, input_mda=None, product_list_extras=None, area_extras=None):
    product_list = {
        "output_dir": "/data",
        "publish_topic": "/raster/2A/sar",
        "fname_pattern": "{start_time:%Y%m%d_%H%M%S}-{productname}.{format}",
        "areas": {area: {
            "areaname": "satproj",
            "products": {"sar-ice-log": {"productname": "sar-ice-log", "formats": [{"format": "tif"}]}},
            **(area_extras or {}),
        }},
        **(product_list_extras or {}),
    }
    if settings is not None:
        product_list["footprint"] = settings
    return {
        "product_list": {"product_list": product_list},
        "input_mda": input_mda if input_mda is not None else {"platform_name": "RS02"},
        "resampled_scenes": {area: scene},
    }


def footprint_of(job, area=None):
    return job["product_list"]["product_list"]["areas"][area]["extra_metadata"]["footprint"]


@pytest.fixture
def tie_points():
    _, lons, lats = swath(NEAR_SVALBARD)
    return lons, lats


def test_footprint_of_the_tie_points_is_added_to_the_metadata_of_the_area(tie_points):
    job = make_job({"sar-ice-log": dataset_with_gcps(*tie_points)})
    add_footprint(job)
    assert footprint_of(job) == footprint_from_points(*tie_points, crs="EPSG:3575")


def test_tie_points_given_as_geojson_are_used(tie_points):
    job = make_job({"sar-ice-log": dataset_with_geojson_gcps(*tie_points)})
    add_footprint(job)
    assert footprint_of(job) == footprint_from_points(*tie_points, crs="EPSG:3575")


def test_tie_points_are_found_on_any_dataset_of_the_scene(tie_points):
    job = make_job({"first": dataset_without_gcps(), "second": SimpleNamespace(attrs={}),
                    "third": dataset_with_gcps(*tie_points)})
    add_footprint(job)
    assert footprint_of(job) == footprint_from_points(*tie_points, crs="EPSG:3575")


def test_tie_points_are_read_in_their_own_crs(tie_points):
    xs, ys = Transformer.from_crs("EPSG:4326", "EPSG:32633", always_xy=True).transform(*tie_points)
    job = make_job({"sar-ice-log": dataset_with_gcps(xs, ys, crs=CRS.from_epsg(32633))})
    add_footprint(job)
    expected = shapely.from_wkt(footprint_from_points(*tie_points, crs="EPSG:3575")["geometry"])
    shape = shapely.from_wkt(footprint_of(job)["geometry"])
    assert shape.symmetric_difference(expected).area < 0.001 * expected.area


def test_crs_and_hull_ratio_are_configurable(tie_points):
    job = make_job({"sar-ice-log": dataset_with_gcps(*tie_points)}, settings={"crs": "EPSG:3413", "hull_ratio": 1.0})
    add_footprint(job)
    assert footprint_of(job) == footprint_from_points(*tie_points, crs="EPSG:3413", hull_ratio=1.0)


def test_each_area_gets_the_footprint_of_its_own_scene(tie_points):
    _, other_lons, other_lats = swath((0.0, 0.0))
    job = make_job({"sar-ice-log": dataset_with_gcps(*tie_points)}, area="None")
    job["product_list"]["product_list"]["areas"]["other"] = {"products": {}}
    job["resampled_scenes"]["other"] = {"sar-ice-log": dataset_with_gcps(other_lons, other_lats)}
    add_footprint(job)
    assert footprint_of(job, "None") == footprint_from_points(*tie_points)
    assert footprint_of(job, "other") == footprint_from_points(other_lons, other_lats)


def test_boundary_of_the_input_message_is_used_without_tie_points():
    job = make_job({"sar-ice-log": dataset_without_gcps()}, input_mda={"boundary": RS2_BOUNDARY})
    add_footprint(job)
    assert footprint_of(job) == footprint_from_boundary(RS2_BOUNDARY, crs="EPSG:3575")


def test_tie_points_are_preferred_to_the_boundary_of_the_input_message(tie_points):
    job = make_job({"sar-ice-log": dataset_with_gcps(*tie_points)}, input_mda={"boundary": RS2_BOUNDARY})
    add_footprint(job)
    assert footprint_of(job) == footprint_from_points(*tie_points, crs="EPSG:3575")


def test_no_footprint_is_added_when_nothing_locates_the_data(caplog):
    job = make_job({"sar-ice-log": dataset_without_gcps()})
    with caplog.at_level(logging.WARNING):
        add_footprint(job)
    assert "extra_metadata" not in job["product_list"]["product_list"]["areas"][None]
    assert "footprint" in caplog.text


def test_an_area_without_a_scene_is_skipped(tie_points):
    job = make_job({"sar-ice-log": dataset_with_gcps(*tie_points)})
    job["product_list"]["product_list"]["areas"]["not_resampled"] = {"products": {}}
    add_footprint(job)
    assert "extra_metadata" not in job["product_list"]["product_list"]["areas"]["not_resampled"]
    assert footprint_of(job)


def test_other_extra_metadata_is_kept(tie_points):
    job = make_job({"sar-ice-log": dataset_with_gcps(*tie_points)},
                   product_list_extras={"extra_metadata": {"processing_center": "SMHI", "level": "2A"}},
                   area_extras={"extra_metadata": {"level": "2B"}})
    add_footprint(job)
    extra_metadata = job["product_list"]["product_list"]["areas"][None]["extra_metadata"]
    assert extra_metadata == {"processing_center": "SMHI", "level": "2B", "footprint": footprint_of(job)}
    assert job["product_list"]["product_list"]["extra_metadata"] == {"processing_center": "SMHI", "level": "2A"}


def test_published_message_contains_the_footprint(tie_points):
    """The file publisher of trollflow2 sends the footprint along with the usual metadata."""
    from trollflow2.dict_tools import plist_iter
    from trollflow2.plugins import FilePublisher
    job = make_job({"sar-ice-log": dataset_with_gcps(*tie_points)},
                   input_mda={"platform_name": "RS02", "boundary": RS2_BOUNDARY})
    add_footprint(job)
    (fmat, _), = plist_iter(job["product_list"]["product_list"], job["input_mda"].copy())
    fmat["filename"] = "/data/20261209_161417-sar-ice-log.tif"
    topic, message = FilePublisher.create_message(fmat, job["input_mda"].copy())
    assert topic == "/raster/2A/sar"
    assert message["footprint"] == footprint_from_points(*tie_points, crs="EPSG:3575")
    assert message["productname"] == "sar-ice-log"
    assert message["boundary"] == RS2_BOUNDARY
    assert message["uri"] == "/data/20261209_161417-sar-ice-log.tif"


def dataset_with_grid_gcps(rows, cols, lons, lats):
    """Fake dataset as the SAR readers of satpy provide: each tie point knows its row and column in the image."""
    gcps = [SimpleNamespace(row=row, col=col, x=lon, y=lat, z=0.0)
            for row, col, lon, lat in zip(rows, cols, lons, lats, strict=True)]
    coordinates = SimpleNamespace(attrs={"gcps": gcps})
    return SimpleNamespace(attrs={"area": SimpleNamespace(lons=coordinates, lats=coordinates, attrs={})})


def dataset_with_geojson_grid_gcps(rows, cols, lons, lats):
    """Fake dataset with the tie points on the area as GeoJSON, their row and column in the properties."""
    features = [{"type": "Feature", "properties": {"row": row, "col": col},
                 "geometry": {"type": "Point", "coordinates": [lon, lat, 0.0]}}
                for row, col, lon, lat in zip(rows, cols, lons, lats, strict=True)]
    coordinates = SimpleNamespace(attrs={})
    area = SimpleNamespace(lons=coordinates, lats=coordinates,
                           attrs={"gcps": {"type": "FeatureCollection", "features": features}})
    return SimpleNamespace(attrs={"area": area})


@pytest.fixture
def grid_tie_points():
    _, rows, cols, lons, lats = bowed_swath()
    return rows, cols, lons, lats


@pytest.mark.parametrize("dataset_of", [dataset_with_grid_gcps, dataset_with_geojson_grid_gcps])
def test_footprint_of_tie_points_on_a_grid_is_the_outline_of_the_grid(grid_tie_points, dataset_of):
    job = make_job({"sar-ice-log": dataset_of(*grid_tie_points)})
    add_footprint(job)
    assert footprint_of(job) == footprint_from_grid(*grid_tie_points, crs="EPSG:3575")


def test_outline_of_the_grid_is_in_the_configured_crs(grid_tie_points):
    job = make_job({"sar-ice-log": dataset_with_grid_gcps(*grid_tie_points)}, settings={"crs": "EPSG:3413"})
    add_footprint(job)
    assert footprint_of(job) == footprint_from_grid(*grid_tie_points, crs="EPSG:3413")


def test_tie_points_of_a_grid_are_read_in_their_own_crs(grid_tie_points):
    rows, cols, lons, lats = grid_tie_points
    xs, ys = Transformer.from_crs("EPSG:4326", "EPSG:32633", always_xy=True).transform(lons, lats)
    dataset = dataset_with_grid_gcps(rows, cols, xs, ys)
    dataset.attrs["area"].lons.attrs["crs"] = CRS.from_epsg(32633)
    job = make_job({"sar-ice-log": dataset})
    add_footprint(job)
    expected = shapely.from_wkt(footprint_from_grid(*grid_tie_points, crs="EPSG:3575")["geometry"])
    shape = shapely.from_wkt(footprint_of(job)["geometry"])
    assert shape.symmetric_difference(expected).area < 0.001 * expected.area


def test_a_hull_ratio_asks_for_the_hull_of_the_tie_points_even_on_a_grid(grid_tie_points):
    _, _, lons, lats = grid_tie_points
    job = make_job({"sar-ice-log": dataset_with_grid_gcps(*grid_tie_points)}, settings={"hull_ratio": 0.5})
    add_footprint(job)
    assert footprint_of(job) == footprint_from_points(lons, lats, crs="EPSG:3575", hull_ratio=0.5)


def test_tie_points_that_are_not_on_a_grid_get_their_convex_hull(grid_tie_points):
    """A footprint larger than the data only costs looking in vain, a smaller one hides data."""
    _, _, lons, lats = grid_tie_points
    job = make_job({"sar-ice-log": dataset_with_gcps(lons, lats)})
    add_footprint(job)
    xs, ys = Transformer.from_crs("EPSG:4326", "EPSG:3575", always_xy=True).transform(lons, lats)
    hull = shapely.MultiPoint(list(zip(xs, ys, strict=True))).convex_hull
    shape = shapely.from_wkt(footprint_of(job)["geometry"])
    assert shape.symmetric_difference(hull).area < 0.001 * hull.area
