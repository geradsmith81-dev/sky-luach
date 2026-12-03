"""
Astronomy from NASA JPL's DE440s planetary ephemeris (via Skyfield).

* new moons (true geocentric conjunction in ecliptic longitude of date)
* equinoxes and solstices
* sunset / moonset in Jerusalem and the young crescent at the "best time"
  (Yallop 1997, NAO Technical Note 69; Odeh 2004, Experimental Astronomy 18:39-64)
* sunrise, sunset, nightfall (zmanim) for any place

DE440s covers 1849-12-26 .. 2150-01-22. If the larger de440.bsp (1550-2650) is placed in
ephem/, it is used instead. Every function here keeps its computations inside the file's span:
times outside it give no events, no rows or NaN, never an EphemerisRangeError (finding SB-008).
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

import numpy as np
import pandas as pd
from skyfield import almanac
from skyfield.api import Loader, wgs84

HERE = os.path.dirname(os.path.abspath(__file__))
EPHEM_DIR = os.path.join(HERE, "ephem")

JERUSALEM = {"name": "Jerusalem (Temple Mount)", "lat": 31.7781, "lon": 35.2354, "elev": 740.0,
             "tz": "Asia/Jerusalem"}
MOON_RADIUS_KM = 1737.4


class EphemerisMissing(RuntimeError):
    pass


@lru_cache(maxsize=1)
def load():
    """Return (timescale, ephemeris, filename). Prefers de440.bsp if present, else de440s.bsp,
    downloading de440s.bsp from JPL if neither file is there.

    The files shipped in ephem/ are used first. On the desktop copy a download (only needed if the
    shipped file is missing) goes to the per-user folder that tools/launch.py names in
    SKYLUACH_EPHEM_CACHE (%LOCALAPPDATA%\\SkyLuach\\cache\\ephem), never into the program folder.
    The hosted copy has no such variable and downloads into ephem/ as before."""
    cache = os.environ.get("SKYLUACH_EPHEM_CACHE") or ""
    folders = [EPHEM_DIR] + ([cache] if cache else [])
    for folder in folders:
        for name in ("de440.bsp", "de440s.bsp"):
            if os.path.exists(os.path.join(folder, name)):
                loader = Loader(folder, verbose=False)
                return loader.timescale(builtin=True), loader(name), name
    target = cache or EPHEM_DIR
    try:
        os.makedirs(target, exist_ok=True)
        loader = Loader(target, verbose=False)
        url = "https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/de440s.bsp"
        loader.download(url, filename="de440s.bsp")
        return loader.timescale(builtin=True), loader("de440s.bsp"), "de440s.bsp"
    except Exception as exc:  # pragma: no cover - network failure
        raise EphemerisMissing(
            "The JPL ephemeris file de440s.bsp is missing and could not be downloaded "
            f"({exc}). Put de440s.bsp into the 'ephem' folder.") from exc


# Margin kept inside the file's span: light-time corrections look up to about 8.3 minutes back in time
# (the Sun), so a request at the very first instant of the file would still fail.
SPAN_MARGIN = timedelta(hours=1)


@lru_cache(maxsize=1)
def ephemeris_span() -> tuple[datetime, datetime]:
    """First and last UTC instant that is safe to compute, SPAN_MARGIN inside the file's own span."""
    ts, eph, _ = load()
    jd0 = max(s.spk_segment.start_jd for s in eph.segments)
    jd1 = min(s.spk_segment.end_jd for s in eph.segments)
    return ts.tdb_jd(jd0).utc_datetime() + SPAN_MARGIN, ts.tdb_jd(jd1).utc_datetime() - SPAN_MARGIN


def ephemeris_range() -> tuple[date, date]:
    """First and last civil date that lies wholly inside the safe span, with at least a day to spare.

    DE440s: 27 Dec 1849 to 20 Jan 2150. (Before Phase 2 the first date was 26 Dec 1849, only 41 seconds
    after the file begins, which was too close: see SB-008.)"""
    lo, hi = ephemeris_span()
    return lo.date() + timedelta(days=1), hi.date() - timedelta(days=1)


def covers(when_utc: datetime) -> bool:
    """True when when_utc (timezone-aware) lies inside the safe span."""
    lo, hi = ephemeris_span()
    return lo <= when_utc <= hi


