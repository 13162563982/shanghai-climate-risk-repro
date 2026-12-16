"""Causal monthly housing inputs and conditional Gaussian/compound-Poisson models."""
from pathlib import Path
import os
import math
import numpy as np
import pandas as pd
from numba import njit, prange
from scipy.linalg import solveh_banded
from scipy.optimize import minimize
from scipy.stats import norm, poisson
from openpyxl import load_workbook

STAGE = Path(__file__).resolve().parents[1]
ROOT = STAGE.parents[2]
OUT = Path(os.environ.get("S5_OUT", str(STAGE))).resolve()
HSI = OUT / "hsi"
FIG = OUT / "figures"
HSI.mkdir(exist_ok=True, parents=True)
FIG.mkdir(exist_ok=True, parents=True)
PRICE = ROOT / "data/Exposure_data/房屋/2011-2025年上海逐月二手房房价数据/excel格式的数据/上海全市二手房价.xlsx"
NAMES = ["drift", "theta", "sigma", "lambda", "mu_jump", "sigma_jump"]
ORIGINS = [("2023-12-01",False),("2023-12-01",True),("2025-06-01",False),("2025-06-01",True)]
BASE_SEED = 42
LIMITS = np.array([[-3.,3.],[0.,1.5],[.08,4.],[.00001,.5],[-12.,12.],[.05,12.]])
K_MAX = 11

def read_prices():
    wb=load_workbook(PRICE,read_only=True,data_only=True)
    rows=list(wb.active.values);wb.close()
    header, values=rows
    assert values[0]=="上海市" and values[2]=="上海市" and header[-1]=="2025-07" and values[-1] is None
    s=pd.Series(values[4:-1],index=pd.to_datetime(header[4:-1]),dtype=float,name="price")
    assert len(s)==174 and s.index.equals(pd.date_range("2011-01-01",periods=174,freq="MS")) and s.gt(0).all()
    return s

def hp(values):
    x=np.asarray(values,dtype=float)
    if len(x)<3: return x.copy()
    # Pack main and two lower diagonals of I + lambda D2'D2.
    n=len(x)
    d=np.ones(n-2)
    ab=np.zeros((3,n));ab[0]=1+129600*np.convolve(d,[1,4,1])
    ab[1,:n-1]=-259200*np.convolve(d,[1,1])
    ab[2,:n-2]=129600.
    return solveh_banded(ab,x,lower=True,check_finite=False)

def features(prices, exclude=False, bilateral=False):
    series=prices.copy()
    if exclude: series.loc["2020":"2023"]=np.nan
    f=pd.DataFrame({"price":series});f["trend"]=np.nan
    # HP and all lagged features reset across excluded or missing months.
    for _,s in series.dropna().groupby(series.isna().cumsum().loc[series.notna()]):
        vals=s.to_numpy()
        f.loc[s.index,"trend"]=hp(vals) if bilateral else [hp(vals[:i+1])[-1] for i in range(len(vals))]
        f.loc[s.index,"r"]=np.log(s).diff()
        f.loc[s.index,"vol"]=np.log(s).diff().rolling(12,min_periods=6).std()
        f.loc[s.index,"x"]=np.log(f.loc[s.index,"trend"]/s).shift()
        f.loc[s.index,"trend_change"]=np.log(f.loc[s.index,"trend"]).diff()
    f["gap"]=(f.price/f.trend-1).abs()
    return f

@njit
def null_fit(x,y):
    xm=np.mean(x); ym=np.mean(y); dx=x-xm
    theta=min(1.5,max(0.,np.dot(dx,y-ym)/max(np.dot(dx,dx),1e-12)))
    drift=ym-theta*xm
    eps=y-drift-theta*x
    sigma=np.sqrt(max(1.e-12,np.mean(eps*eps)))
    ll=-len(y)*.5*(np.log(2*math.pi*sigma*sigma)+1.)
    return np.array([drift,theta,sigma,0.,0.,0.]),ll

