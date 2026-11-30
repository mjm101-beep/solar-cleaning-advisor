// Electricity price lookup -> $/kWh
//
// Sources:
//   eia  (default) - U.S. Energy Information Administration API v2, average retail price
//                    for a state + sector (cents/kWh -> $/kWh). Works with the public
//                    DEMO_KEY; set EIA_API_KEY for a personal key (free, higher limits).
//   pjm            - PJM Data Miner 2 real-time hourly LMP for a zone ($/MWh -> $/kWh).
//                    Needs PJM_API_KEY (free PJM account). Falls back to EIA on any error.

const SECTORS = { RES: "residential", COM: "commercial", IND: "industrial", ALL: "all-sector" };

// Last-resort prices if every API is down (EIA, Sept 2026, cents/kWh -> $/kWh).
const FALLBACK = { PA: 0.1374 };
const FALLBACK_US = 0.13;

function ym(date) {
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, "0")}`;
}

export async function eiaRetailPrice(state = "PA", sector = "COM") {
  const key = process.env.EIA_API_KEY || "DEMO_KEY";
  const start = new Date();
  start.setUTCMonth(start.getUTCMonth() - 9); // only scan recent months (EIA lags ~2-3 months)
  const params = new URLSearchParams({
    api_key: key,
    frequency: "monthly",
    "data[0]": "price",
    "facets[stateid][]": state,
    "facets[sectorid][]": sector,
    "sort[0][column]": "period",
    "sort[0][direction]": "desc",
    start: ym(start),
    length: "1",
  });
  const res = await fetch(`https://api.eia.gov/v2/electricity/retail-sales/data/?${params}`, {
    signal: AbortSignal.timeout(50000),
  });
  if (!res.ok) throw new Error(`EIA HTTP ${res.status}`);
  const json = await res.json();
  const row = json?.response?.data?.[0];
  if (!row || row.price == null) throw new Error("EIA returned no price");
  return {
    price_per_kwh: Number(row.price) / 100,
    source: `EIA ${SECTORS[sector] || sector} avg ${state} ${row.period}`,
    provider: "eia",
    period: row.period,
  };
}

function pjmDate(d) {
  // PJM wants Eastern-time "MM/DD/YYYY HH:mm"; a 3-day window comfortably covers "latest"
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getUTCMonth() + 1)}/${p(d.getUTCDate())}/${d.getUTCFullYear()} 00:00`;
}

export async function pjmLmpPrice(zone = process.env.PJM_ZONE || "PPL") {
  const key = process.env.PJM_API_KEY;
  if (!key) throw new Error("PJM_API_KEY is not set");
  const now = new Date();
  const from = new Date(now.getTime() - 3 * 86400000);
  const to = new Date(now.getTime() + 86400000);
  const params = new URLSearchParams({
    rowCount: "1",
    startRow: "1",
    sort: "datetime_beginning_ept",
    order: "Desc",
    pnode_name: zone,
    type: "ZONE",
    datetime_beginning_ept: `${pjmDate(from)}to${pjmDate(to)}`,
    fields: "datetime_beginning_ept,pnode_name,total_lmp_rt",
  });
  const res = await fetch(`https://api.pjm.com/api/v1/rt_hrl_lmps?${params}`, {
    headers: { "Ocp-Apim-Subscription-Key": key },
    signal: AbortSignal.timeout(30000),
  });
  if (!res.ok) throw new Error(`PJM HTTP ${res.status}`);
  const json = await res.json();
  const row = json?.items?.[0];
  if (!row || row.total_lmp_rt == null) throw new Error("PJM returned no LMP");
  return {
    price_per_kwh: Number(row.total_lmp_rt) / 1000, // $/MWh -> $/kWh
    source: `PJM real-time LMP ${row.pnode_name} ${row.datetime_beginning_ept}`,
    provider: "pjm",
    period: row.datetime_beginning_ept,
  };
}

// Returns { price_per_kwh, source, provider, period, warnings[] } and never throws.
export async function getPrice({ source, state, sector } = {}) {
  const warnings = [];
  const wanted = (source || process.env.PRICE_SOURCE || "eia").toLowerCase();

  if (wanted === "pjm") {
    try {
      return { ...(await pjmLmpPrice()), warnings };
    } catch (e) {
      warnings.push(`PJM failed (${e.message}); using EIA`);
    }
  }
  try {
    return { ...(await eiaRetailPrice(state, sector)), warnings };
  } catch (e) {
    warnings.push(`EIA failed (${e.message}); using built-in fallback`);
  }
  return {
    price_per_kwh: FALLBACK[state] ?? FALLBACK_US,
    source: FALLBACK[state] ? `fallback EIA commercial avg ${state} 2026-09` : "fallback US avg",
    provider: "fallback",
    period: null,
    warnings,
  };
}