def _inside(when_utc: list[datetime]) -> np.ndarray:
    return np.array([covers(w) for w in when_utc], dtype=bool)


def bodies():
    ts, eph, _ = load()
    return ts, eph, eph["earth"], eph["sun"], eph["moon"]


# ----------------------------------------------------------------------------------------------
# events
# ----------------------------------------------------------------------------------------------
def _clamp_dates(start: date, end: date) -> tuple[date, date]:
    lo, hi = ephemeris_range()
    return max(start, lo), min(end, hi)


def new_moons(start: date, end: date) -> list[datetime]:
    """UTC datetimes of true new moons (conjunctions) between start and end."""
    ts, eph, *_ = bodies()
    start, end = _clamp_dates(start, end)
    t0 = ts.utc(start.year, start.month, start.day)
    t1 = ts.utc(end.year, end.month, end.day)
    t, y = almanac.find_discrete(t0, t1, almanac.moon_phases(eph))
    return [ti.utc_datetime() for ti, yi in zip(t, y) if yi == 0]


def moon_phase_events(start: date, end: date) -> list[tuple[datetime, int]]:
    """(UTC datetime, phase) with phase 0 new, 1 first quarter, 2 full, 3 last quarter."""
    ts, eph, *_ = bodies()
    start, end = _clamp_dates(start, end)
    t, y = almanac.find_discrete(ts.utc(start.year, start.month, start.day),
                                 ts.utc(end.year, end.month, end.day), almanac.moon_phases(eph))
    return [(ti.utc_datetime(), int(yi)) for ti, yi in zip(t, y)]


SEASON_NAMES = ["Vernal equinox", "Summer solstice", "Autumnal equinox", "Winter solstice"]
TEKUFAH_NAMES = ["Tekufat Nisan", "Tekufat Tammuz", "Tekufat Tishrei", "Tekufat Tevet"]


def seasons(start: date, end: date) -> list[tuple[datetime, int]]:
    """(UTC datetime, k) with k 0=March equinox, 1=June solstice, 2=Sept equinox, 3=Dec solstice."""
    ts, eph, *_ = bodies()
    start, end = _clamp_dates(start, end)
    t, y = almanac.find_discrete(ts.utc(start.year, start.month, start.day),
                                 ts.utc(end.year, end.month, end.day), almanac.seasons(eph))
    return [(ti.utc_datetime(), int(yi)) for ti, yi in zip(t, y)]


def moon_illumination(when_utc: list[datetime]) -> np.ndarray:
    """Illuminated fraction of the Moon (geocentric) at the given UTC datetimes (NaN outside the file)."""
    ts, eph, earth, sun, moon = bodies()
    ok = _inside(when_utc)
    out = np.full(len(when_utc), np.nan)
    if ok.any():
        t = ts.from_datetimes([w for w, k in zip(when_utc, ok) if k])
        out[ok] = almanac.fraction_illuminated(eph, "moon", t)
    return out


def moon_elongation(when_utc: list[datetime]) -> np.ndarray:
    """Moon minus Sun apparent ecliptic longitude, 0..360 deg (0 new, 180 full; NaN outside the file)."""
    ts, eph, earth, sun, moon = bodies()
    ok = _inside(when_utc)
    out = np.full(len(when_utc), np.nan)
    if ok.any():
        t = ts.from_datetimes([w for w, k in zip(when_utc, ok) if k])
        e = earth.at(t)
        _, ls, _ = e.observe(sun).apparent().frame_latlon(_ecliptic_of_date())
        _, lm, _ = e.observe(moon).apparent().frame_latlon(_ecliptic_of_date())
        out[ok] = (lm.degrees - ls.degrees) % 360.0
    return out


def _ecliptic_of_date():
    from skyfield.framelib import ecliptic_frame
    return ecliptic_frame


# ----------------------------------------------------------------------------------------------
# sunrise / sunset / nightfall for a place
# ----------------------------------------------------------------------------------------------
def _observer(lat, lon, elev=0.0):
    return wgs84.latlon(lat, lon, elevation_m=elev)


