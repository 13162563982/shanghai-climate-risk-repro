from pathlib import Path
import numpy as np,pandas as pd,geopandas as gp,rasterio as rio,zipfile,hashlib,json
from rasterio.features import rasterize
from rasterio.windows import from_bounds
J=Path(__file__).absolute().parent;R=J.parents[3];D=J/'sources';L=R/'portable/legacy'
A=L/'planner-executor-documentations/manifests/S2-direct-R01/assets'
a=pd.read_parquet(A/'assets.parquet')
ad=gp.read_file(next((L/'data').rglob('*0650.shp'))).to_crs('ESRI:54009').sort_values('县').reset_index(drop=True)
out=pd.DataFrame({'district':ad['县']})
for k,tag in [('S','surface'),('H','gross')]:
 total=np.zeros(16);valid=np.zeros(16);nc=np.zeros(16)
 for i in [30]:
  p=next(D.glob(f'GHS_BUILT_{k}_*C{i}.zip'))
  assert hashlib.sha256(p.read_bytes()).hexdigest()==json.loads(Path(str(p)+'.json').read_text())['sha256']
  with zipfile.ZipFile(p) as z:z.extract(p.stem+'.tif',D)
  with rio.open(D/(p.stem+'.tif')) as f:
   assert ad.crs==f.crs
   b=from_bounds(*ad.total_bounds,transform=f.transform)
   win=rio.windows.Window(int(b.col_off)-2,int(b.row_off)-2,int(b.width)+5,int(b.height)+5).intersection(rio.windows.Window(0,0,f.width,f.height))
   x=f.read(1,window=win,masked=True)
   mask=rasterize(zip(ad.geometry,np.arange(1,17)),out_shape=x.shape,transform=f.window_transform(win))
   good=(mask>0)&~np.ma.getmaskarray(x)
   assert x[good].min()>=0 and (k=='S' or x[good].max()<255)
   nc+=np.bincount(mask.ravel(),minlength=17)[1:]
   total+=np.bincount(mask[good],weights=x.data[good],minlength=17)[1:]
   valid+=np.bincount(mask[good],minlength=17)[1:]
 out[tag]=total*(10000 if k=='H' else 1);out[tag+'_valid']=valid;out[tag+'_cells']=nc
assert abs(out.surface_cells.sum()*1e4/ad.area.sum()-1)<.003
a=a[np.load(J/'flags.npz')['inside']]
out['roof']=a.groupby('district').footprint.sum().to_numpy()
out['volume']=(a.footprint*a.Height.fillna(3)).groupby(a.district).sum().to_numpy()
print(out.to_string(index=False));print(out.sum(numeric_only=True))
out.to_csv(J/'region.csv',index=False)


