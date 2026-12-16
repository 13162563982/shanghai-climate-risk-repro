"""Predeclared S2 experiments. Cost endpoints are 2019 CNY per m²."""
import itertools
import json
from pathlib import Path

DEFAULT_K = (0.60, 0.40, 0.25, 0.50)
USES = ("Residence", "Office", "Business", "Industry", "Public service", "Other")
CATEGORIES = ("A_old", "A_new", "B_old", "B_new", "C", "D")
CENTRAL_ADJ = (0.80, 0.90, 0.95, 1.00, 1.05, 1.10)
FX = 6.90838500992901
STANDARD = dict(age="primary", price="rebuild", cap=True, floor_height=3.0,
                residential="center", business="center", modifier=False,
                scale=0.176, kappa=DEFAULT_K, threshold=25.7, half=1.0,
                adj=CENTRAL_ADJ, family="sealed", domain="all")

def scenarios(root):
    result = {}
    def add(key, **params):
        assert key not in result
        result[key] = dict(STANDARD, **params)
    add("primary")
    add("primary_adjusted", modifier=True)
    add("legacy_assets_adjusted", age="legacy", price="legacy", modifier=True)
    add("legacy_assets_direct", age="legacy", price="legacy")
    add("legacyD_rebuild_res", age="legacy", price="legacyD")
    for age in ("legacy", "reverse", "mix"):
        add(f"age_{age}", age=age)
    for price in ("market2019","market_district2019","market_city2019","business9800","oldD9800",
                  "yearbook","office_low","office_high","industrial_low","industrial_high","proxy_low","proxy_high"):
        add(price, price=price)
    for factor in ("residential","business"):
        for level in ("low","high"):
            add(f"{factor}_{level}", **{factor:level})
    add("no_cap",cap=False)
    for h in (2.8,3.3):
        add(f"floor_{h}",floor_height=h)
    for name in ("low","mid","high","nonres"):
        for k in (0,0.25,0.50,0.75,1):
            idx = ("low","mid","high","nonres").index(name)
            ks = list(DEFAULT_K); ks[idx]=float(k)
            add(f"k_{name}_{k:g}",kappa=tuple(ks))
    for k in (0,1):
        add(f"k_all_{k}", kappa=(float(k),)*4)
    for val in (0.1,0.14,0.22,0.30):
        add(f"scale_{val:g}",scale=val)
    sweeps=json.loads((root/"config/sensitivity_sweep.json").read_text(encoding="utf-8-sig"))["sweeps"]
    for record in sweeps:
        name=record["id"]
        if name not in ("TC_IMPACT_V_THRESH","TC_V_HALF_BASE_SCALE") and not name.startswith("V_HALF_ADJ_"):
            continue
        for val in record["values"]:
            if val==record["baseline"]:continue
            if name.startswith("V_HALF_ADJ_"):
                idx=CATEGORIES.index(name[len("V_HALF_ADJ_"):])
                adj=list(CENTRAL_ADJ);adj[idx]=val
                add(f"{name}_{val:g}",adj=tuple(adj))
            else:
                add(f"{name}_{val:g}", **{("threshold" if name=="TC_IMPACT_V_THRESH" else "half"):val})
    for n,(r,b,s,k,a) in enumerate(itertools.product(("low","high"),("low","high"),(.10,.30),(0.,1.),
                                                      ("primary","reverse","legacy","mix")),1):
        add(f"joint_{n:02d}", residential=r,business=b,scale=s,kappa=(k,)*4,age=a)
    for family,age,thr in itertools.product(("sealed","tu"),("primary","reverse"),(23.,25.7,28.5)):
        add(f"matched_{family}_{age}_{thr:g}", family=family,domain="tu_four_uses",age=age,threshold=thr)
    return result
