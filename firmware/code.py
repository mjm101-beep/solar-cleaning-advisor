# code.py
# ECEG 301 Team 5 - Solar Panel Cleaning Advisor
# Board: Adafruit Feather ESP32-S3 (CircuitPython 10) + two INA219 current/voltage sensors
#
# What it does (matches our flow diagram):
#   1. Measure the cleaned and the uncleaned test panel with the INA219s
#   2. Integrate power into energy over a measuring period
#   3. % power lost to dirt = (clean - dirty) / clean * 100
#   4. kWh lost per year = % lost * field's average kWh per year   (user input)
#   5. $ lost per year   = kWh lost * $/kWh from the electricity price API
#   6. $ lost > $ to clean (user input)  ->  CLEAN, otherwise DO NOT CLEAN
#   7. Print the report to the terminal, light the NeoPixel, and (if Wi-Fi is set up)
#      send it to the dashboard, which saves it and emails/notifies the manager.
#
# The math lives in solar_decision.py so it can be tested on a laptop.

import os
import time

import board
from adafruit_ina219 import INA219, ADCResolution

import solar_decision as sd

# =============================================================================
# USER INPUTS  (defaults = Bucknell University's campus solar array; keep in sync with the dashboard)
# =============================================================================
# Average energy the solar field produces per year.
# Bucknell's 1.76 MW DC array (~5,000 panels, by the golf course) makes about
# 2.0 million kWh/yr (EIA data) = ~5,480 kWh per day.
ANNUAL_KWH = 2000000

# Cost to clean the whole field once = hourly wage * hours worked + supplies.
# Estimate: ~5,000 panels at ~80 panels per crew-hour = 64 labor-hours at $25/h,
# plus $400 of deionized water, brushes and equipment rental  -> $2,000 per cleaning.
CLEANING_HOURLY_WAGE = 25.00   # $/hour
CLEANING_HOURS = 64            # total labor-hours
CLEANING_SUPPLIES = 400.00     # $ water, cleanser, equipment
CLEANING_COST = sd.cleaning_cost(CLEANING_HOURLY_WAGE, CLEANING_HOURS, CLEANING_SUPPLIES)

# Where the field is - used to look up the electricity price (2-letter state code).
PRICE_STATE = "PA"
# Price used when there is no internet connection ($/kWh).
# EIA average PA commercial price, Sept 2026 = 13.74 cents/kWh.
FALLBACK_PRICE_PER_KWH = 0.1374

# =============================================================================
# SYSTEM SETTINGS
# =============================================================================
# I2C addresses of the two INA219 boards.
#   0x40 = INA219 with no address jumper ("PANEL 1" in our first test code)
#   0x41 = INA219 with the A0 jumper soldered ("PANEL 2")
# If the report warns that the uncleaned panel makes MORE power, swap these two.
CLEAN_PANEL_ADDR = 0x40
DIRTY_PANEL_ADDR = 0x41

SAMPLE_INTERVAL_S = 2          # seconds between sensor readings
DECISION_INTERVAL_S = 60       # DEMO: decide every 60 s.  Real field: 86400 (once a day)
PRICE_REFRESH_S = 3600         # re-download the electricity price at most once an hour
PRINT_EVERY_SAMPLE = True      # print live readings between decisions

MIN_CLEAN_POWER_W = 0.005      # below this the clean panel is "in the dark" -> no decision
LOSS_THRESHOLD_PERCENT = 1.0   # smaller differences are sensor / panel tolerance
# Panel matching: with BOTH panels clean, measure clean_power / dirty_power and put it here.
PANEL_MATCH_FACTOR = 1.0

# Read from settings.toml on the CIRCUITPY drive (see settings.toml.example)
WIFI_SSID = os.getenv("CIRCUITPY_WIFI_SSID")
WIFI_PASSWORD = os.getenv("CIRCUITPY_WIFI_PASSWORD")
API_BASE = os.getenv("SOLAR_API_BASE")            # e.g. https://solar-cleaning-advisor.vercel.app
DEVICE_TOKEN = os.getenv("SOLAR_DEVICE_TOKEN")    # lets the dashboard accept our reports


# =============================================================================
# STATUS LED (on-board NeoPixel): red = clean, green = don't clean, blue = too dark
# =============================================================================
pixel = None
try:
    import digitalio
    import neopixel
    if hasattr(board, "NEOPIXEL_POWER"):
        _np_power = digitalio.DigitalInOut(board.NEOPIXEL_POWER)
        _np_power.switch_to_output(value=True)
    pixel = neopixel.NeoPixel(board.NEOPIXEL, 1, brightness=0.15)
