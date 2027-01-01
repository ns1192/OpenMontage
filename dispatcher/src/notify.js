import { BRANDS } from './brands.js';
import { kvGet, addMsg } from './store.js';

export async function twilio(cfg, path, form, method = 'POST') {
  const r = await fetch(`https://api.twilio.com/2010-04-01/Accounts/${cfg.sid}${path}`, {
    method, headers: { authorization: 'Basic ' + btoa(`${cfg.sid}:${cfg.token}`), ...(form ? { 'content-type': 'application/x-www-form-urlencoded' } : {}) },
    body: form ? new URLSearchParams(form) : undefined,
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(`Twilio ${r.status}: ${j.message || 'request refused'}`);
  return j;
}
export const e164 = (p) => { const d = String(p || '').replace(/\D/g, ''); return d.length === 10 ? '+1' + d : d.length === 11 ? '+' + d : ''; };

// Tests never send a real text. They are recorded as "test" so the page can show what would go out.
export async function sendText(env, { conv, brand, phone, kind, body, live, now = Date.now() }) {
  let status = 'test';
  if (live) {
    const cfg = await kvGet(env.DB, 'twilio');
    const out = await env.DB.prepare('SELECT opted_out FROM customer WHERE phone=?').bind(String(phone).replace(/\D/g, '').slice(-10)).first();
    if (out?.opted_out && kind !== 'alert') status = 'blocked: opted out';
    else if (!cfg || !cfg.numbers?.[brand] || !e164(phone)) status = 'not sent: phone line not connected';
    else try { await twilio(cfg, '/Messages.json', { From: cfg.numbers[brand], To: e164(phone), Body: body }); status = 'sent'; } catch (e) { status = 'failed: ' + e.message.slice(0, 140); }
  }
  await env.DB.prepare('INSERT INTO outbox(conv,brand,phone,kind,body,status,at) VALUES(?,?,?,?,?,?,?)').bind(conv || null, brand, phone || null, kind, body, status, now).run();
  return status;
}
// Emergencies ring the phone as well as texting it, so a missed text is not a missed emergency.
async function ringTeam(env, conv, body) {
  const cfg = await kvGet(env.DB, 'twilio'), s = await kvGet(env.DB, 'settings', {});
  const to = e164(s[`alert_${conv.brand}`]), from = cfg?.numbers?.[conv.brand];
  if (!to || !from || to === from) return 'not placed';
  const say = xml(`${body} . Repeating. ${body}`);
  try { await twilio(cfg, '/Calls.json', { From: from, To: to, Twiml: `<Response><Say>${say}</Say></Response>` }); return 'placed'; } catch (e) { return 'failed: ' + e.message.slice(0, 100); }
}
export const xml = (t) => String(t).replace(/[<>&'"]/g, (c) => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', "'": '&apos;', '"': '&quot;' })[c]);
export async function alertTeam(env, conv, kind, body, now) {
  const live = conv.source === 'live';
  let delivery = 'test', ring = live;
  if (live) {
    const s = await kvGet(env.DB, 'settings', {}), to = s[`alert_${conv.brand}`];
    // Limits: a caller can ring the team once per 15 minutes, and 12 alerts an hour go out in total. Every alert is still saved.
    const q = (sql, ...b) => env.DB.prepare(sql).bind(...b).first();
    const all = await q("SELECT COUNT(*) n FROM alert WHERE at>? AND delivery LIKE '%sent%' AND delivery NOT LIKE 'not sent%'", now - 3600000);
    const same = await q("SELECT COUNT(*) n FROM alert a JOIN conv c ON c.id=a.conv WHERE c.phone=? AND a.kind=? AND a.at>? AND a.delivery!='test'", conv.phone || '', kind, now - 900000);
    const capped = all.n >= 12 || same.n >= 2;
    if (capped) ring = false;
    // The owner's phone is for emergencies only. Everything else waits in the Inbox.
    const page = ['emergency', 'urgent', 'cleared', 'update'].includes(kind);
    delivery = !page ? 'saved in the Inbox' : capped ? 'saved here only: too many alerts in a short time' : to ? await sendText(env, { conv: conv.id, brand: conv.brand, phone: to, kind: 'alert', body: `[${BRANDS[conv.brand].short}] ${body}`, live, now }) : 'not sent: no alert number saved';
  }
  if (ring && (kind === 'emergency' || kind === 'urgent')) delivery = `text ${delivery}; call ${await ringTeam(env, conv, body)}`;
  await env.DB.prepare('INSERT INTO alert(conv,brand,kind,body,at,delivery) VALUES(?,?,?,?,?,?)').bind(conv.id, conv.brand, kind, body, now, delivery).run();
  await addMsg(env.DB, conv.id, 'system', `${kind === 'emergency' ? 'Emergency alert' : kind === 'urgent' ? 'Urgent alert' : kind === 'handoff' ? 'Handoff' : 'Message'} to the team: ${body}`, now);
}
