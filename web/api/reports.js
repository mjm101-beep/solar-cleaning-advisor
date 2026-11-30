// GET /api/reports?limit=200  -> newest reports first (used by the dashboard)
import { select } from "../lib/supabase.js";

export default async function handler(req, res) {
  const limit = Math.min(Math.max(parseInt(req.query.limit, 10) || 200, 1), 1000);
  try {
    const rows = await select("cleaning_reports", `select=*&order=created_at.desc&limit=${limit}`);
    res.setHeader("Cache-Control", "no-store");
    return res.status(200).json({ reports: rows });
  } catch (e) {
    return res.status(500).json({ error: e.message });
  }
}
