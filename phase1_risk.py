"""Phase 1: derive refund-tier probabilities from DWD hourly precipitation."""
import io
import math
import re
import zipfile

import pandas as pd
import requests

BASE = ("https://opendata.dwd.de/climate_environment/CDC/"
        "observations_germany/climate/hourly/precipitation/")
PARK = {"name": "Europa-Park", "lat": 48.266, "lon": 7.722}  # check coordinates
MONTH = 7
OPEN_H, CLOSE_H = 9, 18            # local opening hours, 9 hours
MM_LIMITS = [2.0, 5.0, 10.0]       # mm for tiers 1, 2, 3
HOUR_LIMITS = [3, 5, 7]            # wet hours for tiers 1, 2, 3
REFUND = [0.0, 0.25, 0.50, 1.00]   # share of ticket price per tier
LOADING = 0.20                     # risk loading on the expected refund


def km(lat1, lon1, lat2, lon2):
    """Great-circle distance in km (haversine)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2)
         * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 6371 * 2 * math.asin(math.sqrt(a))


def nearest_stations(n=5):
    """Read the station list and return the n stations closest to the park."""
    text = requests.get(BASE + "recent/RR_Stundenwerte_Beschreibung_Stationen.txt",
                        timeout=60).content.decode("latin-1")
    rows = []
    pattern = (r"^(\d{5})\s+(\d{8})\s+(\d{8})\s+(-?\d+)\s+"
               r"(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(.+?)\s{2,}(\S.*)$")
    for line in text.splitlines():
        m = re.match(pattern, line.strip())
        if m:
            sid, start, _, _, lat, lon, name, _ = m.groups()
            dist = km(PARK["lat"], PARK["lon"], float(lat), float(lon))
            rows.append((dist, int(sid), start, name))
    return sorted(rows)[:n]

print(nearest_stations())

# Block B

def load_station(station_id):
    """Download the historical zip of one station and return hourly rain (mm)."""
    listing = requests.get(BASE + "historical/", timeout=60).text
    name = re.search(rf"stundenwerte_RR_{station_id:05d}_\d{{8}}_\d{{8}}_hist\.zip",
                     listing).group(0)
    raw = requests.get(BASE + "historical/" + name, timeout=300).content
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        member = next(n for n in z.namelist() if n.startswith("produkt_rr_stunde"))
        df = pd.read_csv(z.open(member), sep=";", skipinitialspace=True,
                         na_values=[-999, "-999"])
    df.columns = [c.strip() for c in df.columns]
    df["time"] = (pd.to_datetime(df["MESS_DATUM"].astype(str), format="%Y%m%d%H",
                                 utc=True).dt.tz_convert("Europe/Berlin"))
    return df[["time", "R1"]]

# Block C

def daily_stats(df):
    """Rain in mm and wet hours per day inside the opening window."""
    d = df[(df.time.dt.month == MONTH)
           & (df.time.dt.hour >= OPEN_H) & (df.time.dt.hour < CLOSE_H)].copy()
    d["day"] = d.time.dt.date
    g = d.groupby("day")["R1"]
    out = pd.DataFrame({"mm": g.sum(),
                        "wet_hours": g.apply(lambda s: int((s >= 0.1).sum())),
                        "n": g.count()})
    return out[out["n"] == CLOSE_H - OPEN_H]   # keep days with no missing hour


def tier(value, limits):
    """Number of limits reached: 0 to 3."""
    return sum(value >= limit for limit in limits)

# Block D

def main():
    sid = nearest_stations()[0][1]                 # or hard-code your choice
    days = daily_stats(load_station(sid))
    days["tier_mm"] = days["mm"].apply(tier, limits=MM_LIMITS)
    days["tier_hours"] = days["wet_hours"].apply(tier, limits=HOUR_LIMITS)
    days["tier"] = days[["tier_mm", "tier_hours"]].max(axis=1)

    p_mm = days["tier_mm"].value_counts(normalize=True).reindex(range(4), fill_value=0)
    p = days["tier"].value_counts(normalize=True).reindex(range(4), fill_value=0)
    table = pd.DataFrame({"p_mm_only": p_mm, "p_two_indices": p, "refund": REFUND})
    print(table.round(3))

    expected = float((p * REFUND).sum())          # expected refund / ticket price
    reference = expected * (1 + LOADING)
    print(f"days used: {len(days)}")
    print(f"expected refund: {expected:.2%}   reference premium: {reference:.2%}")
    print(f"ceiling_bps for the contract: {math.ceil(reference * 10000)}")

    # Underwriter return per day on fully used capital = clearing rate - refund
    clearing = 0.14
    returns = clearing - days["tier"].map(dict(enumerate(REFUND)))
    print(f"mean return {returns.mean():.2%}, worst day {returns.min():.0%}, "
          f"share of days with a loss {(returns < 0).mean():.1%}")
    table.to_csv("risk_table.csv")


if __name__ == "__main__":
    main()


