"""Tests for the computation of footprints."""
import json

import numpy as np
import pytest
import shapely
from pyproj import Transformer

from trollflow2_footprint.footprint import footprint_from_boundary, footprint_from_grid, footprint_from_points

TO_LONLAT = Transformer.from_crs("EPSG:3575", "EPSG:4326", always_xy=True)


def swath(centre, length=400_000.0, width=200_000.0, rotation=30.0, shape=(21, 11)):
    """Tie points of a slanted swath: its outline in EPSG:3575 and the longitudes and latitudes of the points."""
    along, across = np.meshgrid(np.linspace(-length / 2, length / 2, shape[0]),
                                np.linspace(-width / 2, width / 2, shape[1]), indexing="ij")
    angle = np.deg2rad(rotation)
    xs = centre[0] + along * np.cos(angle) - across * np.sin(angle)
    ys = centre[1] + along * np.sin(angle) + across * np.cos(angle)
    outline = shapely.Polygon([(xs[i, j], ys[i, j]) for i, j in [(0, 0), (-1, 0), (-1, -1), (0, -1)]])
    lons, lats = TO_LONLAT.transform(xs.ravel(), ys.ravel())
    return outline, lons, lats


def shape_of(footprint):
    return shapely.from_wkt(footprint["geometry"])


NEAR_SVALBARD = (250_000.0, -1_250_000.0)
OVER_THE_POLE = (0.0, 0.0)
ACROSS_THE_ANTIMERIDIAN = (300_000.0, 1_500_000.0)


@pytest.mark.parametrize("centre", [NEAR_SVALBARD, OVER_THE_POLE, ACROSS_THE_ANTIMERIDIAN])
def test_footprint_of_tie_points_is_the_outline_of_the_swath(centre):
    outline, lons, lats = swath(centre)
    footprint = footprint_from_points(lons, lats, crs="EPSG:3575")
    difference = shape_of(footprint).symmetric_difference(outline)
    assert difference.area < 0.001 * outline.area


def test_footprint_of_tie_points_does_not_fill_its_bounding_box():
    outline, lons, lats = swath(NEAR_SVALBARD)
    footprint = footprint_from_points(lons, lats, crs="EPSG:3575")
    corner = shapely.Point(footprint["minx"] + 1000, footprint["miny"] + 1000)
    assert not shape_of(footprint).contains(corner)


def test_footprint_gives_its_crs_and_bounds():
    outline, lons, lats = swath(NEAR_SVALBARD)
    footprint = footprint_from_points(lons, lats, crs="EPSG:3575")
    assert footprint["crs"] == "EPSG:3575"
    bounds = (footprint["minx"], footprint["miny"], footprint["maxx"], footprint["maxy"])
    assert bounds == pytest.approx(outline.bounds, abs=1.0)
    assert bounds == pytest.approx(shape_of(footprint).bounds, abs=1.0)


def test_footprint_is_in_the_requested_crs():
    outline, lons, lats = swath(NEAR_SVALBARD)
    footprint = footprint_from_points(lons, lats, crs="EPSG:3413")
    to_3413 = Transformer.from_crs("EPSG:3575", "EPSG:3413", always_xy=True)
    expected = shapely.transform(outline, lambda coords: np.column_stack(to_3413.transform(coords[:, 0], coords[:, 1])))
    assert footprint["crs"] == "EPSG:3413"
    assert shape_of(footprint).symmetric_difference(expected).area < 0.001 * expected.area


def test_footprint_can_be_sent_in_a_message():
    _, lons, lats = swath(NEAR_SVALBARD)
    footprint = footprint_from_points(lons, lats, crs="EPSG:3575")
    assert json.loads(json.dumps(footprint)) == footprint
    assert set(footprint) == {"crs", "minx", "miny", "maxx", "maxy", "geometry"}


def test_footprint_geometry_stays_small():
    """All the tie points along the edges are not needed to describe a straight edge."""
    _, lons, lats = swath(NEAR_SVALBARD, shape=(101, 51))
    footprint = footprint_from_points(lons, lats, crs="EPSG:3575")
    assert shapely.get_num_coordinates(shape_of(footprint)) < 20
    assert len(footprint["geometry"]) < 1000


def test_footprint_ignores_invalid_tie_points():
    outline, lons, lats = swath(NEAR_SVALBARD)
    lons = np.append(lons, [np.nan, 12.0])
    lats = np.append(lats, [80.0, np.inf])
    footprint = footprint_from_points(lons, lats, crs="EPSG:3575")
    assert shape_of(footprint).symmetric_difference(outline).area < 0.001 * outline.area


