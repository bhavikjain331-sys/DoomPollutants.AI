"""Loads the datasets and trains the forecasting models."""
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor

DATA = Path(__file__).parent / "data"
POLLUTANTS = ["AQI", "PM2.5", "PM10", "NO", "NO2", "NOx", "NH3", "CO", "SO2", "O3",
              "Benzene", "Toluene", "Xylene"]
HORIZON = 7

def read(name, **kw):
    return pd.read_csv(DATA / name, encoding="utf-8-sig", **kw)

def hourly_profile(name, key):
    """Average of every pollutant per place and hour of day, read in chunks."""
    parts = []
    for chunk in read(name, chunksize=200_000, usecols=[key, "Datetime", *POLLUTANTS]):
        chunk["Hour"] = chunk["Datetime"].str[11:13].astype(int)
        g = chunk.groupby([key, "Hour"])[POLLUTANTS]
        parts.append(pd.concat({"sum": g.sum(), "n": g.count()}, axis=1))
    total = pd.concat(parts).groupby(level=[0, 1]).sum()
    return total["sum"] / total["n"].replace(0, np.nan)

city = read("city_day.csv", parse_dates=["Date"])
station = read("station_day.csv", parse_dates=["Date"])
stations = read("stations.csv")
city_hours = hourly_profile("city_hour.csv", "City")
station_hours = hourly_profile("station_hour.csv", "StationId")

SIX = ["PM2.5", "PM10", "NO2", "SO2", "CO", "O3"]

def features(d):
    """d: daily AQI and six pollutants for one place, missing days left as NaN."""
    f = pd.DataFrame(index=d.index)
    for c in ["AQI", *SIX]:
        f[f"{c}_0"] = d[c]
        f[f"{c}_1"] = d[c].shift(1)
        f[f"{c}_7"] = d[c].rolling(7, min_periods=1).mean()
    f["AQI_2"], f["AQI_6"] = d["AQI"].shift(2), d["AQI"].shift(6)
    f["AQI_30"] = d["AQI"].rolling(30, min_periods=1).mean()
    return f

# Keys are a city name (city average) or a station id
series, frames = {}, []
for data, key in ((city, "City"), (station, "StationId")):
    for name, g in data.groupby(key):
        d = g.set_index("Date")[["AQI", *SIX]].asfreq("D")
        if d["AQI"].count() < 60:
            continue
        d = d[:d["AQI"].last_valid_index()]
        series[name] = d
        f = features(d)
        for h in range(1, HORIZON + 1):
            f[f"y{h}"] = d["AQI"].shift(-h)
        frames.append(f)
table = pd.concat(frames)

def season(dates):
    a = 2 * np.pi * dates.dayofyear / 365.25
    return np.sin(a), np.cos(a)

base = [c for c in table.columns if not c.startswith("y")]
split = table.index.to_series().quantile(0.8)
models, errors, naive = [], [], []
for h in range(1, HORIZON + 1):
    d = table.dropna(subset=[f"y{h}", "AQI_0"])
    X = d[base].copy()
    X["sin"], X["cos"] = season(d.index + pd.Timedelta(days=h))
    y = d[f"y{h}"]
    train = d.index + pd.Timedelta(days=h) <= split
    test = d.index > split
    make = lambda: HistGradientBoostingRegressor(
        loss="absolute_error", max_iter=200, learning_rate=0.05, random_state=0)
    m = make().fit(X[train], y[train])
    errors.append(float(np.mean(np.abs(m.predict(X[test]) - y[test]))))
    naive.append(float(np.mean(np.abs(d.loc[test, "AQI_0"] - y[test]))))
    models.append(make().fit(X, y))

# AQI category classifier: six pollutant concentrations -> category
rows = station.dropna(subset=["AQI_Bucket"])
rows = rows[rows[SIX].count(axis=1) >= 3]
old = rows.Date <= rows.Date.quantile(0.8)
make_clf = lambda: HistGradientBoostingClassifier(max_iter=100, learning_rate=0.05, random_state=0)
test_clf = make_clf().fit(rows.loc[old, SIX], rows.loc[old, "AQI_Bucket"])
accuracy = float(test_clf.score(rows.loc[~old, SIX], rows.loc[~old, "AQI_Bucket"]))
classifier = make_clf().fit(rows[SIX], rows["AQI_Bucket"])

