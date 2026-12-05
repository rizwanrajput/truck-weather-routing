# Weather-Aware Truck Routing

A React + Django app that helps a truck driver pick the safest of three routes,
based on the weather forecast at the time the truck will actually be at each
point, the load weight, and travel time.

- **Live app:** https://truck-weather-routing-six.vercel.app/
- **Walkthrough video, part 1 (app demo and risk rules):** https://www.awesomescreenshot.com/video/58936032?key=6be28df8b4e598326ff5aa215c2c590c
- **Walkthrough video, part 2 (tests, ranking logic, design decisions):** https://www.awesomescreenshot.com/video/58936142?key=72f903d254505c2b171d73d897a1313c

## What it does

1. The driver enters origin, destination, departure time, load weight and how
   often to check the weather (every 10, 25 or 50 miles).
2. The API asks TomTom for three truck routes.
3. Each route is cut into checkpoints at the chosen spacing. Each checkpoint
   gets an ETA, and the forecast for **that place at that time** is read from
   Open-Meteo.
4. Every checkpoint is classified Low, Moderate, High, Severe or No Travel
   using the wind, rain and snow thresholds plus the load rules.
5. Routes are ranked and one is recommended, with the reason spelled out.
6. The map shows all three routes, every checkpoint with its risk level and
   ETA, route summaries, and a weather-risk heatmap along the corridor with a
   0 to 48 hour slider.

## Stack

| Layer | Choice | Why |
|---|---|---|
| Frontend | React 19, TypeScript, Vite, Material UI | Brief asks for React; MUI for form controls and layout |
| Map | MapLibre GL + OpenFreeMap tiles | GPU-rendered vector map with a native heatmap layer, no API key |
| Backend | Django 5.2 + Django REST Framework | Brief asks for Django; DRF for validation and JSON |
| Routing and geocoding | TomTom Routing and Search APIs | Truck profile, vehicle weight, alternative routes |
| Weather | Open-Meteo forecast API | Hourly wind, rain and snowfall in mph and inches, many points per request, no key |

The backend is stateless: no database. Forecasts are cached in memory for 60 minutes.

## Project layout

