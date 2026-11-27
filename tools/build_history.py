"""
River Watch - build the history summary ONCE (not on every question).

Source: Open-Meteo Flood API (GloFAS v4, Copernicus), daily river_discharge, m3/s.
Period: 1 Jan 2016 - 31 Dec 2025 (ten full years, 3,653 days).

For each town it computes:
  - p95 and p99 of daily flow (linear interpolation = Excel/Google Sheets PERCENTILE / PERCENTILE.INC)
  - high-flow events per winter (1 Oct - 31 Mar), 2016/17 to 2024/25:
      an event = a run of consecutive days with flow >= that town's p99
  - first four winters (2016/17-2019/20) vs last four (2021/22-2024/25)

Outputs (in ../data/):
  history_summary.json  - what the web page loads
  history_summary.csv   - one row per town, for the write-up
  history_daily.csv     - every daily value, so a threshold can be recomputed a second way

Run:  python -I tools/build_history.py
"""
import csv, json, os, time, urllib.request, urllib.parse, urllib.error

# Chosen GloFAS cell for each town (cell centres). See the notes for why each was chosen:
# the cell at the town's own coordinates is often NOT on the river.
TOWNS = [
    # town, county, river, lat, lon, reason
    ("Clonmel", "Tipperary", "Suir", 52.375, -7.725, "Town's own cell; Suir channel; flow rises downstream (28.1 -> 28.4 -> 33.1)"),
    ("Fermoy", "Cork", "Blackwater", 52.175, -8.275, "Town's own cell (52.125,-8.275) averages 0.3 m3/s - not the river; Blackwater cell at the town's longitude"),
    ("Mallow", "Cork", "Blackwater", 52.125, -8.625, "Town's own cell; Blackwater; smaller than Fermoy downstream, as expected"),
    ("Bandon", "Cork", "Bandon", 51.775, -8.725, "Town's own cell (51.725,-8.725) averages 0.3 m3/s; Bandon river cell at the town's longitude"),
    ("Enniscorthy", "Wexford", "Slaney", 52.525, -6.575, "Town's own cell; Slaney; between upstream (10.1) and downstream (17.1) cells"),
    ("Ennis", "Clare", "Fergus", 52.825, -9.025, "Town's own cell (52.825,-8.975) averages 3.0 m3/s - a tributary; Fergus main channel cell"),
    ("Athlone", "Westmeath", "Shannon", 53.425, -7.975, "Town's own cell (53.425,-7.925) averages 0.8 m3/s; Shannon main channel cell"),
    ("Carrick-on-Shannon", "Leitrim", "Shannon", 53.925, -8.075, "Shannon cell at the town; smaller than Athlone downstream, as expected"),
]
START, END = "2016-01-01", "2025-12-31"
WINTERS = [f"{y}/{str(y + 1)[2:]}" for y in range(2016, 2025)]  # 2016/17 .. 2024/25

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "data"); os.makedirs(OUT, exist_ok=True)


def get(url):
    for attempt in range(6):
        try:
            with urllib.request.urlopen(url, timeout=90) as r:
                return json.load(r)
        except (urllib.error.URLError, ConnectionError) as e:
            print("  retrying after error:", e)
            time.sleep(20 * (attempt + 1))
    raise RuntimeError("gave up: " + url)


def percentile(values, p):
    """Linear interpolation, identical to Excel/Google Sheets PERCENTILE.INC."""
    s = sorted(values)
    k = (len(s) - 1) * p / 100
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def winter_of(date):
    """'2016-11-03' -> '2016/17'; returns None outside 1 Oct - 31 Mar."""
    y, m = int(date[:4]), int(date[5:7])
    if m >= 10:
        return f"{y}/{str(y + 1)[2:]}"
    if m <= 3:
        return f"{y - 1}/{str(y)[2:]}"
    return None


summary, daily = [], {}
for town, county, river, lat, lon, reason in TOWNS:
    print("Fetching", town)
    d = get("https://flood-api.open-meteo.com/v1/flood?" + urllib.parse.urlencode({
        "latitude": lat, "longitude": lon, "daily": "river_discharge",
        "start_date": START, "end_date": END}))
    dates, flows = d["daily"]["time"], d["daily"]["river_discharge"]
    pairs = [(t, q) for t, q in zip(dates, flows) if q is not None]
    values = [q for _, q in pairs]
    p95, p99 = percentile(values, 95), percentile(values, 99)

    events = {w: 0 for w in WINTERS}
    prev_high, prev_winter = False, None
    for t, q in pairs:
        w = winter_of(t)
        high = w in events and q >= p99
        if high and not (prev_high and prev_winter == w):
            events[w] += 1          # a new run of consecutive high days starts
        prev_high, prev_winter = high, w

    first4 = sum(events[w] for w in WINTERS[:4])
    last4 = sum(events[w] for w in WINTERS[-4:])
    summary.append({
        "town": town, "county": county, "river": river,
        "lat": d["latitude"], "lon": d["longitude"],
        "cell_reason": reason,
        "period": f"{START} to {END}", "days": len(values),
        "mean_m3s": round(sum(values) / len(values), 2),
        "max_m3s": round(max(values), 2),
        "p95_m3s": round(p95, 2), "p99_m3s": round(p99, 2),
        "winter_events": events,
        "events_total": sum(events.values()),
        "events_first4": first4, "events_last4": last4,
        "trend": "more in last four" if last4 > first4 else ("fewer in last four" if last4 < first4 else "same"),
    })
    for t, q in pairs:
        daily.setdefault(t, {})[town] = q
    time.sleep(5)

meta = {
    "built": time.strftime("%Y-%m-%d %H:%M"),
    "source": "Open-Meteo Flood API (GloFAS v4, Copernicus Emergency Management Service), daily river_discharge, CC BY 4.0",
    "period": f"{START} to {END}",
    "percentile_method": "linear interpolation (same as Excel / Google Sheets PERCENTILE.INC)",
    "event_definition": "run of consecutive days with flow >= the town's p99, within 1 Oct - 31 Mar, winters 2016/17 to 2024/25",
    "first_four_winters": WINTERS[:4], "last_four_winters": WINTERS[-4:],
}
json.dump({"meta": meta, "towns": summary}, open(os.path.join(OUT, "history_summary.json"), "w"), indent=1)

with open(os.path.join(OUT, "history_summary.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["town", "river", "lat", "lon", "mean_m3s", "max_m3s", "p95_m3s", "p99_m3s",
                *WINTERS, "events_total", "events_first4", "events_last4"])
    for s in summary:
        w.writerow([s["town"], s["river"], s["lat"], s["lon"], s["mean_m3s"], s["max_m3s"],
                    s["p95_m3s"], s["p99_m3s"], *[s["winter_events"][x] for x in WINTERS],
                    s["events_total"], s["events_first4"], s["events_last4"]])

with open(os.path.join(OUT, "history_daily.csv"), "w", newline="") as f:
    w = csv.writer(f)
    names = [t[0] for t in TOWNS]
    w.writerow(["date", *names])
    for t in sorted(daily):
        w.writerow([t, *[daily[t].get(n, "") for n in names]])

for s in summary:
    print(f"{s['town']:<19} mean {s['mean_m3s']:7.2f}  p95 {s['p95_m3s']:7.2f}  p99 {s['p99_m3s']:7.2f}  "
          f"events {s['events_total']:2d}  first4 {s['events_first4']}  last4 {s['events_last4']}  {s['winter_events']}")
