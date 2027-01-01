// Runs the whole worker against a real SQLite database, signed phone-company requests and a stand-in AI.
import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { execSync } from 'node:child_process';
import { hmac } from '../src/twilio.js';
import { toMs, local, addDays, dow, isHoliday } from '../src/time.js';
execSync('node scripts/build.mjs');
const worker = (await import('../dist/worker.js')).default;

const TOKEN = 'a'.repeat(32), SID = 'AC' + 'b'.repeat(32), LINE = '+12145550100', OWNER = '9725550199', H = 'https://d.test';
function d1() {
  const db = new DatabaseSync(':memory:');
  const prep = (q, a = []) => ({ bind: (...b) => prep(q, b.map((x) => (x === undefined ? null : x))), first: async () => db.prepare(q).get(...a) ?? null, all: async () => ({ results: db.prepare(q).all(...a) }), run: async () => db.prepare(q).run(...a) });
  return { prepare: prep, batch: async (l) => { for (const s of l) await s.run(); }, raw: db };
}
function setup(ai) {
  const env = { DB: d1(), OWNER_KEY: 'owner', AI: { run: ai } }, sent = [];
  globalThis.fetch = async (u, o = {}) => { sent.push({ url: String(u), form: Object.fromEntries(new URLSearchParams(String(o.body || ''))) }); return new Response('{}', { status: 200 }); };
  return { env, sent };
}
const call = (env, path, init) => worker.fetch(new Request(H + path, init), env, {});
const own = (env, path, body) => call(env, '/api/' + path, { method: body ? 'POST' : 'GET', headers: { 'x-key': 'owner' }, body: body && JSON.stringify(body) }).then((r) => r.json());
async function twilio(env, path, form) {
  const sig = await hmac(TOKEN, H + path + Object.keys(form).sort().map((k) => k + form[k]).join(''));
  const r = await call(env, path, { method: 'POST', headers: { 'x-twilio-signature': sig, 'content-type': 'application/x-www-form-urlencoded' }, body: new URLSearchParams(form) });
  return { status: r.status, body: await r.text() };
}
const live = (env) => { const put = env.DB.raw.prepare('INSERT INTO kv(k,v,at) VALUES(?,?,0)'); put.run('twilio', JSON.stringify({ sid: SID, token: TOKEN, numbers: { shain: LINE } })); put.run('settings', JSON.stringify({ alert_shain: OWNER })); };
const say = (t) => ({ choices: [{ message: { content: t } }] });
const note = (o) => ({ choices: [{ message: { tool_calls: [{ id: '1', function: { name: 'note_details', arguments: JSON.stringify({ name: '', address: '', city: '', issue: '', day: '', window: '', need: 'visit', risk: 'none', declined_visit: 'no', ...o }) } }] } }] });
const isNote = (b) => b.tools?.[0]?.function?.name === 'note_details';
const sms = (env, Body, From = '+19725550111') => twilio(env, '/twilio/sms', { From, To: LINE, Body, NumMedia: '0' });
let D = addDays(local(Date.now()).day, 2); while (dow(D) === 0 || dow(D) === 6 || isHoliday(D)) D = addDays(D, 1);

