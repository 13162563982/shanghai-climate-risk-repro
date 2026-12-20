# Reviewer verification source (R06.1)

This directory provides Python source for the R06.1 processed-input verification modules. The public GitHub release excludes the data inputs, manifests for those inputs, and the reviewer ZIP. See [SCOPE.md](SCOPE.md) and [ACCESS.md](ACCESS.md).

If you already have access to the corresponding reviewer ZIP through the review process, extract it to a writable directory and run `python -B verify.py` from the extracted ZIP root. To rebuild the historical climate risk index from the processed monthly components, run `python -B cri/verify_cri.py` there. These calculations do not regenerate the hazard fields, building data or price model.

