# Shanghai typhoon risk | R06.1 source release (v2.1.0)

*How storm catalogues shape typhoon risk estimates for buildings and housing in Shanghai*

This repository contains the research software and verification scripts for the R06.1 revision. The corrected flood routing code, alternative wind-field checks, storm-catalogue comparisons and revisions to the climate and housing index analyses are included. The main manuscript classifies its results as conditional model estimates.

## What can be run

Use Python 3.11 or later. In a fresh checkout:

```text
python -B check.py
```

This verifies the public source inventory and compiles the Python files. It does not recalculate the paper's numbers from a source-only checkout.

The R06.1 reviewer archive is managed separately. If it has been provided to you through an authorised review channel, you can run:

```text
python -B check.py --reviewer-zip /path/to/R06_1_reviewer.zip
```

Alternatively, open the extracted reviewer archive and run `python -B verify.py`. Run `python -B cri/verify_cri.py` there to reconstruct the historical CRI from its processed components. See [verification scope](reviewer/SCOPE.md) and [source access](DATA_SOURCES.md).

`science/` documents the author-side workflow, including steps that require separately obtained hazard, exposure or housing inputs. Start with [SCIENCE.md](SCIENCE.md). Public code does not imply access to commercial listings, building records, third-party grids or other inputs.

## Version and sharing

Use the v2.1.0 tag with the R06.1 manuscript. The prior v2.0.27 release used an earlier routing algorithm and contains historical material subject to access and reuse limitations. It is not the review archive for R06.1. Release v2.1.0 contains no reviewer ZIP, raw source datasets, or numeric verification inputs. It does not withdraw prior downloads or alter historical Git objects.

See [LICENSE](LICENSE) for the scope of the software licence and [map credits](provenance/open_maps/MAP_SOURCES.md) for the separate data terms.

