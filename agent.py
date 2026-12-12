"""A small local data agent: parses a question, then queries the datasets."""
import calendar
import re
import core

ALIASES = {"bombay": "Mumbai", "bangalore": "Bengaluru", "gurgaon": "Gurugram",
           "calcutta": "Kolkata", "madras": "Chennai", "vizag": "Visakhapatnam",
           "new delhi": "Delhi"}
CITIES = {c.lower(): c for c in core.city["City"].unique()}
CITIES.update({k: v for k, v in ALIASES.items() if v.lower() in CITIES})
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
HELP = ("Try: 'average AQI in Delhi in 2019', 'top 5 most polluted cities', "
        "'compare Mumbai and Chennai PM2.5', 'worst hour in Delhi', "
        "'worst stations in Bengaluru', 'yearly trend for Lucknow', "
        "'forecast for Patna', 'alerts in Delhi', 'is it safe for a child near Anand Vihar?', "
        "'classify PM2.5 120 PM10 210 NO2 60' or 'health advice for AQI 250'.")

def ask(question):
    q = " " + question.lower().strip() + " "
    has = lambda pattern: re.search(pattern, q)

    m = has(r"aqi\s*(?:of|is|at|=)?\s*(\d{1,4})\b")
    if m and has("health|advice|safe|mask|precaution"):
        a = core.advice(int(m[1]))
        return f"AQI {m[1]} is {a['label']}. {a['general']} {a['sensitive']}"

    values = {}
    for p in core.SIX:
        v = has(rf"\b{re.escape(p.lower())}\s*(?:=|:|is|of)?\s*(\d+(?:\.\d+)?)\b")
        if v and not (1900 < float(v[1]) < 2100):
            values[p] = float(v[1])
    if values and has("classify|category|class"):
        if len(values) < 3:
            return "Give at least three of PM2.5, PM10, NO2, SO2, CO and O3."
        return (f"The classifier puts these readings in the '{core.classify(values)}' category "
                f"(test accuracy {core.accuracy:.0%}).")

    found = []
    for key, name in CITIES.items():
        hit = has(rf"\b{key}\b")
        if hit and name not in [n for _, n in found]:
            found.append((hit.start(), name))
    cities = [n for _, n in sorted(found)]

    ids = []
    for sid, r in core.info.iterrows():
        short = r.StationName.split(",")[0].split(" - ")[0].lower()
        if sid in core.series and r.City.lower() != short and has(rf"\b{re.escape(short)}\b"):
            if not cities or r.City in cities:
                ids.append(sid)

    group = next((g for pattern, g in (
        ("child|kid|baby", "Children"), ("elderly|older|senior|grand", "Older adults"),
        ("pregnan", "Pregnant women"), ("asthma|lung", "Asthma or lung disease"),
        ("heart|cardiac", "Heart disease")) if has(pattern)), None)

    if has("alert"):
        if not cities and not ids:
            return "Which city or station? For example 'alerts in Delhi'."
        latest = core.station.Date.max()
        keys = ids or [s for s in core.info.index if core.info.City[s] == cities[0]
                       and s in core.series and core.series[s].index[-1] == latest]
        if not keys:
            return f"No up-to-date station data for {cities[0]}."
        hits = [core.alert(k, d) for k in keys for d in [core.forecast(k)] if any(x["aqi"] > 200 for x in d)]
        return "\n".join(hits) or f"No exposure alerts: none of {len(keys)} station(s) is forecast Poor or worse."

    if group or has("safe|precaution|mask"):
        key = ids[0] if ids else next((c for c in cities if c in core.series), None)
        if not key:
            return "Which city or station? For example 'is it safe for a child in Delhi?'"
        d = core.forecast(key)[0]
        a = core.advice(d["aqi"])
        tips = core.group_advice(d["aqi"])
        body = tips[group] if group else "\n".join(f"{g}: {t}" for g, t in tips.items())
        return (f"{core.place(key)}, forecast for {d['date']}: AQI {d['aqi']} ({a['label']}). "
                f"This is based on historical data, not live air.\n{a['general']}\n{body}")

    if ids and has("forecast|predict|next"):
        return f"Forecast for {core.place(ids[0])}:\n" + "\n".join(
            f"{r['date']}: {r['aqi']} ({core.advice(r['aqi'])['label']})" for r in core.forecast(ids[0]))

    if ids:
        sid = ids[0]
        d = core.station[core.station.StationId == sid]
        pol = next((p for p in sorted(core.POLLUTANTS, key=len, reverse=True)
                    if has(rf"\b{re.escape(p.lower())}\b")), "AQI")
        y = has(r"\b(20\d\d)\b")
        if y:
            d = d[d.Date.dt.year == int(y[1])]
        v = d[pol].mean()
        if v != v:
            return f"No {pol} data for {core.place(sid)} in that period."
        return f"{core.place(sid)}: average {pol} {v:.1f} {'in ' + y[1] if y else 'across all years'}."

    pol = "AQI"
    for p in sorted(core.POLLUTANTS, key=len, reverse=True):
        if has(rf"\b{re.escape(p.lower())}\b"):
            pol = p
            break
    year = has(r"\b(20\d\d)\b")
    month = next((n for w, n in MONTHS.items() if has(rf"\b{w}\b")), None)
    low = bool(has("best|clean|least|lowest|minimum"))
    top = has(r"top\s+(\d+)")
    n = min(int(top[1]), 20) if top else 5

    def period(df):
        if year:
            df = df[df.Date.dt.year == int(year[1])]
        if month:
            df = df[df.Date.dt.month == month]
        return df.dropna(subset=[pol])

    when = " ".join(filter(None, ["in" if year or month else "",
                    calendar.month_name[month] if month else "",
                    year[1] if year else ""])) or "across the whole dataset"
    lines = lambda s: "\n".join(f"{i}. {k}: {v:.1f}" for i, (k, v) in enumerate(s.items(), 1))

    if has("today|right now|current|live"):
        return (f"I only have historical data, up to {core.city.Date.max():%d %b %Y}. "
                "I can't see current air quality.")

    if has("forecast|predict|next"):
        if not cities or cities[0] not in core.series:
            return "Name a city with enough data, for example 'forecast for Delhi'."
        rows = core.forecast(cities[0])
        return f"Forecast AQI for {cities[0]}, the 7 days after its last record:\n" + "\n".join(
            f"{r['date']}: {r['aqi']} ({core.advice(r['aqi'])['label']})" for r in rows)

    if has("hour|time of day"):
        if not cities:
            return "Which city? For example 'worst hour in Delhi'."
        if year or month:
            return "Hourly patterns cover all years together. Ask again without a month or year."
        if cities[0] not in core.city_hours.index.get_level_values(0):
            return f"I have no hourly data for {cities[0]}."
        s = core.city_hours.loc[cities[0]][pol].dropna()
        if s.empty:
            return f"I have no hourly {pol} data for {cities[0]}."
        h = s.idxmin() if low else s.idxmax()
        return (f"In {cities[0]}, average {pol} is {'lowest' if low else 'highest'} "
                f"around {h:02d}:00 ({s[h]:.1f}), across all years.")

    if has("station"):
        if not cities:
            return "Which city? For example 'worst stations in Delhi'."
        df = period(core.station.merge(core.stations[["StationId", "StationName", "City"]], on="StationId"))
        df = df[df.City == cities[0]]
        if df.empty:
            return f"No station {pol} data for {cities[0]} {when}."
        s = df.groupby("StationName")[pol].mean().sort_values(ascending=low).head(n)
        return f"{'Cleanest' if low else 'Most polluted'} stations in {cities[0]} by average {pol} {when}:\n{lines(s)}"

    df = period(core.city)
    if not cities:
        if has("city|cities|top|rank|which|where"):
            if df.empty:
                return f"No {pol} data {when}."
            s = df.groupby("City")[pol].mean().sort_values(ascending=low).head(n)
            return f"{'Cleanest' if low else 'Most polluted'} cities by average {pol} {when}:\n{lines(s)}"
        return "I couldn't match that to the data. " + HELP

    out = []
    for c in cities:
        d = df[df.City == c]
        if d.empty:
            out.append(f"{c}: no {pol} data {when}.")
        elif has("trend|yearly|each year|by year"):
            s = d.groupby(d.Date.dt.year)[pol].mean()
            out.append(f"{c}, yearly average {pol}:\n" + "\n".join(f"{y}: {v:.1f}" for y, v in s.items()))
        elif has("max|highest|peak|worst day|min|lowest|best day|cleanest day"):
            i = d[pol].idxmin() if has("min|lowest|best|cleanest") else d[pol].idxmax()
            out.append(f"{c}: {pol} was {d.loc[i, pol]:.1f} on {d.loc[i, 'Date']:%d %b %Y} {when}.")
        else:
            v = d[pol].mean()
            extra = f" ({core.advice(v)['label']})" if pol == "AQI" else ""
            out.append(f"{c}: average {pol} {v:.1f}{extra} {when}, from {len(d)} days of data.")
            if has("health|advice|safe|mask|precaution") and pol == "AQI":
                out.append(core.advice(v)["general"])
    return "\n".join(out)
