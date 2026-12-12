from flask import Flask, jsonify, render_template, request
import agent
import core

app = Flask(__name__)

@app.get("/")
def home():
    return render_template("index.html", cities=sorted(k for k in core.series if k not in core.info.index),
                           accuracy=round(core.accuracy * 100),
                           mae=round(core.errors[0]), mae7=round(core.errors[-1]))

@app.get("/api/forecast")
def forecast():
    city = request.args.get("city", "")
    name = request.args.get("station") or city
    if name not in core.series:
        return jsonify(error="Unknown place"), 404
    s = core.series[name]
    days = core.forecast(name)
    for d in days:
        d.update(core.advice(d["aqi"]), groups=core.group_advice(d["aqi"]))
    nearby = [{"id": i, "name": core.info.StationName[i]} for i in core.info.index
              if core.info.City[i] == city and i in core.series]
    return jsonify(last_date=s.index[-1].strftime("%d %b %Y"), last_aqi=round(s["AQI"].iloc[-1]),
                   days=days, stations=nearby, alert=core.alert(name, days),
                   category=core.last_class(name))

@app.post("/api/ask")
def ask():
    body = request.get_json(silent=True) or {}
    return jsonify(answer=agent.ask(str(body.get("question", ""))[:300]))

if __name__ == "__main__":
    app.run()
