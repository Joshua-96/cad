# Input data (not in git)

Download into this folder:

| File | Source |
|---|---|
| `etopo_3min.nc` | ETOPO1 via NOAA ERDDAP, every 3rd sample, 60°S–90°N: `https://coastwatch.pfeg.noaa.gov/erddap/griddap/etopo180.nc?altitude%5B(-60):3:(90)%5D%5B(-180):3:(180)%5D` |
| `etopo.nc` | same, every 6th sample: `...etopo180.nc?altitude%5B(-60):6:(90)%5D%5B(-180):6:(180)%5D` |
| `ne_50m_admin_0_countries.geojson`, `ne_50m_lakes.geojson`, `ne_50m_rivers_lake_centerlines.geojson`, `ne_10m_admin_1_states_provinces.geojson` | Natural Earth: `https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/<name>.geojson` |