@pytest.mark.parametrize(("lons", "lats"), [
    ([], []),
    ([10.0, 11.0], [80.0, 81.0]),
    ([10.0, 10.0, 10.0], [80.0, 81.0, 82.0]),
])
def test_no_footprint_without_enough_tie_points_for_an_area(lons, lats):
    assert footprint_from_points(lons, lats, crs="EPSG:3575") is None


RS2_BOUNDARY = {"type": "Polygon", "coordinates": [[
    [12.490171537237, 65.144809270185], [15.3614899754, 60.765889377441], [25.013860650914, 61.69146095296],
    [23.720761738466, 66.146554302066], [12.490171537237, 65.144809270185]]]}


def test_footprint_of_a_boundary_joins_its_corners():
    footprint = footprint_from_boundary(RS2_BOUNDARY, crs="EPSG:3575")
    to_3575 = Transformer.from_crs("EPSG:4326", "EPSG:3575", always_xy=True)
    corners = [to_3575.transform(lon, lat) for lon, lat in RS2_BOUNDARY["coordinates"][0]]
    shape = shape_of(footprint)
    assert footprint["crs"] == "EPSG:3575"
    assert shape.symmetric_difference(shapely.Polygon(corners)).area < 0.01 * shape.area
    assert all(shape.distance(shapely.Point(corner)) < 1.0 for corner in corners)
    assert (footprint["minx"], footprint["miny"], footprint["maxx"], footprint["maxy"]) == pytest.approx(
        shape.bounds, abs=1.0)


def test_footprint_of_a_boundary_across_the_antimeridian_does_not_go_around_the_world():
    boundary = {"type": "Polygon", "coordinates": [[
        [170.0, 75.0], [-170.0, 75.0], [-170.0, 80.0], [170.0, 80.0], [170.0, 75.0]]]}
    footprint = footprint_from_boundary(boundary, crs="EPSG:3575")
    # 20 degrees of longitude at these latitudes is about 480 km, 5 degrees of latitude about 560 km.
    assert shape_of(footprint).area == pytest.approx(480e3 * 560e3, rel=0.2)


def test_footprint_of_a_boundary_follows_great_circles_between_its_corners():
    """A long edge is not straight in the projection: the middle of the great circle must be on the outline."""
    boundary = {"type": "Polygon", "coordinates": [[
        [-60.0, 70.0], [80.0, 70.0], [80.0, 60.0], [-60.0, 60.0], [-60.0, 70.0]]]}
    footprint = footprint_from_boundary(boundary, crs="EPSG:3575")
    from pyproj import Geod
    (mid_lon, mid_lat), = Geod(ellps="WGS84").npts(-60.0, 70.0, 80.0, 70.0, 1)
    middle = shapely.Point(Transformer.from_crs("EPSG:4326", "EPSG:3575", always_xy=True).transform(mid_lon, mid_lat))
    assert shape_of(footprint).exterior.distance(middle) < 2000.0


def bowed_swath(centre=NEAR_SVALBARD, length=400_000.0, width=200_000.0, bow=60_000.0, shape=(21, 11)):
    """Tie points of a swath bent like a banana, on a grid of rows and columns of the image.

    Returns its outline in EPSG:3575, and the rows, columns, longitudes and latitudes of the points.
    One of its long edges curves inwards: the convex hull of the points is larger than the swath.
    """
    rows, cols = np.meshgrid(np.arange(shape[0]) * 500.0 + 0.5, np.arange(shape[1]) * 1000.0 + 0.5, indexing="ij")
    along = np.linspace(-length / 2, length / 2, shape[0])[:, np.newaxis]
    across = np.linspace(-width / 2, width / 2, shape[1])[np.newaxis, :]
    xs = centre[0] + along + 0 * across
    ys = centre[1] + across + bow * (1 - (2 * along / length) ** 2)
    edge = ([(i, 0) for i in range(shape[0])] + [(shape[0] - 1, j) for j in range(1, shape[1])]
            + [(i, shape[1] - 1) for i in range(shape[0] - 2, -1, -1)] + [(0, j) for j in range(shape[1] - 2, 0, -1)])
    outline = shapely.Polygon([(xs[i, j], ys[i, j]) for i, j in edge])
    lons, lats = TO_LONLAT.transform(xs.ravel(), ys.ravel())
    return outline, rows.ravel(), cols.ravel(), lons, lats