def sun_events(lat: float, lon: float, start_utc: datetime, end_utc: datetime,
               horizon: float = -0.8333) -> tuple[list[datetime], list[datetime]]:
    """Sunrises and sunsets (UTC) with the Sun's centre at `horizon` degrees
    (-0.8333 = upper limb on a sea-level horizon with standard refraction).
    The interval is cut to the ephemeris span; nothing is returned for the part outside it."""
    ts, eph, earth, sun, moon = bodies()
    lo, hi = ephemeris_span()
    start_utc, end_utc = max(start_utc, lo), min(end_utc, hi)
    if start_utc >= end_utc:
        return [], []
    obs = earth + _observer(lat, lon)
    t0, t1 = ts.from_datetime(start_utc), ts.from_datetime(end_utc)
    tr, yr = almanac.find_risings(obs, sun, t0, t1, horizon_degrees=horizon)
    tsun, ys = almanac.find_settings(obs, sun, t0, t1, horizon_degrees=horizon)
    rises = [t.utc_datetime() for t, ok in zip(tr, yr) if ok]
    sets = [t.utc_datetime() for t, ok in zip(tsun, ys) if ok]
    return rises, sets


def zmanim_for_days(lat: float, lon: float, tzname: str, days: list[date],
                    candle_minutes: int = 18, nightfall_deg: float = -8.5) -> list[dict]:
    """Sunrise, sunset, nightfall (tzeit, Sun at -8.5 deg) and candle lighting for local days.

    Days outside ephemeris_range() get no row (finding SB-008: the first and last months of the fixed
    calendar reach beyond the JPL file)."""
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(tzname)
    lo, hi = ephemeris_range()
    days = [d for d in days if lo <= d <= hi]
    if not days:
        return []
    d0, d1 = min(days), max(days)
    start = datetime(d0.year, d0.month, d0.day, tzinfo=tz).astimezone(timezone.utc) - timedelta(hours=2)
    end = datetime(d1.year, d1.month, d1.day, tzinfo=tz).astimezone(timezone.utc) + timedelta(days=1, hours=14)
    rises, sets = sun_events(lat, lon, start, end)
    _, nights = sun_events(lat, lon, start, end, horizon=nightfall_deg)
    dawns, _ = sun_events(lat, lon, start, end, horizon=-16.1)

    def pick(lst, d):
        return [x.astimezone(tz) for x in lst if x.astimezone(tz).date() == d]

    out = []
    for d in days:
        r, s, n, a = pick(rises, d), pick(sets, d), pick(nights, d), pick(dawns, d)
        row = {"date": d,
               "dawn": a[0] if a else None,
               "sunrise": r[0] if r else None,
               "sunset": s[-1] if s else None,
               "nightfall": n[-1] if n else None}
        if row["sunrise"] and row["sunset"]:
            row["midday"] = row["sunrise"] + (row["sunset"] - row["sunrise"]) / 2
            row["shaah_zmanit_min"] = (row["sunset"] - row["sunrise"]).total_seconds() / 720.0
        else:
            row["midday"], row["shaah_zmanit_min"] = None, None
        row["candle_lighting"] = (row["sunset"] - timedelta(minutes=candle_minutes)) if row["sunset"] else None
        out.append(row)
    return out


# ----------------------------------------------------------------------------------------------
# the young crescent in Jerusalem
# ----------------------------------------------------------------------------------------------
def _geo_altaz(ra_h, dec_deg, gast_h, lat, lon):
    """Airless altitude/azimuth seen from the Earth's centre, in the local horizon frame."""
    ha = np.radians((gast_h - ra_h) * 15.0 + lon)
    dec = np.radians(dec_deg)
    phi = np.radians(lat)
    sin_alt = np.sin(phi) * np.sin(dec) + np.cos(phi) * np.cos(dec) * np.cos(ha)
    alt = np.arcsin(np.clip(sin_alt, -1, 1))
    az = np.arctan2(-np.cos(dec) * np.sin(ha),
                    np.sin(dec) * np.cos(phi) - np.cos(dec) * np.sin(phi) * np.cos(ha))
    return np.degrees(alt), np.degrees(az) % 360.0


