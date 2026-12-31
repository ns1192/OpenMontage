import { BRANDS } from './brands.js';
import * as S from './store.js';
import { xml, twilio } from './notify.js';
import { digits10 } from './brain.js';

const enc = new TextEncoder();
export async function hmac(key, data, hash = 'SHA-1') {
  const k = await crypto.subtle.importKey('raw', enc.encode(key), { name: 'HMAC', hash }, false, ['sign']);
  return btoa(String.fromCharCode(...new Uint8Array(await crypto.subtle.sign('HMAC', k, enc.encode(data)))));
}
export function same(a, b) {
  a = String(a || ''); b = String(b || ''); let d = a.length ^ b.length;
  for (let i = 0; i < b.length; i++) d |= (a.charCodeAt(i) || 0) ^ b.charCodeAt(i);
  return d === 0 && b.length > 0;
}
export async function signed(req, token, params = {}) {
  const got = req.headers.get('x-twilio-signature'); if (!got || !token) return false;
  const hash = /HMAC_SHA256/.test(req.headers.get('x-twilio-webhooks-signature-settings') || '') ? 'SHA-256' : 'SHA-1';
  const tail = Object.keys(params).sort().map((k) => k + params[k]).join('');
  const u = new URL(req.url), rest = u.host + u.pathname + u.search;
  for (const base of ['https://', 'wss://']) if (same(got, await hmac(token, base + rest + tail, hash))) return true;
  return false;
}
export const twiml = (inner) => new Response(`<?xml version="1.0" encoding="UTF-8"?><Response>${inner}</Response>`, { headers: { 'content-type': 'text/xml' } });
export const brandOfNumber = (cfg, to) => Object.keys(cfg?.numbers || {}).find((b) => digits10(cfg.numbers[b]) === digits10(to));

export async function voiceTwiml(env, req, form, cfg) {
  const brand = brandOfNumber(cfg, form.To), host = new URL(req.url).host;
  if (!brand) return twiml('<Reject/>');
  const B = BRANDS[brand], s = await S.kvGet(env.DB, 'settings', {});
  const from = digits10(form.From), ours = Object.values(cfg.numbers).map(digits10);
  if (from && ours.includes(from)) return twiml('<Reject/>'); // our own number calling in would loop forever
  if (from) { // a robocaller cannot run up the bill
    const n = await env.DB.prepare("SELECT COUNT(*) n FROM conv WHERE phone=? AND channel='call' AND source='live' AND started>?").bind(from, Date.now() - 3600000).first();
    if (n.n >= 8) return twiml('<Say>We have your earlier calls and our team will follow up. If this is an emergency, hang up and dial 911.</Say><Hangup/>');
  }
  const conv = await S.newConv(env.DB, { brand, channel: 'call', source: 'live', phone: from, callSid: form.CallSid });
  const hints = `${B.short}, Allstar Club, tune-up, capacitor, condenser, furnace, thermostat, freon, Mesquite, Rockwall, Forney, Rowlett, Sunnyvale, Garland, Royse City, Heath, Fate, pergola, shingles`;
  const voice = s.voice ? ` voice="${xml(s.voice)}"` : '';
  return twiml(`<Connect action="https://${host}/twilio/after?conv=${conv.id}"><ConversationRelay url="wss://${host}/twilio/ws?conv=${conv.id}" welcomeGreeting="${xml(B.greeting.en)}" welcomeGreetingInterruptible="any" interruptible="any" language="en-US" dtmfDetection="true" hints="${xml(hints)}"${voice}><Language code="en-US"/><Language code="es-US"/></ConversationRelay></Connect>`);
}
// After the AI hands off: ring the owner, for emergencies only. If nobody picks up, the caller is told the message was passed on.
export async function afterTwiml(env, req, form, cfg) {
  const id = new URL(req.url).searchParams.get('conv'), conv = await S.getConv(env.DB, id || '');
  if (!conv) return twiml('<Hangup/>');
  const es = conv.lang === 'es', say = (t) => `<Say language="${es ? 'es-US' : 'en-US'}">${xml(t)}</Say>`;
  if (form.DialCallStatus) return form.DialCallStatus === 'completed' ? twiml('<Hangup/>') : twiml(say(es ? 'Nadie pudo contestar en este momento. Nuestro equipo ya tiene su número y su mensaje. Gracias por llamar.' : 'No one could pick up just now. Our team already has your number and your message. Thanks for calling.') + '<Hangup/>');
  if (!conv.state.handoff) return twiml('<Hangup/>');
  if (!conv.state.emergency && !conv.state.dispatchKey) return twiml('<Hangup/>'); // already told: we will call back
  const s = await S.kvGet(env.DB, 'settings', {}), to = digits10(s[`alert_${conv.brand}`]), ours = Object.values(cfg.numbers || {}).map(digits10);
  if (!to || ours.includes(to)) return twiml(say(es ? 'Nuestro equipo ya tiene su mensaje. Gracias por llamar.' : 'Our team has your message. Thanks for calling.') + '<Hangup/>');
  return twiml(`<Dial timeout="20" answerOnBridge="true" action="${xml(new URL(req.url).href)}"><Number>+1${to}</Number></Dial>`);
}

