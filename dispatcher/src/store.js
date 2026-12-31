export const SCHEMA = [
  `CREATE TABLE IF NOT EXISTS conv(id TEXT PRIMARY KEY, brand TEXT NOT NULL, channel TEXT NOT NULL, source TEXT NOT NULL, phone TEXT, started INTEGER NOT NULL, updated INTEGER NOT NULL, answer_ms INTEGER, lang TEXT, status TEXT NOT NULL DEFAULT 'open', outcome TEXT, service_call INTEGER NOT NULL DEFAULT 0, takeover INTEGER NOT NULL DEFAULT 0, score TEXT, score_note TEXT, state TEXT NOT NULL DEFAULT '{}', call_sid TEXT)`,
  `CREATE INDEX IF NOT EXISTS conv_recent ON conv(source, updated)`,
  `CREATE INDEX IF NOT EXISTS conv_phone ON conv(phone, brand, channel, updated)`,
  `CREATE UNIQUE INDEX IF NOT EXISTS conv_sid ON conv(call_sid) WHERE call_sid IS NOT NULL`,
  `CREATE TABLE IF NOT EXISTS msg(id INTEGER PRIMARY KEY AUTOINCREMENT, conv TEXT NOT NULL, role TEXT NOT NULL, body TEXT NOT NULL, at INTEGER NOT NULL, ms INTEGER, photo TEXT, note TEXT)`,
  `CREATE INDEX IF NOT EXISTS msg_conv ON msg(conv, id)`,
  `CREATE TABLE IF NOT EXISTS visit(id TEXT PRIMARY KEY, conv TEXT NOT NULL, pool TEXT NOT NULL, brand TEXT NOT NULL, name TEXT, phone TEXT, address TEXT, city TEXT, issue TEXT, day TEXT NOT NULL, win TEXT NOT NULL, status TEXT NOT NULL, revenue REAL, created INTEGER NOT NULL, calendar_id TEXT)`,
  `CREATE UNIQUE INDEX IF NOT EXISTS visit_slot ON visit(pool, brand, day, win) WHERE status != 'canceled'`,
  `CREATE TABLE IF NOT EXISTS alert(id INTEGER PRIMARY KEY AUTOINCREMENT, conv TEXT NOT NULL, brand TEXT NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL, at INTEGER NOT NULL, delivery TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0)`,
  `CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY AUTOINCREMENT, conv TEXT, brand TEXT NOT NULL, phone TEXT, kind TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL, at INTEGER NOT NULL)`,
  `CREATE TABLE IF NOT EXISTS customer(phone TEXT PRIMARY KEY, name TEXT, address TEXT, city TEXT, opted_out INTEGER NOT NULL DEFAULT 0, updated INTEGER NOT NULL)`,
  `CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT NOT NULL, at INTEGER)`,
];
export const uid = () => crypto.randomUUID().replace(/-/g, '').slice(0, 16);
export const kvGet = async (db, k, d = null) => { const r = await db.prepare('SELECT v FROM kv WHERE k=?').bind(k).first(); return r ? JSON.parse(r.v) : d; };
export const kvSet = (db, k, v) => db.prepare('INSERT INTO kv(k,v,at) VALUES(?,?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v, at=excluded.at').bind(k, JSON.stringify(v), Date.now()).run();
export async function newConv(db, c) {
  const id = c.id || uid(), at = c.now || Date.now();
  await db.prepare('INSERT INTO conv(id,brand,channel,source,phone,started,updated,answer_ms,call_sid) VALUES(?,?,?,?,?,?,?,?,?)')
    .bind(id, c.brand, c.channel, c.source, c.phone || null, at, at, c.answerMs ?? null, c.callSid || null).run();
  return getConv(db, id);
}
export async function getConv(db, id) {
  const r = await db.prepare('SELECT * FROM conv WHERE id=?').bind(id).first();
  return r && { ...r, state: JSON.parse(r.state) };
}
export const saveConv = (db, c, at) => db.prepare('UPDATE conv SET updated=?,lang=?,status=?,outcome=?,service_call=?,takeover=?,state=? WHERE id=?')
  .bind(at, c.lang || null, c.status, c.outcome || null, c.service_call ? 1 : 0, c.takeover ? 1 : 0, JSON.stringify(c.state), c.id).run();
export const addMsg = (db, conv, role, body, at, extra = {}) => db.prepare('INSERT INTO msg(conv,role,body,at,ms,photo,note) VALUES(?,?,?,?,?,?,?)')
  .bind(conv, role, body, at, extra.ms ?? null, extra.photo || null, extra.note || null).run();
export const getMsgs = async (db, conv, after = 0) => (await db.prepare('SELECT id,role,body,at,ms,photo,note FROM msg WHERE conv=? AND id>? ORDER BY id').bind(conv, after).all()).results;
// Tests never take a real opening, and each blind call starts from the same clean calendar.
export const poolOf = (c) => (c.source === 'live' ? 'live' : c.source === 'test' ? 'test' : `blind:${c.id}`);
export const getVisit = (db, conv) => db.prepare("SELECT * FROM visit WHERE conv=? AND status!='canceled' ORDER BY created DESC").bind(conv).first();
export async function takenSlots(db, conv) {
  const pools = conv.source === 'live' ? ['live'] : ['live', poolOf(conv)];
  const r = await db.prepare(`SELECT day,win FROM visit WHERE brand=? AND status!='canceled' AND pool IN (${pools.map(() => '?').join(',')})`).bind(conv.brand, ...pools).all();
  return new Set(r.results.map((x) => `${x.day}|${x.win}`));
}
export async function addUsage(db, neurons) {
  if (!neurons) return;
  const k = 'neurons:' + new Date().toISOString().slice(0, 10);
  await db.prepare('INSERT INTO kv(k,v,at) VALUES(?,?,?) ON CONFLICT(k) DO UPDATE SET v=CAST(v AS REAL)+?, at=excluded.at').bind(k, String(neurons), Date.now(), neurons).run();
}