test('nothing opens without the key or a signature', async () => {
  const { env } = setup(async () => say('hi')); await own(env, 'overview'); live(env);
  assert.equal((await call(env, '/api/inbox')).status, 401);
  assert.equal((await call(env, '/twilio/sms', { method: 'POST', body: 'From=1' })).status, 403);
  assert.equal((await call(env, '/twilio/ws?conv=x')).status, 403);
  assert.ok(!JSON.stringify(await own(env, 'overview')).includes(TOKEN));
});
test('a texted booking is saved, and the slot cannot be sold twice', async () => {
  const { env } = setup(async (m, b) => (isNote(b) ? note({ name: 'Dana Cruz', address: '1422 Oak Hollow Dr', city: 'Mesquite', issue: 'furnace not heating', day: D, window: '8-10' }) : say('What time works?'))); await own(env, 'overview'); live(env);
  const a = await sms(env, 'furnace wont heat, Dana Cruz 1422 Oak Hollow Dr Mesquite, that first morning at 8');
  assert.match(a.body, /I have you down for .*8 to 10 AM, at 1422 Oak Hollow Dr, Mesquite/);
  await sms(env, 'furnace wont heat, Dana Cruz 1422 Oak Hollow Dr Mesquite, 8', '+19725550112');
  assert.equal(env.DB.raw.prepare("SELECT COUNT(*) n FROM visit WHERE pool='live'").get().n, 1);
});
test('gas smell: safety words, a text and a ring to the owner, even with the AI down', async () => {
  const { env, sent } = setup(async () => { throw new Error('3040 capacity'); }); await own(env, 'overview'); live(env);
  const r = await sms(env, 'I smell gas in my kitchen'); assert.match(r.body, /get everyone out.*911/i);
  assert.ok(sent.some((x) => /Messages/.test(x.url) && x.form.To === '+1' + OWNER)); assert.ok(sent.some((x) => /Calls/.test(x.url)));
  for (const t of ['my carbon monoxide detector is going off', 'the furnace is on fire', 'I see sparks now', 'gas smell again']) await sms(env, t);
  assert.ok(sent.filter((x) => /Calls/.test(x.url)).length <= 2, 'a prankster cannot ring the owner nonstop');
});
test('AI outage still takes the details and tells the team', async () => {
  const { env, sent } = setup(async () => { throw new Error('daily limit'); }); await own(env, 'overview'); live(env);
  for (const t of ['my ac is making a noise', 'Bo Reed', '12 Elm St Garland', 'the second one']) assert.match((await sms(env, t)).body, /<Message>/);
  assert.match(env.DB.raw.prepare('SELECT body FROM alert').all().map((r) => r.body).join(), /12 Elm St Garland/); assert.equal(sent.filter((x) => x.form.To === '+1' + OWNER).length, 0);
});
test('a bad price, a false booking and a leaked note never reach the customer', async () => {
  for (const bad of ['It will be $333 flat.', "You're all set for Friday!", 'NOTES SO FAR: nothing', 'Our tech is on the way.']) {
    const { env } = setup(async (m, b) => (isNote(b) ? note({}) : say(bad))); await own(env, 'overview'); live(env);
    const r = await sms(env, 'my heater is out how much'); assert.ok(!r.body.includes(bad), bad); assert.match(r.body, /<Message>/);
  }
});
test('STOP stops texts, and a stop is honored even mid-takeover', async () => {
  const { env, sent } = setup(async (m, b) => (isNote(b) ? note({}) : say('ok'))); await own(env, 'overview'); live(env);
  await sms(env, 'hi there'); const id = (await own(env, 'inbox?source=live')).rows[0].id; await own(env, 'takeover', { id, on: true });
  await sms(env, 'STOP'); assert.equal((await sms(env, 'hello?')).body.includes('<Message>'), false);
  const n = sent.length; await own(env, 'reply', { id, text: 'hey' }); assert.equal(sent.length, n);
});
test('calls: greeting markup, loop guard, transfer and repeat-caller limit', async () => {
  const { env } = setup(async () => say('ok')); await own(env, 'overview'); live(env);
  const c = await twilio(env, '/twilio/voice', { From: '+19725550111', To: LINE, CallSid: 'CA1' }); assert.match(c.body, /<Connect action=.*<ConversationRelay url="wss:\/\/d\.test\/twilio\/ws\?conv=\w+" welcomeGreeting="Thanks for calling Shain/);
  assert.match((await twilio(env, '/twilio/voice', { From: LINE, To: LINE, CallSid: 'CA2' })).body, /Reject/);
  const id = env.DB.raw.prepare("SELECT id FROM conv WHERE call_sid='CA1'").get().id; env.DB.raw.prepare("UPDATE conv SET state='{\"handoff\":\"asked\",\"emergency\":\"gas\"}' WHERE id=?").run(id);
  assert.match((await twilio(env, `/twilio/after?conv=${id}`, { CallSid: 'CA1' })).body, /<Dial .*<Number>\+19725550199/);
  assert.match((await twilio(env, `/twilio/after?conv=${id}`, { CallSid: 'CA1', DialCallStatus: 'no-answer' })).body, /No one could pick up/);
  await twilio(env, '/twilio/status', { CallSid: 'CA1' }); assert.equal(env.DB.raw.prepare('SELECT outcome FROM conv WHERE id=?').get(id).outcome, 'missed');
  for (let i = 3; i < 11; i++) await twilio(env, '/twilio/voice', { From: '+19725550111', To: LINE, CallSid: 'CA' + i });
  assert.match((await twilio(env, '/twilio/voice', { From: '+19725550111', To: LINE, CallSid: 'CA99' })).body, /Hangup/);
});
test('review text goes out once after the job', async () => {
  const { env, sent } = setup(async (m, b) => (isNote(b) ? note({ name: 'Dana Cruz', address: '1422 Oak Hollow Dr', city: 'Mesquite', issue: 'furnace', day: D, window: '1-3' }) : say('What time?'))); await own(env, 'overview'); live(env);
  await own(env, 'settings', { review_shain: 'https://g.page/r/abc/review' });
  await sms(env, 'furnace is out, Dana Cruz 1422 Oak Hollow Dr Mesquite, one oclock'); const v = env.DB.raw.prepare('SELECT id FROM visit').get().id;
  assert.equal((await own(env, 'visit', { id: v, do: 'done', revenue: 420 })).review, 'Review text sent.'); await own(env, 'visit', { id: v, do: 'done', revenue: 420 });
  assert.equal(sent.filter((x) => /g\.page/.test(x.form.Body || '')).length, 1); assert.equal((await own(env, 'overview')).live.revenue, 420);
});

test('the owner phone is for Shain emergencies only', async () => {
  const { env, sent } = setup(async (m, b) => (isNote(b) ? note({}) : say('ok'))); await own(env, 'overview'); live(env);
  env.DB.raw.prepare("UPDATE kv SET v=? WHERE k='twilio'").run(JSON.stringify({ sid: SID, token: TOKEN, numbers: { shain: LINE, oc: '+12145550101' } }));
  const mine = () => sent.filter((x) => x.form.To === '+1' + OWNER).length;
  await sms(env, 'let me talk to a real person please'); assert.equal(mine(), 0, 'a request for a person waits in the Inbox');
  await twilio(env, '/twilio/sms', { From: '+19725550113', To: '+12145550101', Body: 'I smell gas in my house', NumMedia: '0' }); assert.equal(mine(), 0, 'OC never uses the Shain number');
  await twilio(env, '/twilio/voice', { From: '+19725550114', To: LINE, CallSid: 'CB1' }); env.DB.raw.prepare("UPDATE conv SET state='{\"handoff\":\"asked\"}' WHERE call_sid='CB1'").run();
  const id = env.DB.raw.prepare("SELECT id FROM conv WHERE call_sid='CB1'").get().id; assert.ok(!/<Dial/.test((await twilio(env, `/twilio/after?conv=${id}`, { CallSid: 'CB1' })).body));
  await sms(env, 'I smell gas', '+19725550115'); assert.equal(mine(), 2, 'one text and one call');
});
test('on a call, the confirmation text waits for the caller to hear it', async () => {
  const { env, sent } = setup(async (m, b) => (isNote(b) ? note({ name: 'Dana Cruz', address: '1422 Oak Hollow Dr', city: 'Mesquite', issue: 'furnace', day: D, window: '8-10' }) : say('You are all set.'))); await own(env, 'overview'); live(env);
  const a = await own(env, 'turn', { brand: 'shain', channel: 'call', phone: '9725550142', text: 'furnace out, Dana Cruz 1422 Oak Hollow Dr Mesquite, eight' });
  assert.ok(a.booked); assert.ok(!a.text); const b = await own(env, 'turn', { conv: a.conv, text: 'yes thanks' }); assert.match(b.text.body, /1422 Oak Hollow Dr/);
  await twilio(env, '/twilio/voice', { From: '+19725550111', To: LINE, CallSid: 'CH1' }); const id = env.DB.raw.prepare("SELECT id FROM conv WHERE call_sid='CH1'").get().id;
  env.DB.raw.prepare("UPDATE visit SET conv=?").run(id); env.DB.raw.prepare("UPDATE conv SET state='{\"textDue\":\"x\"}' WHERE id=?").run(id);
  await twilio(env, '/twilio/status', { CallSid: 'CH1' }); await twilio(env, '/twilio/status', { CallSid: 'CH1' });
  assert.equal(sent.filter((x) => /your visit is/.test(x.form.Body || '')).length, 1);
});
