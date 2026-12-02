# Solar Panel Cleaning Advisor — ECEG 301 Team 5

Tells a solar-field manager whether cleaning the panels is worth the money.

- **Dashboard:** https://solar-cleaning-advisor-siore.vercel.app
  (prototype UI: shown as a signed-in site manager with one paired ESP32; accounts/pairing are mocked, the data, price and decisions are live)
- **Price API:** https://solar-cleaning-advisor-siore.vercel.app/api/price?state=PA
- **Push alerts:** install the free ntfy app and subscribe to the topic stored in the Vercel env var `NTFY_TOPIC`

Two small test panels sit next to the field: one is kept clean and one is left dirty.
An ESP32 measures both and turns the power difference into dollars:

```
% power lost   = (P_clean − P_dirty) / P_clean × 100
kWh lost / yr  = % lost × field's average kWh per year          (manager input)
$ lost / yr    = kWh lost × $/kWh                                (electricity price API)
decision       = CLEAN if $ lost > $ to clean, else DO NOT CLEAN (manager input: wage × hours + supplies)
```

Everything is **displayed per day** (dashboard, .txt report, email, serial): kWh lost/day and $ lost/day = yearly ÷ 365,
plus "cleaning pays for itself in N days" = cost to clean ÷ $ lost per day. CLEAN ⇔ N < 365, the same rule as above.

