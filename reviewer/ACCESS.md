# Data access and replication boundaries

The included data are numerical research outputs, derived indicator inputs and transcribed official amounts. The file manifest binds them to this version. The provider records used in preprocessing are distinct from the files in this archive. See sources.csv and Supplementary Table U12 for source identifiers and data products. Years with no usable Shanghai surge amount are blank in data/bulletin.csv. The source_locator column quotes Chinese table or section identifiers.

* Wind and track evaluation used NOAA IBTrACS v4r01 (https://doi.org/10.25921/82ty-9e16) and NOAA station-year files (https://www.ncei.noaa.gov/pub/data/noaa/). Use the specified version and storm IDs. Current updates to an archive may change membership.
* Examples of local flood evidence are Tu et al. (https://doi.org/10.5194/nhess-23-3247-2023), Ke (2014), Table 4.7, and the marine disaster bulletins at https://www.mnr.gov.cn/sj/sjfw/hy/gbgg/zghyzhgb/. Only facts on sector-wide losses or room counts are tabulated. Neither reported amount identifies a single-peril repair expense for the mapped buildings.
* Obtain FABDEM V1-2 from the University of Bristol (https://doi.org/10.5523/bris.s5hqmjcdj8yo2ibzi9b4ew3sn) under CC BY-NC-SA 4.0 (https://creativecommons.org/licenses/by-nc-sa/4.0/). The provider directs commercial-use enquiries to fabdem@fathom.global. No source tile, resampled elevation grid or building-level routing data are redistributed. The research results carry no licence to reuse any third-party source product. Obtain WorldCover 2021 v200 under CC BY 4.0 from https://doi.org/10.5281/zenodo.7254221. Consult OpenStreetMap copyright and ODbL at https://www.openstreetmap.org/copyright. Obtain district assignment geometry GS(2024)0650 under its provider's terms from https://cloudcenter.tianditu.gov.cn/administrativeDivision. Neither this vector file nor an older practice-only township file is distributed.
* The station-based interpolated temperature grids were obtained as provider-processed grids. Open GSOD observations at https://www.ncei.noaa.gov/data/global-summary-of-the-day/archive/ do not guarantee exact reproduction of that interpolation. The Shanghai monthly listing series and district prices came through https://www.gotohui.com/ and community records from https://shanghai.anjuke.com/. Separate provider access and matching versions are required. No individual quotations, residential addresses, raw building records, provider temperature rasters or vendor packages are included. The legacy Amap POI files have no role in these checks.
* Processed monthly indicators, district summaries and model event amounts permit the stated calculations without those source files. The program does not independently validate geocoding, imputation, hazard simulation, numerical hydrodynamics or original price fits. No access to an exact historical provider snapshot is guaranteed. This archive has no licensing effect on third-party material. No repository identifier for an unpublished release is implied.

The Huangpu addendum contains annual aggregate loss estimates and no terrain routes, building records or private depth-survey observations.

Table U19 uses aggregate simulation results and the existing paired endpoints. No source records were added.

The U20 additions are aggregate counts and index rank statistics. No building records, quotes or provider files are included.

U21 adds model-generated path summaries and random permutation indices only. No price histories or building data.

U22 adds district loss aggregates and a CC BY 4.0 adaptation of the Liang et al. tables. See levels/README.md for full attribution.

U23 uses city-level event aggregates and a CC BY 4.0 extract from Cui et al. (2026), CFDID v1.1. See transfer/README.md for source tables and limits.

U24 uses reconstructed annual summaries, official bulletin locators and local wind reports. See trace/README.md for source tables and limits.

U25 uses dimensionless index factors and paired endpoints. See drivers/README.md for source tables and limits.

U26 uses derived indices, fitted bootstrap parameters and simulated endpoints. See housing/README.md for source tables and limits.

U27 uses processed indices, ranks, simulated means and endpoints. See dependence/README.md for source tables and limits.

U28 uses derived tail series, processed indices, ranks and simulated paths. See composite/README.md for source tables and limits.

U29 uses city-level submitted-model outputs and event-by-district increments in the revised stage stress. See interaction/README.md for source tables and limits.

U30 starts from modelled district-event losses and city event stage and wet-count summaries. No raw terrain, buildings, or prices are included.

U31 starts from earlier simulated city EALs and current district EALs. No raw terrain, buildings, or prices are included.

U32 and U33 use model settings and derived index and scenario data. No raw terrain, buildings, or prices are included.

See [the product access table](comparison/access.csv) for excluded inputs, alternatives and source-specific limits. Use only the current release. The superseded deposit is withdrawn. Some historical objects may remain accessible outside the current history. Do not redistribute earlier files.
