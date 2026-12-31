import * as S from './store.js';
import { WINDOWS, BRANDS } from './brands.js';
import { toMs } from './time.js';
import { showPhone } from './brain.js';

export async function script(cfg, body) {
  const r = await fetch(cfg.url, { method: 'POST', body: JSON.stringify({ key: cfg.key, ...body }), redirect: 'follow' });
  const t = await r.text(); let j; try { j = JSON.parse(t); } catch { throw new Error('The Google script did not answer. Check that it is deployed with access set to "Anyone".'); }
  if (!j.ok) throw new Error(j.error || 'The Google script refused the request.');
  return j;
}
export async function syncCalendar(env) {
  const cfg = await S.kvGet(env.DB, 'calendar'); if (!cfg) return { ok: false, error: 'not connected' };
  const j = await script(cfg, { action: 'sync', days: 21 });
  await S.kvSet(env.DB, 'busy:shain', j.busy);
  if (j.prices?.length > 50) await S.kvSet(env.DB, 'prices:shain', j.prices);
  await S.kvSet(env.DB, 'calendar_seen', { at: Date.now(), busy: j.busy.length, prices: j.prices?.length || 0 });
  return { ok: true, busy: j.busy.length, prices: j.prices?.length || 0 };
}
export async function pushVisit(env, id) {
  const cfg = await S.kvGet(env.DB, 'calendar'), v = await env.DB.prepare('SELECT * FROM visit WHERE id=?').bind(id).first();
  if (!cfg || !v || v.pool !== 'live') return null;
  if (v.status === 'canceled') { if (v.calendar_id) await script(cfg, { action: 'cancel', id: v.calendar_id }); return 'canceled'; }
  const w = WINDOWS.find((x) => x.id === v.win);
  const j = await script(cfg, { action: 'book', id: v.calendar_id || '', start: toMs(v.day, w.start), end: toMs(v.day, w.end), title: `${BRANDS[v.brand].short}: ${v.name} (${v.issue})`, where: `${v.address}, ${v.city}, TX`, notes: `Phone: ${showPhone(v.phone)}\nJob: ${v.issue}\nBooked by the AI dispatcher.` });
  if (j.clash) return 'clash';
  await env.DB.prepare("UPDATE visit SET status='confirmed', calendar_id=? WHERE id=?").bind(j.id, id).run();
  return 'confirmed';
}