export function voiceSocket(env, conv, turn) {
  const [client, ws] = Object.values(new WebSocketPair());
  ws.accept();
  const send = (o) => { try { ws.send(JSON.stringify(o)); } catch { /* caller hung up */ } };
  const say = (t) => send({ type: 'text', token: t, last: true, lang: conv.lang === 'es' ? 'es-US' : 'en-US' });
  let queue = Promise.resolve(), buf = '';
  ws.addEventListener('message', (ev) => {
    let m; try { m = JSON.parse(ev.data); } catch { return; }
    queue = queue.then(async () => {
      if (m.type === 'setup') {
        await env.DB.prepare('UPDATE conv SET answer_ms=? WHERE id=? AND answer_ms IS NULL').bind(Date.now() - conv.started, conv.id).run();
        await S.addMsg(env.DB, conv.id, 'agent', BRANDS[conv.brand].greeting.en, Date.now());
      } else if (m.type === 'prompt') {
        buf += (buf ? ' ' : '') + (m.voicePrompt || '');
        if (m.last === false || !buf.trim()) return;
        const text = buf.trim(); buf = '';
        const was = conv.lang, r = await turn(conv, text);
        if (conv.lang !== was && conv.lang) { const c = conv.lang === 'es' ? 'es-US' : 'en-US'; send({ type: 'language', ttsLanguage: c, transcriptionLanguage: c }); }
        if (r.reply) say(r.reply);
        if (r.handoff) setTimeout(() => send({ type: 'end', handoffData: JSON.stringify({ reason: conv.state.handoff }) }), 6000);
      } else if (m.type === 'dtmf' && m.digit === '0') { const r = await turn(conv, 'I want to talk to a person'); say(r.reply); if (r.handoff) setTimeout(() => send({ type: 'end', handoffData: '{}' }), 5000); }
    }).catch(() => say(conv.lang === 'es' ? 'Perdón, tuve un problema. ¿Me lo puede repetir?' : 'Sorry, I hit a snag. Could you say that again?'));
  });
  return new Response(null, { status: 101, webSocket: client });
}
export async function mmsPhoto(cfg, url) {
  const u = new URL(url); if (u.protocol !== 'https:' || !/(^|\.)twilio\.com$/.test(u.hostname)) return null;
  const r = await fetch(u, { headers: { authorization: 'Basic ' + btoa(`${cfg.sid}:${cfg.token}`) } });
  const type = (r.headers.get('content-type') || '').split(';')[0];
  if (!r.ok || !/^image\/(jpeg|png|webp)$/.test(type)) return null;
  const b = new Uint8Array(await r.arrayBuffer()); if (b.length > 650000) return null;
  let s = ''; for (let i = 0; i < b.length; i += 8192) s += String.fromCharCode(...b.subarray(i, i + 8192));
  return `data:${type};base64,${btoa(s)}`;
}
export { twilio };
