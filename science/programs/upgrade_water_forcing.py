"""Site-resolved diagnostic water levels derived from IBTrACS tracks.

The analytical pressure and wind terms are mapped to a shoreline site hourly
(or at the supplied track time step). All water levels are anomalies in metres.
A time of maximum is selected independently at each site.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from pyproj import Geod

GEOD = Geod(ellps="WGS84")
RHO_AIR = 1.225
RHO_WATER = 1025.
GRAVITY = 9.81
HOLLAND_SHAPE = 1.5
REGIONAL_SITE = {"name": "Shanghai_reference", "lat": 31.23, "lon": 121.47,
                 "shore_normal_east": -1.0, "shore_normal_north": 0.0}


def _convert(values, unit, units, label):
    name = str(unit).strip().lower()
    if name not in units:
        raise ValueError(f"Unsupported {label} unit {unit!r}")
    return values.astype(float) * units[name]


def _sites(sites):
    sites = list(sites)
    names = [str(site["name"]) for site in sites]
    lat = np.array([site["lat"] for site in sites], dtype=float)
    lon = np.array([site["lon"] for site in sites], dtype=float)
    east = np.array([site["shore_normal_east"] for site in sites], dtype=float)
    north = np.array([site["shore_normal_north"] for site in sites], dtype=float)
    length = np.hypot(east, north)
    if (len(names) == 0 or len(names) != len(set(names)) or np.any(length <= 0)
            or not np.isfinite(np.stack((lat, lon, east, north))).all()):
        raise ValueError("Require unique sites with finite coordinates and nonzero normals")
    return names, lat, lon, east / length, north / length


def _stage_arrays(track, site_arrays, factor, shelf_depth_m, shelf_length_m):
    names, latitude, longitude, normal_east, normal_north = site_arrays
    centre_lat, site_lat = np.broadcast_arrays(track.lat.values[:, None], latitude[None, :])
    centre_lon, site_lon = np.broadcast_arrays(track.lon.values[:, None], longitude[None, :])
    _, back_azimuth, radius = GEOD.inv(centre_lon.copy(), centre_lat.copy(),
                                      site_lon.copy(), site_lat.copy())
    # Direction of the outgoing radial vector in the local tangent plane at the site.
    radial_angle = np.deg2rad(back_azimuth + 180.)
    hemisphere = np.where(centre_lat >= 0., 1., -1.)
    tangent_east = -np.cos(radial_angle) * hemisphere
    tangent_north = np.sin(radial_angle) * hemisphere
    wind = _convert(track.max_sustained_wind.values[:, None],
                    track.attrs.get("max_sustained_wind_unit"),
                    {"kn": .514444, "kt": .514444, "kts": .514444, "knot": .514444,
                     "knots": .514444, "m/s": 1., "m s-1": 1., "ms-1": 1.}, "wind")
    radius_var = track.get("radius_max_wind")
    if radius_var is None:
        radius_of_max_wind = np.full((len(track.time), 1), 50000.)
        rmax_source = np.zeros_like(radius_of_max_wind, dtype=bool)
    else:
        converted = _convert(radius_var.values[:, None], track.attrs.get("radius_max_wind_unit") or "nmi",
                             {"nmi": 1852., "nm": 1852., "nautical_mile": 1852.,
                              "nautical miles": 1852., "km": 1000., "m": 1.}, "Rmax")
        rmax_source = np.isfinite(converted) & (converted > 0)
        radius_of_max_wind = np.where(rmax_source, converted, 50000.)
    pc = track.central_pressure.values[:, None].astype(float)
    pe = track.get("environmental_pressure", track.get("penv"))
    if pe is None:
        raise ValueError(f"{track.attrs.get('sid')}: environmental pressure field absent")
    pressure = np.maximum(pe.values[:, None] - pc, 0.) * 100.
    valid = np.isfinite(wind) & (wind > 0) & np.isfinite(pressure)
    ratio = np.minimum((radius_of_max_wind / np.maximum(radius, 1.)) ** HOLLAND_SHAPE, 745.)
    wind_site = wind * factor * np.sqrt(ratio * np.exp(1. - ratio))
    drag = np.minimum((.75 + .067 * wind_site) * 1e-3, .0025)
    fetch = np.minimum(shelf_length_m, 3. * radius_of_max_wind)
    scalar_setup = (RHO_AIR / RHO_WATER) * drag * wind_site ** 2 * fetch / (GRAVITY * shelf_depth_m)
    normal_projection = tangent_east * normal_east[None, :] + tangent_north * normal_north[None, :]
    signed_setup = scalar_setup * normal_projection
    pressure_stage = pressure * (-np.expm1(-ratio)) / (RHO_WATER * GRAVITY)
    # Retain signed sea-level anomalies. They can become negative with offshore flow.
    return {key: np.where(valid, value, np.nan) for key, value in (
        ("distance_m", radius), ("wind_mps", wind_site), ("normal_projection", normal_projection),
        ("ib_m", pressure_stage), ("scalar_setup_m", scalar_setup), ("signed_setup_m", signed_setup),
        ("scalar_stage_m", pressure_stage + scalar_setup), ("meteorological_m", pressure_stage + signed_setup),
        ("rmax_m", radius_of_max_wind), ("rmax_provided", rmax_source))}


def hourly_stage(track, sites, factor=1., *, shelf_depth_m=55., shelf_length_m=550000.):
    """Return the components at every supplied track timestamp and shore site."""
    site_arrays = _sites(sites)
    names = site_arrays[0]
    data = _stage_arrays(track, site_arrays, factor, shelf_depth_m, shelf_length_m)
    return pd.DataFrame(
        {key: value.ravel() for key, value in data.items()},
        index=pd.MultiIndex.from_product([pd.to_datetime(track.time.values, utc=True), names],
                                         names=["utc", "station"])).reset_index()


def event_stage(tracks, sites, factor=1., *, components=False, shelf_depth_m=55., shelf_length_m=550000.):
    """Return event-maximum meteorological anomaly [m] by event key and site.

    Hourly calculations use the supplied timesteps unchanged. Site normals point
    from water to land. Signed wind stress uses the component of the tangent wind
    vector along the site normal. Missing forcings stay missing.
    """
    if not np.isfinite(factor) or factor <= 0 or shelf_depth_m <= 0 or shelf_length_m <= 0:
        raise ValueError("Positive wind factor, shelf depth and shelf length are required")
    site_arrays = _sites(sites)
    names = site_arrays[0]
    event_ids, stages, time_data = [], [], []
    iterable = tracks.data if hasattr(tracks, "data") and not hasattr(tracks, "columns") else tracks
    for track in iterable:
        key = str(track.attrs["sid"])
        event_ids.append(key)
        data = _stage_arrays(track, site_arrays, factor, shelf_depth_m, shelf_length_m)
        stage = data["meteorological_m"]
        maxima = np.max(np.where(np.isfinite(stage), stage, -np.inf), axis=0)
        maxima[~np.isfinite(maxima)] = np.nan
        stages.append(maxima)
        if components:
            time_data.append(pd.DataFrame(
                {key: value.ravel() for key, value in data.items()},
                index=pd.MultiIndex.from_product([[event_ids[-1]],
                    pd.to_datetime(track.time.values, utc=True), names],
                    names=["event_key", "utc", "station"])).reset_index())
    if len(event_ids) != len(set(event_ids)):
        raise ValueError("Duplicate event IDs in tracks")
    peaks = pd.DataFrame(stages, columns=names, index=pd.Index(event_ids, name="event_key"))
    return (peaks, pd.concat(time_data, ignore_index=True)) if components else peaks