def classify(values):
    """values: {pollutant: concentration}; pollutants left out count as missing."""
    return classifier.predict(pd.DataFrame([values], columns=SIX, dtype=float))[0]

def last_class(key):
    last = series[key].iloc[-1]
    return classify(last[SIX].to_dict()) if last[SIX].count() >= 3 else None

info = stations.set_index("StationId")

def place(key):
    if key in info.index:
        return f"{info.StationName[key]} ({info.City[key]})"
    return f"{key} (city average)"

def forecast(key):
    d = series[key]
    row = features(d).iloc[[-1]]
    out = []
    for h, m in enumerate(models, 1):
        day = d.index[-1] + pd.Timedelta(days=h)
        X = row.copy()
        X["sin"], X["cos"] = season(pd.DatetimeIndex([day]))
        out.append({"date": day.strftime("%d %b %Y"),
                    "aqi": max(0, round(float(m.predict(X)[0]))),
                    "error": round(errors[h - 1])})
    return out

def alert(key, days):
    bad = [d for d in days if d["aqi"] > 200]
    if not bad:
        return f"No exposure alert for {place(key)}: no Poor or worse day is forecast."
    peak = max(bad, key=lambda d: d["aqi"])
    return (f"Exposure alert for {place(key)}: {len(bad)} day(s) forecast Poor or worse, "
            f"peak AQI {peak['aqi']} ({advice(peak['aqi'])['label']}) on {peak['date']}.")

# CPCB (India) AQI bands
BANDS = [
 (50, "Good", "Air is clean. Enjoy normal outdoor activity.", "No special precautions needed."),
 (100, "Satisfactory", "Fine for most people to be outdoors.", "Very sensitive people should watch for breathing discomfort."),
 (200, "Moderate", "Take breaks during long or heavy outdoor exercise.", "People with asthma, lung or heart disease, children and older adults should limit exertion."),
 (300, "Poor", "Cut down on outdoor exercise. A well-fitted N95 mask helps outside.", "Sensitive groups should stay indoors where possible and keep prescribed medicines handy."),
 (400, "Very Poor", "Avoid outdoor exercise. Keep windows closed and wear an N95 if you go out.", "Sensitive groups should stay indoors. See a doctor if breathing gets harder."),
 (10**9, "Severe", "Stay indoors, avoid exertion and use an air purifier if you have one.", "Seek medical help for breathlessness, chest pain or persistent coughing."),
]

def advice(aqi):
    for limit, label, general, sensitive in BANDS:
        if round(aqi) <= limit:
            return {"label": label, "general": general, "sensitive": sensitive}

# Protective actions per group: Good/Satisfactory, Moderate, Poor, Very Poor or Severe
GROUPS = {
 "Children": ["Normal play is fine.", "Shorten intense outdoor play.", "Move play and sports indoors.", "Keep indoors and see a doctor for cough or fast breathing."],
 "Older adults": ["Normal activity is fine.", "Keep walks light and short.", "Skip outdoor walks.", "Stay indoors and get help for breathlessness or chest pain."],
 "Pregnant women": ["Normal activity is fine.", "Avoid long stays near heavy traffic.", "Stay indoors where possible; wear an N95 outside.", "Stay indoors and contact your doctor if you feel unwell."],
 "Asthma or lung disease": ["Carry your usual medicines.", "Keep your inhaler with you and limit exertion.", "Stay indoors and follow your asthma action plan.", "Stay indoors; get urgent care if your inhaler is not helping."],
 "Heart disease": ["Normal activity is fine.", "Avoid heavy exertion.", "Stay indoors and avoid exertion.", "Stay indoors; get emergency care for chest pain or palpitations."],
}

def group_advice(aqi):
    a = round(aqi)
    level = 0 if a <= 100 else 1 if a <= 200 else 2 if a <= 300 else 3
    return {g: tips[level] for g, tips in GROUPS.items()}
