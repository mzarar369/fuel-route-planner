# Fuel route API

Give it a start and a finish in the USA. It returns the driving route, the cheapest places to refuel along it, and the total fuel cost for a vehicle with a 500 mile range that does 10 miles per gallon.

Django 6.1, Django REST Framework and NumPy. Routing comes from [OSRM](https://project-osrm.org/), which is free and needs no API key.

## Run it

Python 3.12 or newer:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # Windows: copy .env.example .env
python manage.py migrate
python manage.py load_fuel_data
python manage.py runserver
```

It uses SQLite and an in-memory cache by default. With the same `.env` in place, `docker compose up --build` runs it with PostgreSQL and Redis.

## Use it

```
GET /api/v1/route/?start=New York, NY&finish=Los Angeles, CA
```

| Parameter | Required | Notes |
|---|---|---|
| `start`, `finish` | yes | `City, ST`, a city name, a ZIP code, both together, `lat,lng`, or a street address |
| `starting_fuel_gallons` | no | Fuel already in the tank, 0 to 50. Default 0 |

Shortened response:

```json
{
  "start": {"name": "New York, NY", "latitude": 40.71427, "longitude": -74.00597},
  "finish": {"name": "Los Angeles, CA", "latitude": 34.05223, "longitude": -118.24368},
  "route": {"distance_miles": 2793.9, "duration_hours": 49.7},
  "fuel": {
    "total_cost_usd": 857.17,
    "gallons_purchased": 279.39,
    "gallons_used": 279.39,
    "average_price_per_gallon": 3.068,
    "stop_count": 7,
    "before_first_stop": {"gallons": 4.35, "cost_usd": 13.57}
  },
  "fuel_stops": [
    {
      "order": 2,
      "name": "SHEETZ #639",
      "city": "Youngstown",
      "state": "OH",
      "miles_from_start": 396.0,
      "price_per_gallon": 3.059,
      "gallons": 45.7,
      "cost_usd": 139.79
    }
  ],
  "warnings": [],
  "map_url": "http://127.0.0.1:8000/api/v1/route/map/?start=...",
  "route_geojson": {"type": "LineString", "coordinates": []},
  "meta": {"routing_api_calls": 1, "response_time_ms": 780.0}
}
```

Open `map_url` in a browser for an interactive map of the route and stops. The API documentation, where you can also send requests, is at `/api/v1/docs/`, and its OpenAPI schema at `/api/v1/schema/`. There is a Postman collection in `postman/`.

Errors look like `{"error": {"code": "...", "message": "..."}}`: 400 for bad input or a place outside the USA, 422 when there is no road, no road nearby, or no station within range, 429 above 60 requests a minute, 503 when the routing service or Redis is down.

## How it works

1. **Find the two places.** Cities and ZIP codes are looked up in a local table. Only street addresses need an outside call, to the US Census geocoder.
2. **Get the route.** One OSRM request returns the whole line. If the first server fails, a second one is tried.
3. **Find stations near the route.** Stations are held in memory as NumPy arrays. A coarse grid drops most of the country, then exact distances keep those within 8 miles of the road.
4. **Choose the stops.** This is the gas station problem, solved with dynamic programming over the station and the miles of fuel left in the tank.

New York to Los Angeles took 0.6 to 1.5 seconds in my tests, and most of that is OSRM. Repeat requests took 5 to 20 ms, because routes and plans are cached for a day. New prices, or a change to the planning settings, invalidate the plans and keep the routes.

## The price file

- It has no coordinates. For addresses such as "I-44, EXIT 283" I look up the exit in OpenStreetMap data, which locates 3,237 of the 6,626 US stations. The rest use the centre of their city. `location_precision` tells you which one applies.
- 568 US station IDs appear more than once, often with different prices and no date. I use the median listed price.
- 620 rows are in Canada and are skipped.
- California has only a handful of stations, all in the south east. Many trips from Los Angeles or San Diego therefore see their first station in Nevada, and the response says so in `warnings`. Los Angeles to Seattle returns 422, because its first listed station is 877 miles away.

## Assumptions

- The tank is empty at the start unless `starting_fuel_gallons` says otherwise, so the total covers every mile of the trip.
- A start point is rarely a truck stop. An empty truck may therefore make its first stop within 50 miles, or within 50 miles of the first station if that one is further away. The fuel it burned to get there is charged at the first stop's price and shown as `fuel.before_first_stop`.
- If no station lies along the route, the nearest one within 150 miles of the start sets the price, with a warning. Beyond that the answer is 422.
- Each stop carries a $5 penalty, plus the fuel for its detour, while stops are being chosen. Without it the cheapest plan makes extra stops to save a few cents. The penalty is never part of the reported cost, and `STOP_PENALTY_USD` in the settings changes it.
- Detour miles are not added to the trip distance or the total.
- OSRM's public server routes for cars. It ignores truck height and weight limits.

## Security

- Debug mode is off unless `.env` turns it on, and the app refuses to start without a secret key.
- Input is validated before any outside call, and coordinates must fall inside the US boundary.
- Each client gets 60 requests a minute. `X-Forwarded-For` is ignored unless `DJANGO_TRUSTED_PROXIES` says how many proxies to trust.
- The map and documentation pages have a nonce-based Content Security Policy, and Leaflet and Swagger UI are loaded with integrity hashes.
- With debug off, HTTP redirects to HTTPS and HSTS is sent. `DJANGO_HTTPS=false` turns that off.
- Logs leave out the addresses and coordinates that users send.

### Behind a TLS proxy

Set these in `.env`, for example with one proxy that sends `X-Forwarded-Proto` and `X-Forwarded-For`:

```
DJANGO_HTTPS=true
DJANGO_TRUSTED_PROXIES=1
DJANGO_ALLOWED_HOSTS=fuel.example.com
```

Without `DJANGO_TRUSTED_PROXIES`, Django sees every request as plain HTTP and keeps redirecting.

## What I would change for production

- Run my own OSRM server with a truck profile. The rate limit here is per client, so many clients together could still overload the public one.
- Load prices from a scheduled job. Docker Compose only loads them when the database is empty.
- Add a health check endpoint and a CI pipeline.

## Code layout

`serializers.py` in `fuelroute` defines what the API accepts and returns, and the OpenAPI schema is generated from it.

| Module in `fuelroute/services` | Job |
|---|---|
| `planner.py` | Runs the steps in order and caches the result |
| `geocoding.py`, `routing.py` | Find places, talk to OSRM |
| `stations.py`, `candidates.py` | Find stations near the route, decide where the first stop may be |
| `optimizer.py` | Chooses stops and amounts. Pure calculation, with no database or HTTP calls |
| `presentation.py` | Turns the result into rounded figures for the serializers |

## Tests

```bash
python manage.py test
```

They need no network. One of them compares the optimizer with a separate exact solution on random trips and checks that the tank never runs dry or overfills. For coverage, which is 100% of lines and branches:

```bash
pip install -r requirements-dev.txt
coverage run manage.py test
coverage report
```

## Data sources

Places: [GeoNames](https://www.geonames.org/) (CC BY 4.0). Interstate exits and map tiles: [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) (ODbL). US boundary: US Census Bureau. Canadian and Mexican borders: Natural Earth. `scripts/build_reference_data.py` shows how the files in `fuelroute/data` were built.
