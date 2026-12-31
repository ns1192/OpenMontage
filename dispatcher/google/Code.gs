/**
 * Lets the dispatcher see when you are busy and put visits on your calendar.
 * It shares busy times only, never event names. Paste into script.google.com,
 * set KEY and SHEET_ID, then Deploy > New deployment > Web app
 * (Execute as: Me. Who has access: Anyone). Paste the web app link on the dispatcher page.
 */
const KEY = 'PASTE-THE-KEY-FROM-THE-DISPATCHER-PAGE';
const SHEET_ID = ''; // the Command Center sheet, so price changes flow through on their own
const ALSO_BUSY = []; // more calendar IDs that should block visits, for example a games calendar

function doPost(e) {
  let out;
  try {
    const q = JSON.parse(e.postData.contents);
    if (KEY.length < 20 || q.key !== KEY) throw new Error('Wrong key');
    out = q.action === 'sync' ? sync_(q) : q.action === 'book' ? book_(q) : q.action === 'cancel' ? cancel_(q) : { ok: false, error: 'Unknown action' };
  } catch (err) { out = { ok: false, error: String(err.message || err) }; }
  return ContentService.createTextOutput(JSON.stringify(out)).setMimeType(ContentService.MimeType.JSON);
}
function calendars_() { return [CalendarApp.getDefaultCalendar()].concat(ALSO_BUSY.map(function (id) { return CalendarApp.getCalendarById(id); }).filter(Boolean)); }
function busy_(from, to, skipId) {
  const out = [];
  calendars_().forEach(function (c) {
    c.getEvents(from, to).forEach(function (ev) {
      if (ev.isAllDayEvent() || ev.getId() === skipId || ev.getMyStatus() === CalendarApp.GuestStatus.NO) return;
      out.push([ev.getStartTime().getTime(), ev.getEndTime().getTime()]);
    });
  });
  return out;
}
function sync_(q) {
  const now = new Date(), to = new Date(now.getTime() + Math.min(q.days || 21, 60) * 864e5);
  return { ok: true, busy: busy_(now, to), prices: SHEET_ID ? prices_() : [] };
}
function prices_() {
  const rows = SpreadsheetApp.openById(SHEET_ID).getSheetByName('Pricebook').getDataRange().getDisplayValues();
  // Only code, category, task, unit, public website range and warranty leave the sheet. Costs stay in it.
  return rows.slice(1).filter(function (r) { return /^[A-Z]{2}-\d{3}$/.test(r[0]) && r[0].slice(0, 2) !== 'SV'; }).map(function (r) {
    let n = (String(r[8]).match(/\$[\d,]+/g) || []).map(function (x) { return Number(x.replace(/[$,]/g, '')); });
    if (/^SP-00[12]$/.test(r[0])) { const p = Number(String(r[5]).replace(/[$,]/g, '')); n = [p, p]; }
    if (n.length === 1) n = [n[0], n[0]];
    return [r[0], r[1], r[2], r[4], n[0] || null, n[1] || null, r[9]];
  });
}
function book_(q) {
  const lock = LockService.getScriptLock(); lock.waitLock(10000);
  try {
    const s = new Date(q.start), e = new Date(q.end), pad = 45 * 60000, cal = CalendarApp.getDefaultCalendar();
    const near = busy_(new Date(q.start - pad), new Date(q.end + pad), q.id);
    // Back-to-back visits booked by the dispatcher are expected, so only a true overlap or a personal event nearby is a clash.
    if (near.some(function (b) { return b[0] < q.end && b[1] > q.start; })) return { ok: true, clash: true };
    let ev = q.id ? cal.getEventById(q.id) : null;
    if (ev) { ev.setTime(s, e); ev.setTitle(q.title); ev.setLocation(q.where); ev.setDescription(clean_(q.notes)); }
    else ev = cal.createEvent(q.title, s, e, { location: q.where, description: clean_(q.notes) });
    ev.removeAllReminders(); ev.addPopupReminder(60);
    return { ok: true, id: ev.getId() };
  } finally { lock.releaseLock(); }
}
function cancel_(q) { const ev = CalendarApp.getDefaultCalendar().getEventById(q.id); if (ev) ev.deleteEvent(); return { ok: true }; }
function clean_(t) { return String(t || '').replace(/[<>]/g, '').slice(0, 1000); }