The result is printed to the serial terminal, shown on the board's NeoPixel
(red = clean, green = don't clean, blue = too dark), and — when Wi-Fi is set up —
sent to the web dashboard, which stores it in Supabase and notifies the manager.

```
INA219 (clean, 0x40) ─┐
                      ├─ I2C ─ ESP32-S3 Feather ── Wi-Fi ──► Vercel API ──► Supabase (history)
INA219 (dirty, 0x41) ─┘   (CircuitPython code.py)               │  ▲
                                                                 │  └── EIA / PJM price API ($/kWh)
                                                                 └──► ntfy push / email to manager
                                                                 └──► Dashboard (charts, .txt report)
```

## Repo layout

| Path | What it is |
|---|---|
| `firmware/code.py` | Runs on the ESP32: reads sensors, integrates energy, decides, reports |
| `firmware/solar_decision.py` | The decision math (pure Python, unit-tested on a laptop) |
| `firmware/root_certs.py` | Root CA certificates the board trusts for HTTPS to Vercel |
| `firmware/settings.toml.example` | Wi-Fi + API settings template for the CIRCUITPY drive |
| `tests/` | `python3 -m unittest discover -s tests` |
| `web/` | Vercel project: dashboard (`index.html`) + API (`api/price`, `api/report`, `api/reports`) |
| `supabase/migrations/` | Database schema (table, RLS, device-token functions) |

## Hardware

- Adafruit Feather ESP32-S3 (4 MB flash / 2 MB PSRAM), CircuitPython 10.3
- 2 × Adafruit INA219 STEMMA QT, daisy-chained on the STEMMA I2C port
  - **0x40** — no address jumper → **cleaned** panel
  - **0x41** — A0 jumper soldered → **uncleaned** panel
- Each panel drives a load of 4 × 150 Ω in parallel (37.5 Ω) through its INA219's Vin+/Vin−.

If the report warns that the uncleaned panel makes *more* power than the cleaned one,
the panels are swapped — change `CLEAN_PANEL_ADDR` / `DIRTY_PANEL_ADDR` in `code.py`.

## Setting up the board

1. Copy `firmware/code.py`, `firmware/solar_decision.py` and `firmware/root_certs.py` to the `CIRCUITPY` drive.
   (`root_certs.py` is required for HTTPS: CircuitPython's built-in certificate list lacks the
   Google Trust Services root that `*.vercel.app` uses, which shows up as `MBEDTLS_ERR_X509_FATAL_ERROR`.)
2. Libraries in `CIRCUITPY/lib`: `adafruit_ina219`, `adafruit_register`, `adafruit_bus_device`,
   `adafruit_requests`, `adafruit_connection_manager`, `neopixel`, `adafruit_pixelbuf`
   (`pip install circup && circup install adafruit_ina219 adafruit_requests neopixel`).
3. Create `CIRCUITPY/settings.toml` from `firmware/settings.toml.example`.
   Without Wi-Fi the board still works, using `FALLBACK_PRICE_PER_KWH` and terminal output only.
4. Open the serial console (Mu, `screen /dev/cu.usbmodem* 115200`, or the VS Code serial monitor).
   Close Thonny when you're not using it: while it holds the serial port it stops `code.py`, so no reports are sent.
   On campus use `bucknell_iot` (open network; register the board's MAC at mydevices.bucknell.edu).

Defaults are **Bucknell University's campus array** ("Bison Solar", Encore Renewable Energy, Dec 2022):
1.76 MW DC (~1.4 MW AC), ~5,000 panels on ~7 acres by the golf course, fixed 25° tilt facing south,
~2.0 million kWh/yr (EIA data via GridInfo). Cleaning cost is an estimate: 64 crew-hours × $25 + $400 = $2,000.
The dashboard's **Site settings** panel starts from these values; edits are saved in the browser and
re-price every measurement (the device supplies the measured % loss). The field card draws the array on a
hillside — 1 icon per N panels, with the brown share equal to the measured power loss.

Manager inputs are at the top of `code.py`: `ANNUAL_KWH`, `CLEANING_HOURLY_WAGE`,
`CLEANING_HOURS`, `CLEANING_SUPPLIES`, `PRICE_STATE`. For the demo, `DECISION_INTERVAL_S = 60`;
a real deployment would use `86400` (once a day, like the flow diagram).

## Web / API (Vercel)

| Endpoint | Purpose |
|---|---|
| `GET /api/price?state=PA&sector=COM` | $/kWh. Default: EIA average retail price for the state. `&source=pjm` uses PJM Data Miner 2 real-time LMP ($/MWh ÷ 1000) when `PJM_API_KEY` is set. Edge-cached 6 h. |
| `POST /api/report` | ESP32 posts each decision (`Authorization: Bearer <SOLAR_DEVICE_TOKEN>`). Stored in Supabase; notifies the manager when cleaning is recommended. |
| `GET /api/reports` | History for the dashboard. |

Environment variables:

| Name | Required | Notes |
|---|---|---|
| `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` | yes | Publishable key only — writes are gated by the device token in the database |
| `NTFY_TOPIC` | optional | Push notifications: install the ntfy app and subscribe to this topic |
| `NOTIFY_EMAIL` + `RESEND_API_KEY` | optional | Email the decision (free key at resend.com) |
| `NOTIFY_ON` | optional | `clean` (default) or `all` |
| `NOTIFY_COOLDOWN_MINUTES` | optional | default 60 — no repeat alerts inside this window |
| `EIA_API_KEY` | optional | Personal EIA key (free); defaults to the public `DEMO_KEY` |
| `PJM_API_KEY`, `PRICE_SOURCE=pjm`, `PJM_ZONE` | optional | Use PJM wholesale prices (zone default `PPL`) |

## Database (Supabase)

`public.cleaning_reports` — one row per decision. RLS: anyone can read; nobody can insert directly.
Inserts go through `public.submit_report(p_token, p_report)`, which checks the SHA-256 of the device
token against `private.device_tokens` (a schema not exposed by the API). To add a device:

```sql
insert into private.device_tokens (token_hash, device_id)
values (encode(sha256(convert_to('<new token>', 'UTF8')), 'hex'), 'my-device');
```

## Limitations / notes for the report

- Two panels are never identical; `PANEL_MATCH_FACTOR` corrects for that (measure clean/dirty ratio while both are clean).
- INA219 accuracy ≈ ±1 %, load resistors ±5 % → losses under `LOSS_THRESHOLD_PERCENT` (1 %) are treated as noise.
- The economic comparison follows the project spec: one year of lost energy vs. one cleaning.
- EIA retail price fits a field that offsets its own electricity use; a merchant field selling to PJM should use `source=pjm`.
