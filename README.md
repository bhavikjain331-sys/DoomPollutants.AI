# DoomPollutants.AI
1. Put city_day.csv, city_hour.csv, station_day.csv, station_hour.csv, stations.csv in the `data/` folder.
2. pip install -r requirements.txt
3. python app.py
4. Open http://127.0.0.1:5000

The first start takes longer because it reads the hourly files.
The data agent is a local, rule-based question parser (no API key, no internet needed).
Forecasts use PM2.5, PM10, NO2, SO2, CO and O3 per station and city; a classifier predicts the AQI category.
