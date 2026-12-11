"""Tests for the trollflow2 plugin."""
import logging
from types import SimpleNamespace

import pytest
import shapely
from pyproj import CRS, Transformer

from trollflow2_footprint import add_footprint
from trollflow2_footprint.footprint import footprint_from_boundary, footprint_from_points

from .test_footprint import NEAR_SVALBARD, RS2_BOUNDARY, swath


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


def dataset_on_a_grid(extent=(400_000.0, 7_200_000.0, 550_000.0, 7_300_000.0), crs="EPSG:32634"):
    """Dataset on a map projected grid, as the readers of geocoded products provide: no tie points."""
    from pyresample.geometry import AreaDefinition
    area = AreaDefinition("gec", "Geocoded product", "", CRS.from_user_input(crs), 1500, 1000, extent)
    return SimpleNamespace(attrs={"area": area})


def test_outline_of_the_grid_is_used_for_geocoded_data():
    from trollflow2_footprint.footprint import footprint_from_extent
    job = make_job({"sar-hh": dataset_on_a_grid()})
    add_footprint(job)
    assert footprint_of(job) == footprint_from_extent(
        (400_000.0, 7_200_000.0, 550_000.0, 7_300_000.0), "EPSG:32634", crs="EPSG:3575")


def test_boundary_of_the_input_message_is_preferred_to_the_outline_of_the_grid():
    """Geocoded data does not fill its grid: the boundary, when known, is closer to the data."""
    job = make_job({"sar-hh": dataset_on_a_grid()}, input_mda={"boundary": RS2_BOUNDARY})
    add_footprint(job)
    assert footprint_of(job) == footprint_from_boundary(RS2_BOUNDARY, crs="EPSG:3575")