```
backend/
  config/                 Django settings and URLs
  planner/
    risk.py               Risk thresholds and load rules (pure functions)
    geo.py                Distance, interpolation and sampling helpers
    services.py           Checkpoints, ETAs, miles per level, ranking, explanation
    heatmap.py            Corridor grid and hourly risk for the heatmap
    providers/tomtom.py   Routing and place search
    providers/openmeteo.py  Forecast fetch, caching and time sampling
    views.py, serializers.py, urls.py
    tests/                43 unit and endpoint tests
frontend/
  src/
    App.tsx               Layout and state
    api.ts                API client and error messages
    components/TripForm.tsx, PlaceInput.tsx, RouteCard.tsx, MapPanel.tsx
```

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/places/?q=denver` | Type-ahead place search |
| POST | `/api/plan/` | Routes, checkpoints, risk, recommendation and heatmap data. Replies with `weather_requests` when the server is rate limited (see Performance notes) |
| GET | `/api/health/` | Health check |

`POST /api/plan/` body:

```json
{
  "origin": {"label": "Denver, CO", "lat": 39.74, "lon": -104.99},
  "destination": {"label": "Kansas City, MO", "lat": 39.10, "lon": -94.58},
  "departure": "2026-12-08T14:00:00Z",
  "load_weight_lb": 42000,
  "interval_miles": 25
}
```

## Risk logic

Thresholds (per checkpoint):

| Condition | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind (mph) | <25 | 25-34 | 35-44 | 45-54 | >=55 |
| Rain (in/hr) | <0.10 | 0.10-0.25 | 0.25-0.50 | 0.50-1.00 | >1.00 |
| Snow (in/hr) | <0.5 | 0.5-1.0 | 1.0-2.0 | 2.0-3.0 | >3.0 |

Load rules:

- 55 mph or more: No Travel for any load
- 45-54 mph and load over 30,000 lb: No Travel
- 35-44 mph and load over 40,000 lb: Severe

A checkpoint's level is the worst of its wind, rain and snow levels after the
load rules. All of this lives in `backend/planner/risk.py` and is covered by
boundary tests in `tests/test_risk.py`.

### Recommendation

Routes are sorted by, in order:

1. Fewest No Travel miles (see assumptions)
2. Fewest Severe miles
3. Fewest High miles
4. Lowest average risk (distance-weighted, Low = 0 to No Travel = 4)
5. Shortest travel time

"Miles at a level" are measured by treating each checkpoint as standing for the
stretch of road around it, from halfway to the previous checkpoint to halfway
to the next. The app also states in plain language why the recommended route
beat each of the others.

## Assumptions and decisions

The brief leaves a few things open. These are the choices made:

- **"Every 10 / 25 / 50 miles"** is a setting the driver chooses. The
  destination is always a checkpoint too.
- **ETA at a checkpoint** spreads the routing API's total travel time evenly
  over the distance, so a checkpoint 40% of the way along is reached 40% of the
  way through the trip.
- **Wind** uses sustained 10 m wind speed for the thresholds. Gusts are shown
  in the checkpoint popup for information.
- **Rain** is liquid precipitation (rain plus showers). **Snow** is snowfall
  depth. Both come from Open-Meteo as the total for the hour, which is in/hr.
- **Shared table edges.** Wind bands are whole mph, so a band starts at its
  lower number (35.0 mph is High). Rain and snow bands share edges and the top
  band is "greater than", so an edge value belongs to the lower band (exactly
  0.25 in/hr is Moderate, exactly 1.00 in/hr is Severe).
- **No Travel in the ranking.** The preference list starts at Severe. A No
  Travel stretch cannot be driven at all, so it is ranked ahead of Severe
  miles. If every route has No Travel miles, the app still shows the least bad
  one and warns the driver to consider delaying.
- **Load weight** is treated as cargo weight for the load rules. For truck
  routing restrictions, 35,000 lb is added for an empty tractor-trailer.
- **Truck speed** is capped at 65 mph (105 km/h) when asking for routes, so
  ETAs are not based on 75 mph car speed limits.
- **Three routes.** Routing APIs return "up to" N alternatives and often fewer
  on long hauls. If fewer than three come back, the app asks again with other
  preferences (shorter distance, no toll roads, most economical) and keeps the
  ones that follow a different road. Only as a last resort does it force a
  detour through a via point beside the direct line.
- **Heatmap** shows the same risk levels, for the selected load, on a grid
  hugging the routes. Hour 0 on the slider is the departure hour. All 49 hours
  are loaded with the plan, so moving the slider only changes a paint property
  and needs no network request.
- **Forecast range.** Departures are accepted up to 10 days ahead. A checkpoint
  beyond the forecast shows "No data" and is left out of the averages.

## Performance notes

- Forecasts are requested per 0.25 degree cell (about 17 miles, close to the
  resolution of the weather models), so nearby checkpoints, overlapping routes
  and the heatmap grid share one forecast. A long haul at 10-mile spacing needs
  about 250 to 350 cells in three or four HTTP calls. Trips over 1,200 miles
  use 0.5 degree cells to stay inside the free request quota.
- Checkpoints and heatmap are fetched together, and request windows snap to
  6-hour blocks, so repeated searches and other trips in the same area and
  period are served from the cache.
- **Weather relay.** Open-Meteo's free tier is limited per IP address, and
  cloud hosts share their outbound addresses between many customers, so a
  hosted API is often over the limit through no fault of its own. When that
  happens the API replies with the exact forecast URLs it needs, the browser
  fetches them under its own quota and posts the data back, and the API does
  the scoring as usual. Locally, or with a paid key, the server fetches the
  weather itself and this path is never used.
- Open-Meteo's free tier is rate limited per minute, hour and day. The client
  limits itself to two requests at a time, retries briefly on a "too many
  concurrent requests" reply, and shows a clear "try again in a minute"
  message if the limit is hit. Set `OPEN_METEO_API_KEY` to use a paid plan.
- Routes are cached for 15 minutes per trip, hour and weight, so changing the
  checkpoint spacing does not call the routing API again.
- Route lines are simplified to about 2,500 vertices per route before being
  sent to the browser.
- The map uses GeoJSON sources updated in place; selecting a route or scrubbing
  the forecast never rebuilds the map.

## Run locally

Requirements: Python 3.12+, Node 20+, and a free TomTom API key
(https://developer.tomtom.com).

```bash
# API
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then put your TomTom key in .env
python manage.py runserver      # http://localhost:8000

# Web app, in a second terminal
cd frontend
npm install
npm run dev                     # http://localhost:5173
```

In development the web app calls `/api/...` on its own address and Vite
forwards those requests to Django on port 8000, so no frontend `.env` is needed.

On Windows PowerShell, activate the virtual environment with
`.venv\Scripts\Activate.ps1` and use `copy` instead of `cp`.

Tests:

```bash
cd backend && python manage.py test
```

## Deploy

**API on Render**

1. New > Blueprint, pick this repository (`render.yaml` configures the service).
2. Set `TOMTOM_API_KEY`, and set `CORS_ALLOWED_ORIGINS` to the web app's URL
   once you have it, for example `https://your-app.vercel.app`.

**Web app on Vercel**

1. New Project, pick this repository, set the root directory to `frontend`.
2. Add the environment variable `VITE_API_URL` with the Render URL, for
   example `https://truck-weather-routing-api.onrender.com`.

## Limitations and next steps

- Free hosting tiers sleep when idle, so the first request after a pause can
  take up to a minute.
- ETAs do not model mandatory driver rest breaks or fuel stops.
- The heatmap covers the corridor around the routes, not the whole map.
- With more time: a persistent cache (Redis) shared between workers, hours-of-
  service breaks in the ETA model, and a "best departure time" suggestion.
