// POST /api/report   (Authorization: Bearer <SOLAR_DEVICE_TOKEN>)
// Body: the decision JSON the ESP32 builds in code.py.
// Saves it in Supabase and, when cleaning is recommended, notifies the manager.
import { rpc, select } from "../lib/supabase.js";
import { notificationsConfigured, sendNotification, shouldNotify } from "../lib/notify.js";

const NUMBER_FIELDS = [
  "clean_power_w", "dirty_power_w", "loss_percent", "annual_kwh", "kwh_lost",
  "price_per_kwh", "dollars_lost", "cleaning_cost",
];
const DECISIONS = ["CLEAN", "DO_NOT_CLEAN", "INSUFFICIENT_LIGHT"];

export default async function handler(req, res) {
  if (req.method !== "POST") {
    res.setHeader("Allow", "POST");
    return res.status(405).json({ ok: false, error: "POST only" });
  }

  const token = (req.headers.authorization || "").replace(/^Bearer\s+/i, "");
  if (!token) return res.status(401).json({ ok: false, error: "missing device token" });

  const r = typeof req.body === "string" ? JSON.parse(req.body || "{}") : req.body || {};
  for (const f of NUMBER_FIELDS) {
    if (typeof r[f] !== "number" || !Number.isFinite(r[f])) {
      return res.status(400).json({ ok: false, error: `field ${f} must be a number` });
    }
  }
  if (!DECISIONS.includes(r.decision)) {
    return res.status(400).json({ ok: false, error: "bad decision value" });
  }

  let row;
  try {
    // submit_report() rejects the call unless the token matches a registered device
    row = await rpc("submit_report", { p_token: token, p_report: { ...r, notified: false } });
  } catch (e) {
    return res.status(e.status || 500).json({ ok: false, error: e.message });
  }

  let notified = false;
  let notifyError = null;
  if (notificationsConfigured() && shouldNotify(r.decision)) {
    try {
      // don't spam: at most one notification per cooldown window unless the decision changed
      const cooldownMin = Number(process.env.NOTIFY_COOLDOWN_MINUTES || 60);
      const since = new Date(Date.now() - cooldownMin * 60000).toISOString();
      const recent = await select(
        "cleaning_reports",
        `select=id,decision&notified=eq.true&created_at=gte.${encodeURIComponent(since)}&order=created_at.desc&limit=1`,
      );
      if (!recent.length || recent[0].decision !== r.decision) {
        const host = req.headers["x-forwarded-host"] || req.headers.host;
        await sendNotification(row, `https://${host}/`);
        await rpc("mark_report_notified", { p_token: token, p_id: row.id });
        notified = true;
      }
    } catch (e) {
      notifyError = e.message;
      console.error("notification failed:", e);
    }
  }

  return res.status(200).json({
    ok: true,
    id: row.id,
    created_at: row.created_at,
    decision: row.decision,
    notified,
    ...(notifyError ? { notify_error: notifyError } : {}),
  });
}
