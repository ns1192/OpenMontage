import PAGE from './page.html';
import { BRANDS, WINDOWS } from './brands.js';
import * as S from './store.js';
import { handleTurn, mustAnswer, digits10, showPhone, custKey } from './brain.js';
import { readPhoto, validPhoto } from './photo.js';
import * as T from './twilio.js';
import { sendText, twilio } from './notify.js';
import { syncCalendar, pushVisit, script } from './calendar.js';
import { dayLabel, local, openWindows } from './time.js';

const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { 'content-type': 'application/json', 'cache-control': 'no-store' } });
const bad = (error, status = 400) => json({ error }, status);
const ready = new WeakMap();
const init = (env) => {
  if (!ready.has(env.DB)) ready.set(env.DB, env.DB.batch(S.SCHEMA.map((q) => env.DB.prepare(q))).catch((e) => { ready.delete(env.DB); throw e; }));
  return ready.get(env.DB);
};

// One customer message in, one reply out, everything saved.
async function sendConfirm(env, conv, at) {
  const live = conv.source === 'live';
  if (live && !digits10(conv.phone)) return null; // only ever to the number that called
    const v = await env.DB.prepare("SELECT * FROM visit WHERE conv=? AND status!='canceled' ORDER BY created DESC LIMIT 1").bind(conv.id)
      .first(); if (!v) return null;
    const B = BRANDS[conv.brand], w = WINDOWS.find((x) => x.id === v.win);
    const body = conv.lang === 'es' ? `${B.short}: ${v.name}, su visita es el ${dayLabel(v.day, 'es')}, ${w.es}, en ${v.address}, ${v.city}. Responda aquí para cambiarla. STOP para no recibir mensajes. Pueden aplicar cargos.` : `${B.short}: ${v.name}, your visit is ${dayLabel(v.day)}, ${w.en}, at ${v.address}, ${v.city}. Reply here to change it. STOP to opt out. Msg & data rates may apply.`;
  return { status: await sendText(env, { conv: conv.id, brand: conv.brand, phone: conv.phone, kind: 'confirmation', body, live, now: at }), body };
}
export async function turn(env, conv, text, { photo, now, atNow } = {}) {
  const t0 = Date.now(), at = now || t0, live = conv.source === 'live';
  const prices = await S.kvGet(env.DB, 'prices:shain', []);
  const p = photo ? await readPhoto(env, photo, conv.brand, prices) : null;
  if (conv.takeover && !mustAnswer(conv, text || '')) { // a person is handling this one
    await S.addMsg(env.DB, conv.id, 'customer', text || '(photo)', at, { photo, note: p?.note });
    await S.saveConv(env.DB, conv, at); return { reply: '' };
  }
  await S.addMsg(env.DB, conv.id, 'customer', text || '(photo)', at, { photo, note: p?.note });
  const r = await handleTurn(env, conv, (text || 'I sent a photo.') + (p?.danger ? ' There are sparks or scorching.' : ''), { now: at, photoNote: p?.note, priceCodes: p?.codes, prices });
  await S.addMsg(env.DB, conv.id, 'agent', r.reply, at + 1, { ms: Date.now() - t0, note: r.guarded ? `check: ${r.guarded}` : r.fallback ? `backup: ${r.fallback}` : null });
  // On a call, the confirmation text waits until the caller has heard the details and not corrected them, or hangs up.
  const call = conv.channel === 'call', due = call && conv.state.textDue && !r.changed && !r.canceled && !r.booked;
  if (call && r.booked) conv.state.textDue = r.booked; else if (due || r.canceled) conv.state.textDue = null;
  await S.saveConv(env.DB, conv, at);
  const vid = r.booked || r.canceled;
  if (vid && live) {
    try {
      const state = await pushVisit(env, vid);
      if (state === 'clash') await S.addMsg(env.DB, conv.id, 'system', 'This time now clashes with something on the calendar. Call the customer to move it.', at + 2);
    } catch (e) { await S.addMsg(env.DB, conv.id, 'system', `Calendar not updated: ${e.message}`, at + 2); }
  }
  if (due) r.text = await sendConfirm(env, conv, at);
  return { ...r, ms: Date.now() - t0, note: p?.note };
}

