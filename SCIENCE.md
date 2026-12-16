# Scientific code guide

The public checks are run at the root with `python -B check.py`. The folders below preserve relative paths for inspecting the Windows author calculation. They are not a complete clone of the private data environment. Full raw regeneration is outside the tested public workflow.

| Relative to science | Coverage |
| --- | --- |
| programs/upgrade_wind_cache.py, upgrade_wind.py, upgrade_r34.py | Wind-field generation, station comparisons and radius support |
| programs/upgrade_inundation.py, upgrade_water*.py, upgrade_jinshan.py | Terrain connectivity, water levels and controlled hydraulic checks |
| programs/upgrade_vulnerability.py, upgrade_losses.py | Four-use valuation, physical depth, affected floors and compound losses |
| programs/upgrade_summarize.py, upgrade_factorial.py, upgrade_robustness.py | Period weights, shares, rankings and sensitivity design |
| programs/upgrade_index_model.py, index_closure.py | Climate, housing and joint projections and historical diagnostics |
| model_upgrade/finalization/numeric | Additional coupling and river sensitivity analysis source |
| model_upgrade/finalization/maps/figure1_open_terrain | Author-created ETOPO-based study-area figure. The original figure files are provided for inspection. |
| portable/legacy | Earlier study modules used by the upgraded analysis, including index kernels and exposure support |
| portable/legacy/终审_R03/release/environment | Windows x64 conda and pip locks for the author environment |

The Windows author environment uses Python 3.11 and CLIMADA 6.1.0. Optional hydraulic wheels and their source links are listed in the upgrade register. No third-party installers or source files are mirrored. Use the conda explicit lock and hash-pinned pip requirements in an isolated Windows environment only when reviewing the scientific source. These dependencies are unnecessary for the public checks.

The author-only driver is `science/reproduce.py --offline --upgrade`. The driver requires the full private directory layout, the manifests of separately supplied inputs, scientific resources, installed geospatial data and the archived commercial data vintages. Those files are deliberately absent. Merely fetching the optional upstream files will not provide that archive. No command in the public verifier invokes this driver.

The old local shoreline file, D20, has been superseded by the OSM-based shoreline. D22 and D23 were unused POIs. None is distributed. For data needing permission, consult the publisher and request the named vintage and relevant license directly. The exact transformed files may no longer be supplied. Software versions, catalogue settings and physical inputs should not be changed solely to match a headline result.