except Exception as e:  # LED is optional
    print("NeoPixel not available:", e)

LED_COLORS = {
    sd.CLEAN: (255, 0, 0),
    sd.DO_NOT_CLEAN: (0, 255, 0),
    sd.INSUFFICIENT_LIGHT: (0, 0, 255),
    "MEASURING": (40, 40, 40),
}


def set_led(state):
    if pixel is not None:
        pixel[0] = LED_COLORS.get(state, (0, 0, 0))


# =============================================================================
# SENSORS
# =============================================================================
i2c = board.STEMMA_I2C()


def make_sensor(addr):
    s = INA219(i2c, addr=addr)
    s.set_calibration_16V_400mA()            # better resolution for small panels (< 16 V, < 400 mA)
    s.bus_adc_resolution = ADCResolution.ADCRES_12BIT_32S    # each reading = average of 32
    s.shunt_adc_resolution = ADCResolution.ADCRES_12BIT_32S
    return s


clean_sensor = make_sensor(CLEAN_PANEL_ADDR)
dirty_sensor = make_sensor(DIRTY_PANEL_ADDR)


def read_panel(sensor):
    """Return (volts, amps, watts) produced by one panel."""
    volts = sensor.bus_voltage + sensor.shunt_voltage   # panel voltage
    amps = sensor.current / 1000.0                       # mA -> A
    watts = volts * amps
    if watts < 0:                                        # tiny negative = sensor noise
        watts = 0.0
    return volts, amps, watts


# =============================================================================
# WI-FI + WEB (optional - everything still works offline with terminal output)
# =============================================================================
requests = None
_ca_index = 0          # which root certificate (root_certs.ROOT_CAS) the HTTPS context trusts


def make_ssl_context():
    import ssl
    ctx = ssl.create_default_context()
    try:
        from root_certs import ROOT_CAS
        ctx.load_verify_locations(cadata=ROOT_CAS[_ca_index % len(ROOT_CAS)][1])
    except ImportError:
        print("root_certs.py missing - using built-in certificates")
    return ctx


def is_cert_error(e):
    return "X509" in str(e) or -12288 in getattr(e, "args", ())


def on_cert_error():
    """Vercel's certificate chain changed: trust the next root CA and rebuild the session."""
    global _ca_index, requests
    from root_certs import ROOT_CAS
    _ca_index += 1
    requests = None
    print("HTTPS certificate rejected - switching to", ROOT_CAS[_ca_index % len(ROOT_CAS)][0])


def connect_wifi():
    global requests
    if not WIFI_SSID:
        print("Wi-Fi not configured (no CIRCUITPY_WIFI_SSID in settings.toml) -> offline mode")
        return
    try:
        import wifi
        import adafruit_connection_manager
        import adafruit_requests
        if not wifi.radio.connected:
            print("Connecting to Wi-Fi", WIFI_SSID, "...")
            wifi.radio.connect(WIFI_SSID, WIFI_PASSWORD)
        print("Wi-Fi connected, IP", wifi.radio.ipv4_address)
        pool = adafruit_connection_manager.get_radio_socketpool(wifi.radio)
        requests = adafruit_requests.Session(pool, make_ssl_context())
    except Exception as e:
        print("Wi-Fi failed:", e, "-> offline mode")
        requests = None


def online():
    """True if we can talk to the internet; reconnects if Wi-Fi dropped."""
    if not WIFI_SSID or not API_BASE:
        return False
    try:
        import wifi
        if requests is None or not wifi.radio.connected:
            connect_wifi()
    except Exception:
        return False
    return requests is not None


_price = {"value": FALLBACK_PRICE_PER_KWH, "source": "fallback (offline)", "at": None}


def get_price():
    """$/kWh from the price API (cached), or the fallback price when offline."""
    now = time.monotonic()
    fresh = _price["at"] is not None and now - _price["at"] < PRICE_REFRESH_S
    if fresh or not online():
        return _price["value"], _price["source"]
    try:
        r = requests.get(API_BASE + "/api/price?state=" + PRICE_STATE, timeout=60)
        data = r.json()
        r.close()
        _price["value"] = float(data["price_per_kwh"])
        _price["source"] = data.get("source", "API")
        _price["at"] = now
    except Exception as e:
        print("Price API failed:", e, "- using", _price["source"])
        if is_cert_error(e):
            on_cert_error()
    return _price["value"], _price["source"]