def _sep_deg(ra1_h, dec1, ra2_h, dec2):
    a1, a2 = np.radians(ra1_h * 15), np.radians(ra2_h * 15)
    d1, d2 = np.radians(dec1), np.radians(dec2)
    c = np.sin(d1) * np.sin(d2) + np.cos(d1) * np.cos(d2) * np.cos(a1 - a2)
    return np.degrees(np.arccos(np.clip(c, -1, 1)))


def yallop_zone(q: float) -> str:
    if q > 0.216:
        return "A"
    if q > -0.014:
        return "B"
    if q > -0.160:
        return "C"
    if q > -0.232:
        return "D"
    if q > -0.293:
        return "E"
    return "F"


YALLOP_TEXT = {
    "A": "easily visible to the naked eye",
    "B": "visible to the naked eye under perfect conditions",
    "C": "may need binoculars to find, then naked eye",
    "D": "binoculars or telescope only",
    "E": "not visible even with a telescope",
    "F": "not visible (below the Danjon limit)",
}


def odeh_zone(v: float) -> str:
    if v >= 5.65:
        return "A"
    if v >= 2.0:
        return "B"
    if v >= -0.96:
        return "C"
    return "D"


ODEH_TEXT = {"A": "visible to the naked eye", "B": "visible with optical aid; may be seen by naked eye",
             "C": "visible with optical aid only", "D": "not visible even with optical aid"}


