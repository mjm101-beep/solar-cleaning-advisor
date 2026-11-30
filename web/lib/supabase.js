// Minimal Supabase REST client (no npm dependencies).
// Uses the PUBLISHABLE key only: reads are allowed by RLS, writes go through
// SECURITY DEFINER functions that check the ESP32's device token.

const URL_ = process.env.SUPABASE_URL;
const KEY = process.env.SUPABASE_PUBLISHABLE_KEY;

function headers(extra = {}) {
  if (!URL_ || !KEY) throw new Error("SUPABASE_URL / SUPABASE_PUBLISHABLE_KEY not configured");
  return { apikey: KEY, "Content-Type": "application/json", ...extra };
}

export async function rpc(fn, args) {
  const res = await fetch(`${URL_}/rest/v1/rpc/${fn}`, {
    method: "POST",
    headers: headers(),
    body: JSON.stringify(args),
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    const err = new Error(data?.message || `Supabase HTTP ${res.status}`);
    err.status = data?.code === "28000" ? 401 : 500;
    throw err;
  }
  return data;
}

export async function select(table, query) {
  const res = await fetch(`${URL_}/rest/v1/${table}?${query}`, { headers: headers() });
  const data = await res.json();
  if (!res.ok) throw new Error(data?.message || `Supabase HTTP ${res.status}`);
  return data;
}
