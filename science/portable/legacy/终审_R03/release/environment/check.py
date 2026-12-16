from pathlib import Path
import json,sys
import numpy,pandas,scipy,geopandas,shapely,numba,pyproj,rasterio,fiona,h5py,netCDF4,climada,pyarrow,statsmodels
from importlib import metadata
names="numpy pandas scipy geopandas shapely numba pyproj rasterio fiona h5py netCDF4 climada pyarrow statsmodels".split()
print(json.dumps({"executable":sys.executable,"versions":{n:metadata.version(n) for n in names},"epsg":pyproj.CRS.from_epsg(32651).name},indent=2))
