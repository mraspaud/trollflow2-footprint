# trollflow2-footprint

A [trollflow2](https://github.com/pytroll/trollflow2) plugin that adds the footprint of the data,
in a projection of your choice, to the messages trollflow2 publishes.

It is meant for data kept in satellite projection (not resampled), such as SAR scenes, that is then
catalogued from the messages (for example with [pytroll-db](https://github.com/pytroll/pytroll-db))
and served by [sat-wms](https://github.com/mraspaud/sat-wms) from MongoDB. With the footprint
precomputed in the working projection of the server, finding the files covering a map tile is a
plain numeric comparison, and nothing has to be computed in longitudes and latitudes around the poles.

## What it adds

Each published message gets a `footprint` block:

```json
"footprint": {
  "crs": "EPSG:3575",
  "minx": -233478.0, "miny": -918305.0, "maxx": 222914.0, "maxy": -373414.0,
  "geometry": "POLYGON ((-233478 -547935, -1403 -373414, 222914 -741718, ...))"
}
```

- `crs`: the projection of the footprint.
- `minx`, `miny`, `maxx`, `maxy`: its bounds.
- `geometry`: its shape as WKT, simplified to a handful of vertices (within 100 m of the full outline).

The footprint comes from, in this order:

1. the ground control points of the data, when the satpy reader provides them (the SAR readers do):
   the points are projected, and their concave hull is taken;
2. the `boundary` of the input message (a GeoJSON polygon in longitudes and latitudes), with its
   corners joined by great circles.
3. the outline of the grid of the data, for geocoded products that are on a map projected grid
   (TerraSAR-X or PAZ GEC products for example). The data does not usually fill its grid, so this
   footprint can be larger than the data.

When neither is available, a warning is logged and the message is published without a footprint.

## Usage

Install the package in the environment running trollflow2:

```bash
pip install git+https://github.com/mraspaud/trollflow2-footprint
```

Add the plugin to the workers, after `resample` and before the `FilePublisher`:

```yaml
product_list:
  footprint:            # optional, these are the defaults
    crs: EPSG:3575
    hull_ratio: 0.95    # 1 is the convex hull, lower values follow the points more closely
  areas:
    null:
      areaname: satproj
      products:
        ...

workers:
  - fun: !!python/name:trollflow2.plugins.create_scene
  - fun: !!python/name:trollflow2.plugins.load_composites
  - fun: !!python/name:trollflow2.plugins.resample
  - fun: !!python/name:trollflow2_footprint.add_footprint
  - fun: !!python/name:trollflow2.plugins.save_datasets
  - fun: !!python/object:trollflow2.plugins.FilePublisher {port: 10009, nameservers: false}
```

The footprint is stored in the `extra_metadata` of each area, which the file publisher copies into
the messages. Any `extra_metadata` you already have is kept.

The footprint describes the scene the files of an area are written from. It is only right for data
that is not resampled: for an area the data is resampled to, it would still be the footprint of the
input scene.

## Using the functions directly

```python
from trollflow2_footprint import footprint_from_boundary, footprint_from_extent, footprint_from_points

footprint = footprint_from_points(lons, lats, crs="EPSG:3575")
footprint = footprint_from_boundary(geojson_polygon, crs="EPSG:3575")
footprint = footprint_from_extent((minx, miny, maxx, maxy), "EPSG:32634", crs="EPSG:3575")
```

## Development

```bash
uv sync
uv run pytest
uv run ruff check .
```
