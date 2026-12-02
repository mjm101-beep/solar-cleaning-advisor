// Sends the cleaning decision to the solar-field manager.
//
// Configure with environment variables on Vercel (any combination works):
//   NTFY_TOPIC      push notification to the ntfy phone app / https://ntfy.sh/<topic> (no account needed)
//   NOTIFY_EMAIL    manager's email address  } both needed for email
//   RESEND_API_KEY  free key from resend.com } (sent from onboarding@resend.dev unless RESEND_FROM is set)
//   NOTIFY_ON       "clean" (default) = only when cleaning is recommended, "all" = every decision

function money(n) {
  return "$" + Number(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function buildMessage(r, dashboardUrl) {
  const clean = r.decision === "CLEAN";
  const title = clean ? "Solar panels: CLEAN recommended" : "Solar panels: no cleaning needed";
  const body = [
    clean ? "Cleaning the solar field is recommended." : "Cleaning is not worth it right now.",
    "",
    `Power lost to dirt:   ${Number(r.loss_percent).toFixed(2)} %`,
    `Energy lost per day:  ${(r.kwh_lost / 365).toFixed(1)} kWh`,
    `Electricity price:    $${Number(r.price_per_kwh).toFixed(4)}/kWh (${r.price_source})`,
    `Money lost per day:   ${money(r.dollars_lost / 365)}`,
    `Cost to clean:        ${money(r.cleaning_cost)}`,
    `Pays for itself in:   ${r.dollars_lost > 0 ? Math.round(r.cleaning_cost / (r.dollars_lost / 365)) + " days" : "never"} (clean if under 365)`,
    "",
    `Dashboard: ${dashboardUrl}`,
  ].join("\n");
  return { title, body, clean };
}

export function notificationsConfigured() {
  return Boolean(process.env.NTFY_TOPIC || (process.env.NOTIFY_EMAIL && process.env.RESEND_API_KEY));
}

export function shouldNotify(decision) {
  if (decision === "INSUFFICIENT_LIGHT") return false;
  if ((process.env.NOTIFY_ON || "clean").toLowerCase() === "all") return true;
  return decision === "CLEAN";
}

export async function sendNotification(report, dashboardUrl) {
  const { title, body, clean } = buildMessage(report, dashboardUrl);
  const sent = [];
  const email = process.env.NOTIFY_EMAIL;
  const topic = process.env.NTFY_TOPIC;

  if (email && process.env.RESEND_API_KEY) {
    const res = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${process.env.RESEND_API_KEY}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        from: process.env.RESEND_FROM || "Solar Cleaning Advisor <onboarding@resend.dev>",
        to: [email],
        subject: title,
        text: body,
      }),
    });
    if (!res.ok) throw new Error(`Resend HTTP ${res.status}: ${await res.text()}`);
    sent.push("email");
  }

  if (topic) {
    const headers = {
      Title: title,
      Priority: clean ? "high" : "default",
      Tags: clean ? "warning,sunny" : "white_check_mark,sunny",
      Click: dashboardUrl,
    };
    const res = await fetch(`https://ntfy.sh/${encodeURIComponent(topic)}`, {
      method: "POST",
      headers,
      body,
    });
    if (!res.ok) throw new Error(`ntfy HTTP ${res.status}: ${await res.text()}`);
    sent.push("push");
  }
  return sent;
}