def test_footprint_of_a_grid_of_tie_points_follows_the_curved_edges_of_the_swath():
    outline, rows, cols, lons, lats = bowed_swath()
    footprint = footprint_from_grid(rows, cols, lons, lats, crs="EPSG:3575")
    shape = shape_of(footprint)
    assert outline.area < 0.9 * outline.convex_hull.area
    assert shape.symmetric_difference(outline).area < 0.001 * outline.area
    under_the_bow = shapely.Point(NEAR_SVALBARD[0], NEAR_SVALBARD[1] - 100_000.0 + 30_000.0)
    assert outline.convex_hull.contains(under_the_bow)
    assert not shape.contains(under_the_bow)


@pytest.mark.parametrize("centre", [NEAR_SVALBARD, OVER_THE_POLE, ACROSS_THE_ANTIMERIDIAN])
def test_footprint_of_a_grid_of_tie_points_covers_all_the_points(centre):
    """No part of the swath is left out, up to the 100 m the outline is simplified by."""
    _, rows, cols, lons, lats = bowed_swath(centre)
    footprint = footprint_from_grid(rows, cols, lons, lats, crs="EPSG:3575")
    xs, ys = Transformer.from_crs("EPSG:4326", "EPSG:3575", always_xy=True).transform(lons, lats)
    assert shape_of(footprint).buffer(101.0).covers(shapely.MultiPoint(np.column_stack([xs, ys])))


def test_footprint_of_a_grid_of_tie_points_gives_its_crs_and_bounds():
    outline, rows, cols, lons, lats = bowed_swath()
    footprint = footprint_from_grid(rows, cols, lons, lats, crs="EPSG:3575")
    assert set(footprint) == {"crs", "minx", "miny", "maxx", "maxy", "geometry"}
    assert footprint["crs"] == "EPSG:3575"
    assert (footprint["minx"], footprint["miny"], footprint["maxx"], footprint["maxy"]) == pytest.approx(
        outline.bounds, abs=1.0)


def test_footprint_of_a_grid_of_tie_points_is_in_the_requested_crs():
    outline, rows, cols, lons, lats = bowed_swath()
    footprint = footprint_from_grid(rows, cols, lons, lats, crs="EPSG:3413")
    to_3413 = Transformer.from_crs("EPSG:3575", "EPSG:3413", always_xy=True)
    expected = shapely.transform(outline, lambda coords: np.column_stack(to_3413.transform(coords[:, 0], coords[:, 1])))
    assert footprint["crs"] == "EPSG:3413"
    assert shape_of(footprint).symmetric_difference(expected).area < 0.001 * expected.area


def test_tie_points_of_a_grid_can_come_in_any_order():
    _, rows, cols, lons, lats = bowed_swath()
    order = np.random.default_rng(0).permutation(len(rows))
    assert (footprint_from_grid(rows[order], cols[order], lons[order], lats[order])
            == footprint_from_grid(rows, cols, lons, lats))


def test_footprint_of_a_grid_of_tie_points_stays_small():
    _, rows, cols, lons, lats = bowed_swath(shape=(101, 51))
    footprint = footprint_from_grid(rows, cols, lons, lats)
    assert shapely.get_num_coordinates(shape_of(footprint)) < 100


def _without(index, *arrays):
    return [np.delete(array, index) for array in arrays]


def test_no_grid_footprint_when_a_tie_point_is_missing_from_the_grid():
    _, rows, cols, lons, lats = bowed_swath()
    assert footprint_from_grid(*_without(5, rows, cols, lons, lats)) is None


def test_no_grid_footprint_when_a_tie_point_is_there_twice():
    _, rows, cols, lons, lats = bowed_swath()
    rows[1], cols[1] = rows[0], cols[0]
    assert footprint_from_grid(rows, cols, lons, lats) is None


def test_no_grid_footprint_when_a_tie_point_is_invalid():
    _, rows, cols, lons, lats = bowed_swath()
    lats[3] = np.nan
    assert footprint_from_grid(rows, cols, lons, lats) is None


@pytest.mark.parametrize(("rows", "cols"), [
    ([0, 0, 0, 0], [0, 0, 0, 0]),
    ([0, 0, 0, 0], [0, 1, 2, 3]),
    ([0, 1, 2, 3], [0, 0, 0, 0]),
    ([], []),
])
def test_no_grid_footprint_when_the_tie_points_are_not_on_rows_and_columns(rows, cols):
    lons, lats = [10.0, 11.0, 11.0, 10.0][:len(rows)], [80.0, 80.0, 81.0, 81.0][:len(rows)]
    assert footprint_from_grid(rows, cols, lons, lats) is None
