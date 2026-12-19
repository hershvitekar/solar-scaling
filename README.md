# Solar Rooftop Pre-Screening API

Estimates rooftop solar size, cost, PM Surya Ghar subsidy, savings and payback for an address in
Chhatrapati Sambhajinagar, from a monthly electricity bill and property type.

## How an estimate is made

```text
POST /estimate
  1. Geocode the address (cached per address). Not found -> 400, outside the city -> 422,
     no API key -> 503 (never a silent fake location).
  2. If the geocode is a specific building (ROOFTOP / RANGE_INTERPOLATED), fetch the zoom-20
     satellite tile (cached per point, reused only within 3 m) and measure:
       roof outline -> roof area (m², from the tile's real ground resolution)
       tanks/headrooms on the roof -> usable fraction
       trees on / around the roof -> shading factor
     Area-level geocodes ("Garkheda") skip the image: the tile centre is not the customer's roof.
  3. Size = what the bill needs, capped by what the roof holds:
       units/month = (bill - fixed charge) / effective tariff
       need kW     = units x 12 / (1450 kWh/kWp/yr x shading)
       roof kW     = roof m² x usable fraction / 10 m² per kW
     Roof area comes from the image, else from `roof_area_sqft` if given, else a neighbourhood prior.
  4. Cost Rs 55,000/kW, minus PM Surya Ghar subsidy for independent houses
     (Rs 30,000/kW up to 2 kW + Rs 18,000 for the 3rd kW, max Rs 78,000). Payback on net cost.
  5. Confidence reflects what the estimate rests on (measured roof, precise location, bill,
     image). No image or an assumed roof never gives "high".
```

The estimate is recomputed on every request, so bill, property type and roof area always count.
Only the paid API calls are cached. All assumptions live in `app/config.py` and can be overridden by
environment variables.

## Setup

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env   # then add your key
./venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`SOLAR_PROVIDER=fixture` runs fully offline on the test fixtures (no Google calls).

## Request / response

```json
{"address": "Plot 12, N-4 CIDCO", "monthly_bill": 3500, "property_type": "independent", "roof_area_sqft": null}
```

The response includes `system_size_kw` {min, max}, `recommended_kw`, `size_limited_by`
(bill / roof / residential_cap), `roof_area_m2` and `roof_area_source`, `cost`, `subsidy`,
`net_cost`, `payback`, `confidence` with `confidence_reasons`, an `explanation`, and `api_calls`
(paid calls made for this request).

## Tests

```bash
./venv/bin/python -m pytest -q
```

Tests never call Google: a guard fails any real HTTP request. The fixtures in `tests/fixtures`
were produced by a Claude subagent acting as the Geocoding and Static Maps APIs
(`api_standin.json`: Google-format geocode responses including ZERO_RESULTS, partial matches and an
out-of-city match, plus scene descriptions of each rooftop). `scripts/render_fixtures.py` renders the
scenes into synthetic satellite tiles; `scripts/check_fixtures.py` compares the image analysis
against the subagent's expected roof areas.

## Known limits

- Roof measurement is a colour-region heuristic. It works on clean synthetic tiles (within about
  10%, 30% worst case) and has not yet been checked against real Google tiles.
- Shading from taller neighbouring buildings cannot be seen in a top-down tile.
- Tariff is a blended MSEDCL average, not the full slab calculation.
