"""Conditional parametric LR and moving-block pair bootstrap for housing models."""
import math
import numpy as np
from numba import njit, prange
from housing_model import objective, null_fit, hp, LIMITS

@njit
def minimize_local(start,x,y,weight,upper_iter=160):
    # Damped inverse BFGS with a projected descent direction and feasible line search.
    p=np.minimum(np.maximum(start,LIMITS[:,0]),LIMITS[:,1])
    f,g=objective_weight(p,x,y,weight)
    ident=np.eye(6);h=ident/max(1,len(y))
    ok=False
    for step in range(upper_iter):
        pg=g.copy()
        for k in range(6):
            if (p[k]<=LIMITS[k,0]+1e-8 and g[k]>0) or (p[k]>=LIMITS[k,1]-1e-8 and g[k]<0):
                pg[k]=0.
        if np.max(np.abs(pg))<3e-4:ok=True;break
        v=-(h@pg)
        for k in range(6):
            if (p[k]<=LIMITS[k,0]+1e-8 and v[k]<0) or (p[k]>=LIMITS[k,1]-1e-8 and v[k]>0) or pg[k]==0:v[k]=0.
        if np.dot(v,g)>-1e-12:v=-pg/max(1,len(y))
        moved=False
        for direction in range(2):
            a=1.
            for line in range(20):
                q=np.minimum(np.maximum(p+a*v,LIMITS[:,0]),LIMITS[:,1])
                d=q-p
                if np.abs(d).max()>1e-12 and np.dot(d,g)<0:
                    fq,gq=objective_weight(q,x,y,weight)
                    if fq<=f+1e-4*np.dot(d,g):
                        moved=True;break
                a*=.5
            if moved:break
            v=-pg/max(1,len(y));h=ident/max(1,len(y))
        if not moved:ok=np.max(np.abs(pg))/len(y)<.002;break
        dg=gq-g;cv=np.dot(dg,d)
        if cv>1e-12:
            hy=h@dg
            h=h+np.outer(d,d)*((cv+np.dot(dg,hy))/(cv*cv))-(np.outer(d,hy)+np.outer(hy,d))/cv
        old=f;f=fq;p=q;g=gq
        if abs(old-f)<1e-8 and np.max(np.abs(pg))/len(y)<.002:ok=True;break
    return p,f,ok

@njit
def objective_weight(p,x,y,weight):
    # Poisson probability above K is <1.0e-10 for all permitted parameters.
    rate=p[3];K=4
    prob=math.exp(-rate)
    for k in range(1,13):
        prob*=rate/k
        if k>=4 and prob<1e-10: K=k;break
    else:K=12
    base=np.empty(K+1);inv=np.empty(K+1)
    logw=-rate
    for k in range(K+1):
        if k:logw+=math.log(rate/k)
        var=p[2]**2+k*p[5]**2
        base[k]=logw-.5*math.log(2*math.pi*var);inv[k]=1/var
    score=np.zeros(6);loss=0.;expo=np.empty(K+1)
    for i in range(len(y)):
        wi=weight[i]
        if wi==0:continue
        z0=y[i]-p[0]-p[1]*x[i];mx=-1e300
        for k in range(K+1):
            z=z0-k*p[4];expo[k]=base[k]-.5*z*z*inv[k];mx=max(mx,expo[k])
        total=0.
        for k in range(K+1):
            expo[k]=math.exp(expo[k]-mx);total+=expo[k]
        loss-=wi*(math.log(total)+mx)
        for k in range(K+1):
            v=wi*expo[k]/total;z=(z0-k*p[4])*inv[k];s=z*z-inv[k]
            score[0]-=v*z;score[1]-=v*x[i]*z;score[2]-=v*p[2]*s
            score[3]-=v*(k/rate-1.);score[4]-=v*k*z;score[5]-=v*k*p[5]*s
    return loss,score

