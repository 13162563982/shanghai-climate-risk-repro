"""Table U27. Run after extraction, Python 3.11+, standard library."""
from pathlib import Path
import runpy,math,statistics as st,csv,sys
D=Path(__file__).resolve().parent
root=D.parent
pair=runpy.run_path(str(root/'pairing/verify_pairing.py'))
rho,permute,rows,save,ranks=[pair[k] for k in ('rho','permute','rows','save','ranks')]
def vec(rs,k):return [float(r[k]) for r in rs]
def delta(v):return [math.log(b/a) for a,b in zip(v,v[1:])]
def detrend(x):
 m,b=st.linear_regression(range(len(x)),x)
 return [a-(m*i+b) for i,a in enumerate(x)]
def summarize(a,b,c,h,t,old=False):
 if old:
  # Equivalent to the second row of the two-dimensional Cholesky map.
  r=st.correlation(a,b)
  y=[t*x+math.sqrt((1-t*t)/(1-r*r))*(z-r*x) for x,z in zip(a,b)]
  ix=[None]*len(a)
  for i,j in zip(sorted(range(len(a)),key=y.__getitem__),sorted(range(len(a)),key=b.__getitem__)):ix[i]=j
 else:ix=permute(a,b,t)
 assert sorted(ix)==list(range(len(c)))
 actual=rho(a,[b[i] for i in ix])
 if not old:assert abs(actual-t)<=.00101
 e=[h[i] for i in ix]
 joint=[math.sqrt(i*j) for i,j in zip(c,e)]
 lo,med,hi=st.quantiles(joint,n=10,method='inclusive')[::4]
 z1,z2=(st.quantiles(q,n=10,method='inclusive')[-1] for q in (c,e))
 return dict(target=t,achieved=actual,error=actual-t,endpoint=rho(c,e),p10=lo,median=med,p90=hi,both=sum(i>z1 and j>z2 for i,j in zip(c,e)))
def write(out):
 out=Path(out);out.mkdir(parents=True,exist_ok=True)
 q=list(rows(D/'monthly.csv'))
 assert [r['month'] for r in q]==[f'{2011+(11+i)//12}-{(11+i)%12+1:02}' for i in range(145)]
 x,y=vec(q,'current_c'),vec(q,'current_h')
 hist=[]
 for name,a,b in [('early',vec(q,'early_c'),vec(q,'early_h')),('submitted',vec(q,'submitted_c'),vec(q,'submitted_h')),('current',x,y),('pre',x[:97],y[:97]),('period',x[97:],y[97:]),('detrended',detrend(x),detrend(y)),('changes',delta(x),delta(y)),('alternative',x,vec(q,'alt_h'))]:
  hist.append(dict(series=name,n=len(a),rho=rho(a,b),pearson=st.correlation(a,b)))
 targ={r['series']:r['rho'] for r in hist}
 assert round(hist[0]['pearson'],3)==.358 and round(targ['submitted'],6)==.323126
 save(out/'dependence_history.csv',hist)
 prior=list(rows(D/'submitted.csv'));old=[]
 for sc in ['baseline','ssp245','ssp585']:
  q=[r for r in prior if r['scenario']==sc]
  assert len(q)==500
  for t in [.358,targ['submitted']]:
   old.append(dict(scenario=sc,**summarize(*[vec(q,k) for k in ['cbar_rank','hbar_rank','cend','hend']],t,True)))
 assert [round(r['achieved'],6) for r in old[::2]]==[.328388,.341388,.341379]
 save(out/'dependence_submitted.csv',old)
 pre={(int(r['seed']),int(r['path'])):float(r['hbar']) for r in rows(D/'pre.csv')}
 ends={(int(r['seed']),int(r['path'])):float(r['HSI']) for r in rows(root/'housing/simulated.csv') if r['case']=='exclude'}
 controls={(int(r['seed']),r['case']):r for r in rows(root/'housing/rematched.csv')}
 draws={}
 for r in rows(root/'pairing/simulated.csv'):
  k=(int(r['seed']),r['scenario']);q=draws.setdefault(k,[])
  q.append(r);assert int(r['path'])==len(q)
 tests=[('grid'+str(i),i) for i in [0,.2,.358,.6,.8]]+list(targ.items())[1:]
 results=[];cross=[];lookup={}
 for (seed,s),q in sorted(draws.items()):
  assert len(q)==1000
  for n in (500,1000):
   a,b,c,h=[vec(q[:n],k) for k in ['cbar','hbar','cend','hend']]
   for fit in ['full','exclude']:
    if fit=='exclude':
     b,h=[[v[seed,i] for i in range(1,n+1)] for v in (pre,ends)]
    for label,t in tests:
     if fit=='exclude' and label not in ('current','pre'):continue
     z=summarize(a,b,c,h,t)
     key=seed,n,fit,label
     if s=='baseline':lookup[key]=z['median']
     change=100*(z['median']/lookup[key]-1)
     if n==1000 and label=='current' and s!='ssp245':
      assert abs(z['median']-float(controls[seed,fit]['ref' if s=='baseline' else 'high']))<1e-5,(seed,fit,s,z)
     row=dict(seed=seed,n=n,scenario=s,fit=fit,rule=label,**z,contrast=change)
     if fit=='full':results.append(row)
     if label in ('current','pre'):cross.append(row)
 assert len(results)==360 and len(cross)==120
 assert max(abs(r['error']) for r in results if r['rule']=='current')<.0005
 save(out/'dependence_scan.csv',results);save(out/'dependence_cross.csv',cross)
if __name__=='__main__':write(root/'recomputed')