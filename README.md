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
  4. Cost Rs 55,000/kW. Payback is on the full cost. The PM Surya Ghar subsidy is OFF by default
     because the scheme can change or end; its rates live in app/data/subsidy.json with an
     "as_of" date. Turn it on per request (include_subsidy=true), with SUBSIDY_ENABLED=1, or in
     the file. When on, the response adds a `subsidy` block with amount, net cost and payback.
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

## Streamlit UI

```bash
scripts/run_ui.sh          # offline test data, no Google calls
scripts/run_ui.sh google   # real Google Maps API (uses the key in .env)
```

Then open http://localhost:8501. The server binds to 127.0.0.1 only; to use it from another
machine, forward the port over SSH (`ssh -N -L 8501:localhost:8501 <server>`) rather than
exposing it.

The page takes the API's inputs and shows every output field, the satellite tile, and an overlay of
what the analysis found (roof outline, usable roof, obstructions, trees, shade ring). The
screenshots below use the offline test data: synthetic tiles and sample addresses.

![Inputs and the live step tracker](docs/screenshots/estimate.png)

![Roof analysis: the tile and what was measured on it](docs/screenshots/roof-analysis.png)

![Payback over 25 years, with and without the subsidy](docs/screenshots/payback.png)

## Request / response

```json
{"address": "Plot 12, N-4 CIDCO", "monthly_bill": 3500, "property_type": "independent",
 "roof_area_sqft": null, "include_subsidy": false, "include_images": false}
```

Optional `latitude` and `longitude` (both or neither) pin the exact roof. Many Indian addresses
geocode only to a neighbourhood or a nearby landmark, and then the roof is not measured. With a
pin, geocoding is skipped and the satellite image is taken at the pin. In the UI this is the
"Exact roof location" field: paste coordinates from Google Maps (right-click the roof, click the
numbers) or a Maps link containing `@lat,lng`.

The response includes `system_size_kw` {min, max}, `recommended_kw`, `size_limited_by`
(bill / roof / residential_cap), `roof_area_m2` and `roof_area_source`, `cost`, `payback` (full cost), `subsidy` (only when on),
`image_analysis`, `images` (base64 PNGs when `include_images` is true), `confidence` with `confidence_reasons`, an `explanation`, and `api_calls`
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

- Roof measurement is classical computer vision (OpenCV GrabCut seeded at the roof, no trained
  model). It is within about 10% on the synthetic tiles (30% worst case). On real Google tiles it
  finds roofs in open and medium-density areas but can miss in dense blocks, where pinning the roof
  or uploading your own image helps. Real tiles are not in the tests, since Google's terms do not
  allow storing its imagery.
- Shading from taller neighbouring buildings cannot be seen in a top-down tile.
- Tariff is a blended MSEDCL average, not the full slab calculation.