@njit
def scaled_null(x,y,w):
    n=w.sum();xm=np.dot(w,x)/n;ym=np.dot(w,y)/n
    dd=x-xm
    theta=min(1.5,max(0.,np.dot(w*dd,y-ym)/max(np.dot(w,dd*dd),1e-14)))
    a=ym-theta*xm
    eps=y-a-theta*x
    sig=max(1.e-6,math.sqrt(np.dot(w,eps*eps)/n))
    return np.array([a,theta,sig,0.,0.,0.]),-.5*n*(math.log(2*math.pi*sig*sig)+1.)

@njit
def fast_pair(x,y,w,anchor,alternate):
    null,ll0=scaled_null(x,y,w);unit=max(null[2],1e-5)
    xx=x/unit; yy=y/unit
    best=null.copy();ll_best=ll0;best_ok=False;any_converged=False
    for i in range(3):
        if i==0:
            p=anchor.copy();p[0]/=unit;p[2]/=unit;p[4]/=unit;p[5]/=unit
        elif i==1:
            p=np.array([null[0]/unit,null[1],.8,.08,0.,2.5])
        else:
            extreme = yy-(null[0]/unit+null[1]*xx)
            p=np.array([null[0]/unit,null[1],.85,.03,extreme[np.argmax(np.abs(extreme))],.5])
        result,obj,ok=minimize_local(p,xx,yy,w)
        any_converged=any_converged or ok
        ll=-obj-w.sum()*math.log(unit)
        if ll>ll_best:
            best=result.copy();best[0]*=unit;best[2]*=unit;best[4]*=unit;best[5]*=unit
            ll_best=ll;best_ok=ok
    if ll_best==ll0:best_ok=any_converged
    return null,best,2*(ll_best-ll0),best_ok

@njit(parallel=True)
def resample(x,y,weights,anchor):
    n=len(weights);out=np.zeros((n,14))
    for i in prange(n):
        a,b,lr,ok=fast_pair(x,y,weights[i],anchor,False)
        out[i,:6]=a;out[i,6:12]=b;out[i,12]=lr;out[i,13]=1.0 if ok else 0.0
    return out

@njit(parallel=True)
def lr_trials(draws,first_prices,null,anchor,endweights):
    nreps,n=draws.shape;scores=np.zeros((nreps,2));w=np.ones(n)
    for q in prange(nreps):
        # Simulate prices and all one-sided HP covariates in sequence under H0.
        x=np.empty(n); y=np.empty(n);local_prices=np.empty(n+1)
        segpos=0
        for i in range(n):
            if first_prices[i]>0:
                segpos=0;local_prices[0]=first_prices[i]
            prev=local_prices[segpos];n_lag=segpos+1
            trend=np.dot(endweights[n_lag,:n_lag],local_prices[:n_lag])
            x[i]=math.log(trend/prev)
            y[i]=null[0]+null[1]*x[i]+null[2]*draws[q,i]
            local_prices[n_lag]=prev*math.exp(y[i]);segpos=n_lag
        a,b,lr,ok=fast_pair(x,y,w,anchor,True)
        scores[q,0]=lr;scores[q,1]=1.0 if ok else 0.0
    return scores

def hp_end_weights(n):
    # Symmetric HP smoother: last column equals its last row.
    out=np.zeros((n+1,n+1))
    for k in range(1,n+1):
        rhs=np.zeros(k);rhs[-1]=1.
        out[k,:k]=hp(rhs)
    return out

def moving_block_weights(index,length,n,rng):
    # Jointly resample predictor/return pairs within each contiguous segment.
    # For a segment shorter than requested block length use its whole length.
    ords=index.year.to_numpy()*12+index.month.to_numpy()
    parts=np.split(np.arange(len(ords)),np.flatnonzero(np.diff(ords)!=1)+1)
    arr=np.zeros((n,len(index)))
    for part in parts:
        le=min(length,len(part))
        starts=rng.integers(0,len(part)-le+1,size=(n,math.ceil(len(part)/le)))
        samples=part[(starts[:,:,None]+np.arange(le)).reshape(n,-1)[:,:len(part)]]
        for i in range(n):arr[i]+=np.bincount(samples[i],minlength=len(index))
    return arr

