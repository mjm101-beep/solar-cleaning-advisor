// GET /api/price?state=PA&sector=COM&source=eia|pjm
// -> { price_per_kwh, source, provider, period, warnings }
// Called by the ESP32 before each decision. Cached at Vercel's edge for 6 h
// (prices are monthly/hourly averages, and this keeps us well inside API rate limits).
import { getPrice } from "../lib/price.js";

export default async function handler(req, res) {
  const state = String(req.query.state || "PA").toUpperCase();
  const sector = String(req.query.sector || "COM").toUpperCase();
  const source = req.query.source ? String(req.query.source) : undefined;

  if (!/^[A-Z]{2}$/.test(state) || !["RES", "COM", "IND", "ALL"].includes(sector)) {
    return res.status(400).json({ error: "state must be a 2-letter code; sector RES|COM|IND|ALL" });
  }

  const price = await getPrice({ source, state, sector });
  const cache = price.provider === "fallback"
    ? "public, s-maxage=300"
    : "public, s-maxage=21600, stale-while-revalidate=86400";
  res.setHeader("Cache-Control", cache);
  return res.status(200).json({ ...price, fetched_at: new Date().toISOString() });
}