async function stats(db, source, since) {
  const c = (await db.prepare(`SELECT COUNT(*) n, SUM(channel='call') calls, SUM(channel='call' AND answer_ms<=10000) fast, SUM(service_call) service, SUM(service_call AND outcome IN ('booked')) booked, SUM(service_call AND outcome='dispatched') dispatched, SUM(score='right') good, SUM(score IN('wrong','lost')) wrong FROM conv WHERE source=? AND started>=?`).bind(source, since).first());
  const v = await db.prepare("SELECT COUNT(*) n, SUM(status='done') done, COALESCE(SUM(revenue),0) revenue FROM visit WHERE pool LIKE ? AND status!='canceled' AND created>=?").bind(source === 'live' ? 'live' : source + ':%', since).first();
  return { ...c, visits: v.n, done: v.done || 0, revenue: v.revenue };
}

async function api(env, req, path) {
  const db = env.DB, b = req.method === 'POST' ? await req.json().catch(() => ({})) : {}, q = new URL(req.url).searchParams;
  if (path === 'turn') {
    if (!b.text && !b.photo) return bad('Say something first.');
    if (String(b.text || '').length > 2000) return bad('That message is too long.');
    if (b.photo && !validPhoto(b.photo)) return bad('That photo could not be used. Try a smaller JPG or PNG.');
    let conv = b.conv ? await S.getConv(db, b.conv) : null;
    if (b.conv && !conv) return bad('That conversation is gone. Start a new one.', 404);
    if (conv && conv.source === 'live') return bad('Test messages cannot go into a real conversation.');
    const now = b.now ? Date.parse(b.now) : undefined;
    if (!conv) {
      if (!BRANDS[b.brand]) return bad('Pick a brand.');
      conv = await S.newConv(db, { brand: b.brand, channel: b.channel === 'call' ? 'call' : 'text', source: b.source === 'blind' ? 'blind' : 'test', phone: digits10(b.phone) || null, now, answerMs: 0 });
      if (b.channel === 'call') await S.addMsg(db, conv.id, 'agent', BRANDS[b.brand].greeting.en, now || Date.now());
    }
    if (/^@cf\/[\w./-]+$/.test(b.model || '')) conv.model = b.model; // compare models in tests only
    const r = await turn(env, conv, String(b.text || ''), { photo: b.photo, now });
    return json({ conv: conv.id, lang: conv.lang, outcome: conv.outcome, ...r });
  }
  if (path === 'listen') {
    if (!b.audio || b.audio.length > 3000000) return bad('That clip is too long.');
    const r = await env.AI.run('@cf/openai/whisper-large-v3-turbo', { audio: b.audio, vad_filter: true, initial_prompt: 'A customer calls a home service company in Mesquite or Rockwall, Texas, in English or Spanish.' });
    await S.addUsage(db, r.usage?.neurons ?? (r.transcription_info?.duration || 5) * 0.78);
    return json({ text: (r.text || '').trim(), lang: r.transcription_info?.language });
  }
  if (path === 'speak') {
    const text = String(b.text || '').slice(0, 600), es = b.lang === 'es';
    const r = await env.AI.run(es ? '@cf/deepgram/aura-2-es' : '@cf/deepgram/aura-1', { text, speaker: es ? 'celeste' : 'asteria', encoding: 'mp3' }, { returnRawResponse: true });
    await S.addUsage(db, text.length * (es ? 2.73 : 1.364));
    return new Response(r.body || r, { headers: { 'content-type': 'audio/mpeg', 'cache-control': 'no-store' } });
  }
  if (path === 'inbox') {
    const src = ['live', 'test', 'blind'].includes(q.get('source')) ? q.get('source') : 'test';
    const rows = (await db.prepare(`SELECT c.id,c.brand,c.channel,c.phone,c.started,c.updated,c.lang,c.outcome,c.status,c.score,c.takeover,(SELECT body FROM msg m WHERE m.conv=c.id AND m.role!='system' ORDER BY m.id DESC LIMIT 1) last,(SELECT name FROM visit v WHERE v.conv=c.id ORDER BY created DESC LIMIT 1) name,(SELECT COUNT(*) FROM alert a WHERE a.conv=c.id AND a.done=0) alerts FROM conv c WHERE c.source=? ORDER BY c.updated DESC LIMIT 80`).bind(src).all()).results;
    return json({ rows });
  }
  if (path === 'conv') {
    const c = await S.getConv(db, q.get('id') || ''); if (!c) return bad('Not found', 404);
    const [msgs, visit, alerts, texts] = await Promise.all([S.getMsgs(db, c.id), db.prepare('SELECT * FROM visit WHERE conv=? ORDER BY created DESC LIMIT 1').bind(c.id).first(), db.prepare('SELECT * FROM alert WHERE conv=? ORDER BY id').bind(c.id).all(), db.prepare("SELECT * FROM outbox WHERE conv=? AND kind!='alert' ORDER BY id").bind(c.id).all()]);
    if (visit) visit.when = `${dayLabel(visit.day)}, ${WINDOWS.find((w) => w.id === visit.win).en}`;
    return json({ conv: c, msgs, visit, alerts: alerts.results, texts: texts.results });
  }
  if (path === 'score') {
    if (!['right', 'wrong', 'lost', null].includes(b.score)) return bad('Unknown score');
    await db.prepare('UPDATE conv SET score=?,score_note=? WHERE id=?').bind(b.score, String(b.note || '').slice(0, 500) || null, b.id).run(); return json({ ok: true });
  }
  if (path === 'takeover') { await db.prepare('UPDATE conv SET takeover=? WHERE id=?').bind(b.on ? 1 : 0, b.id).run(); return json({ ok: true }); }
  if (path === 'alertdone') { await db.prepare('UPDATE alert SET done=1 WHERE conv=?').bind(b.id).run(); return json({ ok: true }); }
  if (path === 'reply') {
    const c = await S.getConv(db, b.id); if (!c || !b.text) return bad('Nothing to send');
    const status = await sendText(env, { conv: c.id, brand: c.brand, phone: c.phone, kind: 'owner', body: String(b.text).slice(0, 1000), live: c.source === 'live' });
    if (c.source === 'live' && status !== 'sent') return bad(`Text ${status}`);
    await S.addMsg(db, c.id, 'owner', String(b.text).slice(0, 1000), Date.now());
    await db.prepare('UPDATE conv SET takeover=1,updated=? WHERE id=?').bind(Date.now(), c.id).run(); return json({ ok: true });
  }
  if (path === 'visit') {
    const v = await db.prepare('SELECT * FROM visit WHERE id=?').bind(b.id).first(); if (!v) return bad('Not found', 404);
    const c = await S.getConv(db, v.conv), live = v.pool === 'live';
    if (b.do === 'confirm') { await db.prepare("UPDATE visit SET status='confirmed' WHERE id=?").bind(v.id).run(); return json({ ok: true }); }
    if (b.do === 'cancel') { await db.prepare("UPDATE visit SET status='canceled' WHERE id=?").bind(v.id).run(); await db.prepare("UPDATE conv SET outcome='canceled' WHERE id=?").bind(v.conv).run(); if (live) await pushVisit(env, v.id).catch(() => {}); return json({ ok: true }); }
    if (b.do === 'done') {
      const revenue = b.revenue === '' || b.revenue == null ? null : Number(b.revenue);
      if (revenue !== null && !(revenue >= 0 && revenue < 1e6)) return bad('Enter the job total as a number.');
      await db.prepare("UPDATE visit SET status='done',revenue=? WHERE id=?").bind(revenue, v.id).run();
      const s = await S.kvGet(db, 'settings', {}), link = s[`review_${v.brand}`] || BRANDS[v.brand].reviewUrl;
      if (!link) return json({ ok: true, review: 'No review text: save your Google review link first.' });
      const seen = await db.prepare("SELECT 1 FROM outbox WHERE conv=? AND kind='review'").bind(v.conv).first();
      if (seen) return json({ ok: true, review: 'The review text already went out for this job.' });
      const B = BRANDS[v.brand], first = String(v.name || '').split(' ')[0];
      const body = c.lang === 'es' ? `${first}, gracias por elegir a ${B.short}. ¿Nos dejaría una reseña honesta en Google? ${link} STOP para no recibir mensajes.` : `${first}, thanks for choosing ${B.short}. Would you leave us an honest Google review? ${link} STOP to opt out.`;
      const status = await sendText(env, { conv: v.conv, brand: v.brand, phone: v.phone, kind: 'review', body, live });
      await S.addMsg(db, v.conv, 'agent', body, Date.now(), { note: `review text: ${status}` });
      return json({ ok: true, review: status === 'sent' ? 'Review text sent.' : status === 'test' ? 'Test job: the review text shows in the conversation, nothing was sent.' : `Review text ${status}.` });
    }
    return bad('Unknown action');
  }
  if (path === 'overview') {
    const since = Date.now() - 30 * 86400000, [live, test, blind, s, tw, cal, seen, prices, busy, usage] = await Promise.all([stats(db, 'live', since), stats(db, 'test', since), S.kvGet(db, 'blind'), S.kvGet(db, 'settings', {}), S.kvGet(db, 'twilio'), S.kvGet(db, 'calendar'), S.kvGet(db, 'calendar_seen'), S.kvGet(db, 'prices:shain', []), S.kvGet(db, 'busy:shain', []), S.kvGet(db, 'neurons:' + new Date().toISOString().slice(0, 10), 0)]);
    const calKey = await S.kvGet(db, 'calendar_key') || await (async () => { const k = S.uid() + S.uid(); await S.kvSet(db, 'calendar_key', k); return k; })();
    const first = await db.prepare("SELECT MIN(started) t FROM conv WHERE source='live'").first();
    const next = openWindows({ now: Date.now(), busy, taken: await S.takenSlots(db, { brand: 'shain', source: 'live' }) }).slice(0, 4).map((o) => `${dayLabel(o.day)}, ${WINDOWS.find((w) => w.id === o.win).en}`);
    return json({ live: { ...live, since: first.t }, test, blind, settings: s, numbers: tw?.numbers || {}, twilio: !!tw, calendar: !!cal, calendarSeen: seen, calKey, prices: prices.length, next, usage: Math.round(usage), brands: Object.fromEntries(Object.values(BRANDS).map((B) => [B.id, { short: B.short, color: B.color, phone: B.phone, greeting: B.greeting.en, review: B.reviewUrl }])) });
  }
  if (path === 'settings') {
    const s = await S.kvGet(db, 'settings', {});
    for (const k of ['alert_shain', 'alert_oc']) if (k in b) { if (b[k] && !digits10(b[k])) return bad('Enter a 10-digit phone number.'); s[k] = digits10(b[k]); }
    for (const k of ['review_shain', 'review_oc']) if (k in b) { if (b[k] && !/^https:\/\/(g\.page|search\.google\.com|maps\.app\.goo\.gl|www\.google\.com|g\.co)\//.test(b[k])) return bad('That does not look like a Google review link.'); s[k] = b[k]; }
    if ('consent' in b) s.consent = b.consent ? new Date().toISOString().slice(0, 10) : null;
    await S.kvSet(db, 'settings', s); return json({ ok: true });
  }
  if (path === 'calendar') {
    if (!/^https:\/\/script\.google\.com\/macros\/s\/[\w-]+\/exec$/.test(b.url || '')) return bad('Paste the web app link. It starts with https://script.google.com/macros/s/ and ends with /exec.');
    const cfg = { url: b.url, key: await S.kvGet(db, 'calendar_key') };
    try { await script(cfg, { action: 'sync', days: 7 }); } catch (e) { return bad(e.message); }
    await S.kvSet(db, 'calendar', cfg); return json(await syncCalendar(env));
  }
  if (path === 'line') { // connect a Twilio number and point it here
    const old = await S.kvGet(db, 'twilio', { numbers: {} }), sid = (b.sid || old.sid || '').trim(), token = (b.token || old.token || '').trim();
    if (!/^AC[0-9a-f]{32}$/i.test(sid) || !/^[0-9a-f]{32}$/i.test(token)) return bad('Check the Account SID (starts with AC) and the Auth Token.');
    const cfg = { ...old, sid, token };
    let list; try { list = (await twilio(cfg, '/IncomingPhoneNumbers.json?PageSize=50', null, 'GET')).incoming_phone_numbers || []; } catch (e) { return bad(e.message); }
    if (!b.number) return json({ numbers: list.map((n) => ({ number: n.phone_number, voice: n.capabilities?.voice, sms: n.capabilities?.sms })) });
    if (!BRANDS[b.brand]) return bad('Pick a brand.');
    const s = await S.kvGet(db, 'settings', {}); if (!digits10(s[`alert_${b.brand}`])) return bad('Save the emergency number for this brand first.');
    const n = list.find((x) => x.phone_number === b.number); if (!n) return bad('That number is not on this Twilio account.');
    if (digits10(s[`alert_${b.brand}`]) === digits10(n.phone_number)) return bad('The emergency number cannot be the same as the AI line.');
    const base = new URL(req.url).origin;
    await twilio(cfg, `/IncomingPhoneNumbers/${n.sid}.json`, { VoiceUrl: `${base}/twilio/voice`, VoiceMethod: 'POST', SmsUrl: `${base}/twilio/sms`, SmsMethod: 'POST', StatusCallback: `${base}/twilio/status`, StatusCallbackMethod: 'POST' });
    cfg.numbers = { ...old.numbers, [b.brand]: n.phone_number };
    await S.kvSet(db, 'twilio', cfg); return json({ ok: true, connected: n.phone_number });
  }
  return bad('Not found', 404);
}

async function twilioRoute(env, req, path) {
  const cfg = await S.kvGet(env.DB, 'twilio'); if (!cfg) return new Response('Phone line not connected', { status: 503 });
  if (path === 'ws') {
    if (req.headers.get('upgrade') !== 'websocket' || !(await T.signed(req, cfg.token))) return new Response('No', { status: 403 });
    const conv = await S.getConv(env.DB, new URL(req.url).searchParams.get('conv') || '');
    if (!conv || conv.source !== 'live' || conv.channel !== 'call' || conv.status === 'closed' || conv.answer_ms !== null || Date.now() - conv.started > 300000) return new Response('No', { status: 404 });
    return T.voiceSocket(env, conv, (c, text) => turn(env, c, text));
  }
  const form = Object.fromEntries(new URLSearchParams(await req.text()));
  if (!(await T.signed(req, cfg.token, form))) return new Response('No', { status: 403 });
  if (path === 'voice') return T.voiceTwiml(env, req, form, cfg);
  if (path === 'after') return T.afterTwiml(env, req, form, cfg);
  if (path === 'status') {
    // A finished call that never reached the greeting counts as missed.
    await env.DB.prepare("UPDATE conv SET status='closed', outcome=COALESCE(outcome, CASE WHEN answer_ms IS NULL THEN 'missed' ELSE 'answered' END) WHERE call_sid=?").bind(form.CallSid || '').run();
    const c = await env.DB.prepare('SELECT id FROM conv WHERE call_sid=?').bind(form.CallSid || '').first(), conv = c && await S.getConv(env.DB, c.id);
    if (conv?.state?.textDue) { conv.state.textDue = null; await S.saveConv(env.DB, conv, Date.now()); await sendConfirm(env, conv, Date.now()); } // they hung up right after booking
    return new Response('');
  }
  if (path === 'sms') {
    const brand = T.brandOfNumber(cfg, form.To), from = digits10(form.From); if (!brand || !from) return T.twiml('');
    if (Object.values(cfg.numbers).map(digits10).includes(from)) return T.twiml('');
    const day = Date.now() - 86400000;
    const old = await env.DB.prepare("SELECT id,updated FROM conv WHERE phone=? AND brand=? AND source='live' AND updated>? ORDER BY updated DESC LIMIT 1").bind(from, brand, day * 1 - 6 * 86400000).first();
    let conv = old && await S.getConv(env.DB, old.id);
    if (!conv || conv.channel === 'call') { // a text after a call keeps the visit on file
      const v = conv && await S.getVisit(env.DB, conv.id), prev = conv;
      conv = await S.newConv(env.DB, { brand, channel: 'text', source: 'live', phone: from, answerMs: 0 });
      if (v) { await env.DB.prepare('UPDATE visit SET conv=? WHERE id=?').bind(conv.id, v.id).run(); conv.lang = prev.lang; }
    }
    const n = await env.DB.prepare("SELECT COUNT(*) n FROM msg WHERE conv=? AND role='customer' AND at>?").bind(conv.id, day).first();
    if (n.n > 60 && !mustAnswer(conv, String(form.Body || ''))) return T.twiml('');
    const photo = +form.NumMedia ? await T.mmsPhoto(cfg, form.MediaUrl0).catch(() => null) : null;
    const opted = await env.DB.prepare('SELECT opted_out FROM customer WHERE phone=?').bind(from).first();
    const r = await turn(env, conv, String(form.Body || '').slice(0, 1600), { photo });
    if (r.keyword === 'stop') return T.twiml(''); // the carrier sends its own opt-out reply
    if (opted?.opted_out && r.keyword !== 'start') return T.twiml('');
    return T.twiml(r.reply ? `<Message>${r.reply.replace(/[<>&]/g, (c) => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;' })[c])}</Message>` : '');
  }
  return new Response('Not found', { status: 404 });
}

export default {
  async fetch(req, env, ctx) {
    const u = new URL(req.url), seg = u.pathname.split('/').filter(Boolean);
    try {
      if (!seg.length) return new Response(PAGE, { headers: { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-cache', 'x-robots-tag': 'noindex', 'referrer-policy': 'no-referrer', 'x-frame-options': 'DENY', 'x-content-type-options': 'nosniff', 'content-security-policy': "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; media-src blob:; connect-src 'self'; base-uri 'none'; form-action 'none'" } });
      if (seg[0] === '_push' && env.DEPLOY_KEY && req.method === 'POST') {
        if (!T.same(req.headers.get('x-deploy-key'), env.DEPLOY_KEY)) return new Response('No', { status: 403 });
        const t = await req.text(), parts = [], k = u.searchParams.get('k');
        if (k) { await S.kvSet(env.DB, k, JSON.parse(t)); return json({ saved: k }); }
         for (let i = 0; i < t.length; i += 400000) parts.push(t.slice(i, i + 400000));
        await env.DB.prepare("DELETE FROM kv WHERE k LIKE 'bundle:%'").run();
        for (const [i, p] of parts.entries()) await env.DB.prepare('INSERT INTO kv(k,v,at) VALUES(?,?,?)').bind('bundle:' + i, p, Date.now()).run();
        return json({ parts: parts.length, size: t.length });
      }
      await init(env);
      if (seg[0] === 'api') {
        if (!T.same(req.headers.get('x-key'), env.OWNER_KEY)) return bad('This page needs your private link.', 401);
        return await api(env, req, seg[1]);
      }
      if (seg[0] === 'twilio') return await twilioRoute(env, req, seg[1]);
      return new Response('Not found', { status: 404 });
    } catch (e) {
      console.error(u.pathname, e.stack || e);
      return bad('Something went wrong on our side. Try again.', 500);
    }
  },
  async scheduled(_, env) { await init(env); await syncCalendar(env).catch((e) => console.error('calendar', e.message)); },
};
export { local, showPhone, custKey };