def send_report(payload):
    """POST the decision to the dashboard API (it stores it and notifies the manager)."""
    if not DEVICE_TOKEN or not online():
        return
    try:
        r = requests.post(API_BASE + "/api/report", json=payload, timeout=30,
                          headers={"Authorization": "Bearer " + DEVICE_TOKEN})
        data = r.json()
        r.close()
        if data.get("ok"):
            note = " - manager notified" if data.get("notified") else ""
            print("Report #%s saved to dashboard%s" % (data.get("id"), note))
        else:
            print("Dashboard rejected report:", data.get("error"))
    except Exception as e:
        print("Could not send report:", e)
        if is_cert_error(e):
            on_cert_error()


# =============================================================================
# MAIN LOOP
# =============================================================================
print()
print("SOLAR PANEL CLEANING ADVISOR - ECEG 301 Team 5")
print("Clean panel INA219 @ %s, uncleaned panel INA219 @ %s" % (hex(CLEAN_PANEL_ADDR), hex(DIRTY_PANEL_ADDR)))
print("Field: %d kWh/yr | cleaning cost $%.2f | decision every %d s" % (ANNUAL_KWH, CLEANING_COST, DECISION_INTERVAL_S))
connect_wifi()
set_led("MEASURING")


def new_period():
    # energy kept as integer nanojoules (uW * ms) so a full day of samples adds up exactly
    return {"start_ns": time.monotonic_ns(), "last_ns": time.monotonic_ns(),
            "clean_nj": 0, "dirty_nj": 0, "samples": 0}


period = new_period()

while True:
    try:
        vc, ic, pc = read_panel(clean_sensor)
        vd, idirty, pd = read_panel(dirty_sensor)
    except OSError as e:                 # loose wire / sensor not answering
        print("Sensor read error:", e)
        time.sleep(SAMPLE_INTERVAL_S)
        continue

    now_ns = time.monotonic_ns()
    dt_ms = (now_ns - period["last_ns"]) // 1000000
    period["last_ns"] = now_ns
    period["clean_nj"] += int(pc * 1000000) * dt_ms
    period["dirty_nj"] += int(pd * 1000000) * dt_ms
    period["samples"] += 1

    if PRINT_EVERY_SAMPLE:
        print("clean %.3f V %.2f mA %.4f W | uncleaned %.3f V %.2f mA %.4f W" % (
            vc, ic * 1000, pc, vd, idirty * 1000, pd))

    elapsed_s = (now_ns - period["start_ns"]) / 1e9
    if elapsed_s >= DECISION_INTERVAL_S:
        clean_wh = period["clean_nj"] / 3.6e12
        dirty_wh = period["dirty_nj"] / 3.6e12
        avg_clean_w = clean_wh * 3600 / elapsed_s
        avg_dirty_w = dirty_wh * 3600 / elapsed_s

        price, price_source = get_price()
        result = sd.evaluate(clean_wh, dirty_wh, avg_clean_w, ANNUAL_KWH, price, CLEANING_COST,
                             MIN_CLEAN_POWER_W, LOSS_THRESHOLD_PERCENT, PANEL_MATCH_FACTOR)

        print(sd.format_report(result, avg_clean_w, avg_dirty_w, price, price_source,
                               ANNUAL_KWH, elapsed_s))
        if avg_clean_w >= MIN_CLEAN_POWER_W and avg_dirty_w > avg_clean_w * 1.05:
            print("WARNING: the 'uncleaned' sensor (%s) reads MORE power than the 'cleaned' one (%s)."
                  % (hex(DIRTY_PANEL_ADDR), hex(CLEAN_PANEL_ADDR)))
            print("         Check which panel is which, or swap CLEAN_PANEL_ADDR / DIRTY_PANEL_ADDR.")

        set_led(result["decision"])
        send_report({
            "clean_power_w": avg_clean_w,
            "dirty_power_w": avg_dirty_w,
            "clean_energy_wh": clean_wh,
            "dirty_energy_wh": dirty_wh,
            "period_seconds": int(elapsed_s),
            "sample_count": period["samples"],
            "loss_percent": result["loss_percent"],
            "annual_kwh": ANNUAL_KWH,
            "kwh_lost": result["kwh_lost"],
            "price_per_kwh": price,
            "price_source": price_source,
            "dollars_lost": result["dollars_lost"],
            "cleaning_cost": CLEANING_COST,
            "decision": result["decision"],
        })
        period = new_period()

    time.sleep(SAMPLE_INTERVAL_S)