@njit
def objective(p,x,y):
    a,b,s,rate,mu,sj=p
    # Conditional means and inverse variances for the twelve Poisson components.
    var=s*s+np.arange(K_MAX+1)*sj*sj
    inv=1./var
    weights=np.zeros(K_MAX+1)
    weights[0]=-rate
    for k in range(1,K_MAX+1):weights[k]=weights[k-1]+math.log(rate/k)
    base=weights-.5*np.log(2*math.pi*var)
    grad=np.zeros(6); loss=0.
    expo=np.empty(K_MAX+1)
    for i in range(len(y)):
        r=y[i]-a-b*x[i];largest=-1.e300
        for k in range(K_MAX+1):
            z=r-k*mu;expo[k]=base[k]-.5*z*z*inv[k];largest=max(largest,expo[k])
        total=0.
        for k in range(K_MAX+1):
            expo[k]=math.exp(expo[k]-largest);total+=expo[k]
        loss-=math.log(total)+largest
        for k in range(K_MAX+1):
            post=expo[k]/total;z=(r-k*mu)*inv[k]
            v=z*z-inv[k]
            grad[0]-=post*z; grad[1]-=post*x[i]*z; grad[2]-=post*s*v
            grad[3]-=post*(k/rate-1);grad[4]-=post*k*z;grad[5]-=post*k*sj*v
    return loss,grad

def fit(x,y,starts=3):
    null,ll0=null_fit(x,y);unit=max(null[2],1e-5);xx=x/unit;yy=y/unit
    nscaled= null.copy();nscaled[0]/=unit;nscaled[2]/=unit
    resid=yy-nscaled[0]-nscaled[1]*xx
    flag=np.abs(resid)>2.0
    if flag.sum()>=2:
        m=np.clip(resid[flag].mean(),-5,5); sj=np.clip(resid[flag].std(),.4,5)
    else:m,sj=0.,2.5
    points=[(m,sj,.08),(0.,2.,.15),(-2.1,1.2,.07),(2.,1.,.07)]
    estimates=[]
    for mean,scale,rate in points[:starts]:
        p=np.array([nscaled[0],nscaled[1],.75,rate,mean,scale])
        result=minimize(objective,p,args=(xx,yy),method="L-BFGS-B",jac=True,bounds=LIMITS,
                        options={"ftol":1e-10,"gtol":1e-5,"maxiter":170,"maxls":35})
        estimates.append(result)
    best=min(estimates,key=lambda r:r.fun);p=best.x.copy();p[[0,2,4,5]]*=unit
    ll=-best.fun-len(y)*np.log(unit)
    if ll<ll0:return null,null.copy(),ll0,ll0,False
    stable=bool(best.success and p[3]>1.05*LIMITS[3,0] and p[3]<.49999)
    return null,p,ll0,ll,stable

def conditional_quantiles(p,x,alpha=(.1,.9)):
    r,theta,s,rate,m,sj=p;loc=r+theta*x
    if rate==0:return loc+norm.ppf(alpha)*s
    from scipy.optimize import brentq
    k=np.arange(K_MAX+1);weights=poisson.pmf(k,rate);sig=np.sqrt(s*s+k*sj*sj)
    lower=loc+min(k*m-14*sig);upper=loc+max(k*m+14*sig)
    return np.array([brentq(lambda t:np.dot(weights,norm.cdf((t-loc-k*m)/sig))-q,lower,upper) for q in alpha])

def nll_one(p,x,y):
    if p[3]==0:return -norm.logpdf(y,loc=p[0]+p[1]*x,scale=p[2])
    return objective(p,np.array([x]),np.array([y]))[0]

def sessions(prices,origin,excluded):
    f=features(prices.loc[:origin],excluded)
    t=f.dropna(subset=["x","r"])
    return f,t,t.x.to_numpy(),t.r.to_numpy()

def draw_prices(p,last_price,last_trend,trend_growth,nsteps,npaths=1000,rate_multiplier=1):
    # Every scenario uses matching innovation streams. Poisson inverse CDF gives
    # common uniforms across jump-rate contrasts; Gaussian aggregate is exact for n jumps.
    spawn=np.random.SeedSequence([BASE_SEED,501]).spawn(3)
    e=np.random.default_rng(spawn[0]).standard_normal((npaths,nsteps))
    u=np.random.default_rng(spawn[1]).random((npaths,nsteps))
    j=np.random.default_rng(spawn[2]).standard_normal((npaths,nsteps))
    rate=p[3]*rate_multiplier
    n=poisson.ppf(u,rate).astype(int) if rate else np.zeros_like(u,dtype=int)
    logp=np.full(npaths,np.log(last_price));lt=np.log(last_trend)
    lr=np.empty_like(e);prices=np.empty_like(e);gap=np.empty_like(e)
    for t in range(nsteps):
        lr[:,t]=p[0]+p[1]*(lt-logp)+p[2]*e[:,t]+p[4]*n[:,t]+p[5]*np.sqrt(n[:,t])*j[:,t]
        logp+=lr[:,t];lt+=trend_growth
        prices[:,t]=np.exp(logp);gap[:,t]=np.abs(np.expm1(logp-lt))
    return prices,gap,lr

