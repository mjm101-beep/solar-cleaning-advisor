# solar_decision.py
# ECEG 301 Team 5 - Solar Panel Cleaning Advisor
#
# The decision math, kept separate from the hardware code so it can be
# unit-tested on a laptop (regular Python) and run unchanged on the ESP32
# (CircuitPython).
#
#   1. % power lost to dirt = (clean - dirty) / clean * 100
#   2. kWh lost per year    = % lost * average kWh the field makes per year
#   3. $ lost per year      = kWh lost * $/kWh (from the price API)
#   4. If $ lost > $ to clean the field  ->  CLEAN, otherwise DO NOT CLEAN

CLEAN = "CLEAN"
DO_NOT_CLEAN = "DO_NOT_CLEAN"
INSUFFICIENT_LIGHT = "INSUFFICIENT_LIGHT"


def cleaning_cost(hourly_wage, hours, supplies=0.0):
    """Cost to clean the whole field once (labor + water/cleanser)."""
    return hourly_wage * hours + supplies


def percent_loss(clean, dirty, match_factor=1.0):
    """Percent of power (or energy) the dirty panel loses compared to the clean one.

    `match_factor` corrects for the two test panels not being perfectly identical:
    measure clean/dirty while BOTH panels are clean and enter that ratio
    (1.0 = assume identical panels).
    Returns 0.0 if the dirty panel made as much or more than the clean one.
    """
    if clean <= 0:
        return 0.0
    loss = (clean - dirty * match_factor) / clean * 100.0
    return loss if loss > 0 else 0.0


DAYS_PER_YEAR = 365


def evaluate(clean_wh, dirty_wh, avg_clean_power_w, annual_kwh, price_per_kwh,
             cost_to_clean, min_clean_power_w=0.005, loss_threshold_percent=1.0,
             match_factor=1.0):
    """Run the full cleaning decision and return a dict with every number.

    clean_wh / dirty_wh   energy each test panel produced over the measuring period
    avg_clean_power_w     average power of the clean panel (used to detect darkness)
    annual_kwh            manager input - average kWh the solar field makes per year
    price_per_kwh         $/kWh from the electricity price API
    cost_to_clean         manager input - $ to clean the whole field once
    """
    result = {
        "loss_percent": 0.0,
        "kwh_lost": 0.0,
        "dollars_lost": 0.0,
        "kwh_lost_per_day": 0.0,
        "dollars_lost_per_day": 0.0,
        "payback_days": None,          # days of dirt losses that add up to one cleaning
        "cleaning_cost": cost_to_clean,
        "net_savings": -cost_to_clean,
        "break_even_loss_percent": None,
        "decision": DO_NOT_CLEAN,
        "reason": "",
    }

    if annual_kwh > 0 and price_per_kwh > 0:
        result["break_even_loss_percent"] = cost_to_clean / (annual_kwh * price_per_kwh) * 100.0

    # Not enough sunlight to compare the panels (night, heavy clouds, indoors).
    if avg_clean_power_w < min_clean_power_w:
        result["decision"] = INSUFFICIENT_LIGHT
        result["reason"] = "Clean panel averaged %.4f W (< %.4f W). Too dark to compare panels." % (
            avg_clean_power_w, min_clean_power_w)
        return result

    loss = percent_loss(clean_wh, dirty_wh, match_factor)
    kwh_lost = loss / 100.0 * annual_kwh
    dollars_lost = kwh_lost * price_per_kwh

    result["loss_percent"] = loss
    result["kwh_lost"] = kwh_lost
    result["dollars_lost"] = dollars_lost
    result["net_savings"] = dollars_lost - cost_to_clean
    # Shown per day: a year of losses / 365. Cleaning pays for itself in cost / ($ lost per day) days.
    result["kwh_lost_per_day"] = kwh_lost / DAYS_PER_YEAR
    result["dollars_lost_per_day"] = dollars_lost / DAYS_PER_YEAR
    if dollars_lost > 0:
        result["payback_days"] = cost_to_clean / result["dollars_lost_per_day"]

    # Flow diagram, first diamond: is the uncleaned power noticeably lower than the cleaned?
    if loss < loss_threshold_percent:
        result["reason"] = "Power loss %.2f%% is below the %.2f%% measurement threshold." % (
            loss, loss_threshold_percent)
        return result

    # Flow diagram, second diamond: does dirt cost more than cleaning?
    # (a year of losses > one cleaning  <=>  cleaning pays for itself in under 365 days)
    per_day = result["dollars_lost_per_day"]
    days = result["payback_days"]
    if dollars_lost > cost_to_clean:
        result["decision"] = CLEAN
        result["reason"] = "Dirt costs $%.2f/day; the $%.2f cleaning pays for itself in %.0f days." % (
            per_day, cost_to_clean, days)
    else:
        result["reason"] = "Dirt costs $%.2f/day; the $%.2f cleaning would take %.0f days (over a year) to pay off." % (
            per_day, cost_to_clean, days)
    return result


def format_report(r, clean_w, dirty_w, price_per_kwh, price_source, annual_kwh,
                  period_s=None, timestamp=None):
    """Human-readable report printed to the terminal (same text the dashboard offers as .txt)."""
    labels = {CLEAN: "CLEAN THE PANELS",
              DO_NOT_CLEAN: "DO NOT CLEAN",
              INSUFFICIENT_LIGHT: "NO DECISION - NOT ENOUGH LIGHT"}
    lines = [
        "=" * 52,
        "  SOLAR PANEL CLEANING REPORT",
    ]
    if timestamp:
        lines.append("  " + timestamp)
    lines += [
        "=" * 52,
        "Cleaned panel power    : %8.4f W" % clean_w,
        "Uncleaned panel power  : %8.4f W" % dirty_w,
    ]
    if period_s:
        lines.append("Measured over          : %8.0f s" % period_s)
    lines += [
        "Power lost to dirt     : %8.2f %%" % r["loss_percent"],
        "-" * 52,
        "Field output per day   : %10.1f kWh" % (annual_kwh / DAYS_PER_YEAR),
        "Energy lost per day    : %10.1f kWh" % r["kwh_lost_per_day"],
        "Electricity price      : $%9.4f /kWh  (%s)" % (price_per_kwh, price_source),
        "Money lost per day     : $%9.2f" % r["dollars_lost_per_day"],
        "Cost to clean          : $%9.2f" % r["cleaning_cost"],
    ]
    if r["payback_days"] is not None:
        lines.append("Cleaning pays off in   : %8.0f days  (clean if under %d)" % (r["payback_days"], DAYS_PER_YEAR))
    if r["break_even_loss_percent"] is not None:
        lines.append("Break-even power loss  : %8.2f %%" % r["break_even_loss_percent"])
    lines += [
        "-" * 52,
        ">>> DECISION: " + labels.get(r["decision"], r["decision"]),
        "    " + r["reason"],
        "=" * 52,
    ]
    return "\n".join(lines)