def crescent_table(start: date, end: date, place: dict = JERUSALEM, days_before: int = 1,
                   days_after: int = 3) -> pd.DataFrame:
    """Crescent parameters on each evening from `days_before` before to `days_after` after every
    new moon between start and end, for `place` (default Jerusalem).
    Best time Tb = sunset + 4/9 x lag (Yallop). Columns:
    conj_utc, evening (local civil date of the sunset), sunset_utc, moonset_utc, lag_min,
    best_utc, age_h (at best time), moon_alt_sunset, arcl, arcv, daz, w (Yallop, arcmin), q,
    yallop, arcl_topo, arcv_topo, w_topo, v (Odeh), odeh."""
    from zoneinfo import ZoneInfo
    ts, eph, earth, sun, moon = bodies()
    tz = ZoneInfo(place["tz"])
    topos = _observer(place["lat"], place["lon"], 0.0)
    obs = earth + topos

    conj = new_moons(start - timedelta(days=2), end + timedelta(days=2))
    # sunsets and moonsets covering the whole interval
    lo, hi = _clamp_dates(start - timedelta(days=days_before + 3), end + timedelta(days=days_after + 4))
    t0 = ts.utc(lo.year, lo.month, lo.day)
    t1 = ts.utc(hi.year, hi.month, hi.day)
    tss, yss = almanac.find_settings(obs, sun, t0, t1)
    sunsets = np.array([t.tt for t, ok in zip(tss, yss) if ok])
    tms, yms = almanac.find_settings(obs, moon, t0, t1)
    moonsets = np.array([t.tt for t, ok in zip(tms, yms) if ok])

    rows = []
    for c in conj:
        c_tt = ts.from_datetime(c).tt
        # sunsets from days_before before the conjunction to days_after after it
        sel = sunsets[(sunsets > c_tt - days_before - 0.5) & (sunsets < c_tt + days_after + 0.5)]
        for s in sel:
            i = np.searchsorted(moonsets, s)
            ms_next = moonsets[i] if i < len(moonsets) else np.nan
            ms_prev = moonsets[i - 1] if i > 0 else np.nan
            rows.append((c, c_tt, s, ms_next, ms_prev))
    if not rows:
        return pd.DataFrame()

    c_dt = [r[0] for r in rows]
    c_tt = np.array([r[1] for r in rows])
    s_tt = np.array([r[2] for r in rows])
    ms_next = np.array([r[3] for r in rows])
    ms_prev = np.array([r[4] for r in rows])

    t_set = ts.tt_jd(s_tt)
    alt_set, _, dist_set = obs.at(t_set).observe(moon).apparent().altaz()
    moon_alt_set = alt_set.degrees
    # The Moon sets after the Sun if, at sunset, it is still above its own setting horizon: the one that
    # almanac.find_settings uses for the moonsets above (34' of refraction plus the Moon's semi-diameter,
    # from its distance). A fixed -0.8 deg disagreed with it on 8 of 18,555 evenings 1850-2150, when the
    # Moon set within 12 seconds after the Sun (finding DUP-18; no visibility decision changed).
    moon_horizon = -34.0 / 60.0 - np.degrees(MOON_RADIUS_KM / dist_set.km)     # as skyfield's own
    lag_days = np.where(moon_alt_set > moon_horizon, ms_next - s_tt, ms_prev - s_tt)
    lag_days = np.where(np.abs(lag_days) < 0.6, lag_days, np.nan)
    best_tt = s_tt + np.where(lag_days > 0, 4.0 / 9.0 * lag_days, 0.0)
    t_best = ts.tt_jd(best_tt)

    # geocentric apparent places
    e = earth.at(t_best)
    ra_s, dec_s, _ = e.observe(sun).apparent().radec(epoch="date")
    ra_m, dec_m, dist_m = e.observe(moon).apparent().radec(epoch="date")
    gast = t_best.gast
    alt_s, az_s = _geo_altaz(ra_s.hours, dec_s.degrees, gast, place["lat"], place["lon"])
    alt_m, az_m = _geo_altaz(ra_m.hours, dec_m.degrees, gast, place["lat"], place["lon"])
    arcl = _sep_deg(ra_s.hours, dec_s.degrees, ra_m.hours, dec_m.degrees)
    arcv = alt_m - alt_s
    daz = ((az_s - az_m + 180) % 360) - 180

    # topocentric (airless) places
    o = obs.at(t_best)
    ps = o.observe(sun).apparent()
    pm = o.observe(moon).apparent()
    alt_st, az_st, _ = ps.altaz()
    alt_mt, az_mt, d_mt = pm.altaz()
    arcl_t = ps.separation_from(pm).degrees
    arcv_t = alt_mt.degrees - alt_st.degrees
    sd_topo = np.degrees(np.arcsin(MOON_RADIUS_KM / d_mt.km)) * 60.0  # arcmin

    w = sd_topo * (1 - np.cos(np.radians(arcl)))          # Yallop: geocentric ARCL
    w_t = sd_topo * (1 - np.cos(np.radians(arcl_t)))      # Odeh: topocentric ARCL
    q = (arcv - (11.8371 - 6.3226 * w + 0.7319 * w ** 2 - 0.1018 * w ** 3)) / 10.0
    v = arcv_t - (7.1651 - 6.3226 * w_t + 0.7319 * w_t ** 2 - 0.1018 * w_t ** 3)

    # not visible if the Moon sets before the Sun or the conjunction is after the best time
    invisible = ~(lag_days > 0) | (best_tt < c_tt)
    q = np.where(invisible, np.nan, q)
    v = np.where(invisible, np.nan, v)

    def to_utc(tt):
        return [x.utc_datetime() if np.isfinite(y) else None for x, y in zip(ts.tt_jd(np.nan_to_num(tt)), tt)]

    sunset_utc = [t.utc_datetime() for t in t_set]
    df = pd.DataFrame({
        "conj_utc": c_dt,
        "evening": [s.astimezone(tz).date() for s in sunset_utc],
        "sunset_utc": sunset_utc,
        "moonset_utc": to_utc(np.where(lag_days > 0, s_tt + lag_days, np.nan)),
        "lag_min": np.round(lag_days * 1440, 1),
        "best_utc": [t.utc_datetime() for t in t_best],
        "age_h": np.round((best_tt - c_tt) * 24, 2),
        "moon_alt_sunset": np.round(moon_alt_set, 3),
        "arcl": np.round(arcl, 4), "arcv": np.round(arcv, 4), "daz": np.round(daz, 4),
        "w": np.round(w, 4), "q": np.round(q, 4),
        "arcl_topo": np.round(arcl_t, 4), "arcv_topo": np.round(arcv_t, 4), "w_topo": np.round(w_t, 4),
        "v": np.round(v, 4),
    })
    df["yallop"] = [yallop_zone(x) if np.isfinite(x) else "-" for x in df["q"]]
    df["odeh"] = [odeh_zone(x) if np.isfinite(x) else "-" for x in df["v"]]
    df = df.drop_duplicates(subset=["evening"]).sort_values("sunset_utc").reset_index(drop=True)
    return df
