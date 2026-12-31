import { WINDOWS } from './brands.js';
const TZ = 'America/Chicago';
const fmt = new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
export function local(ms) {
  const p = Object.fromEntries(fmt.formatToParts(new Date(ms)).map((x) => [x.type, x.value]));
  return { day: `${p.year}-${p.month}-${p.day}`, h: +p.hour, m: +p.minute };
}
// Central wall-clock time to epoch ms.
export function toMs(day, h, m = 0) {
  const want = Date.parse(`${day}T00:00:00Z`) + (h * 60 + m) * 60000;
  let t = want + 6 * 3600000;
  for (let i = 0; i < 3; i++) {
    const l = local(t);
    t += want - (Date.parse(`${l.day}T00:00:00Z`) + (l.h * 60 + l.m) * 60000);
  }
  return t;
}
export const addDays = (day, n) => new Date(Date.parse(`${day}T12:00:00Z`) + n * 86400000).toISOString().slice(0, 10);
export const dow = (day) => new Date(`${day}T12:00:00Z`).getUTCDay();
export function dayLabel(day, lang = 'en') {
  return new Intl.DateTimeFormat(lang === 'es' ? 'es-US' : 'en-US', { timeZone: 'UTC', weekday: 'long', month: 'long', day: 'numeric' }).format(new Date(`${day}T12:00:00Z`));
}
export function isHoliday(day) {
  const [y, mo, d] = day.split('-').map(Number);
  if ((mo === 1 && d === 1) || (mo === 7 && d === 4) || (mo === 12 && d === 25)) return true;
  if (mo === 11 && dow(day) === 4 && d >= 22 && d <= 28) return true; // Thanksgiving
  if (mo === 5 && dow(day) === 1 && d > 24) return true; // Memorial Day
  return mo === 9 && dow(day) === 1 && d < 8; // Labor Day
}
export function isAfterHours(ms) {
  const l = local(ms), w = dow(l.day);
  return w === 0 || w === 6 || isHoliday(l.day) || l.h < 8 || l.h >= 17;
}
const BUFFER = 45 * 60000; // drive time on both sides of anything already on the calendar

// busy: [[startMs,endMs]], taken: Set of "day|window"
export function openWindows({ now, busy = [], taken = new Set(), days = 14 }) {
  const today = local(now).day, out = [];
  for (let i = 0; i < days; i++) {
    const day = addDays(today, i);
    if (dow(day) === 0 || isHoliday(day)) continue;
    for (const w of WINDOWS) {
      const s = toMs(day, w.start), e = toMs(day, w.end);
      if (s < now + 45 * 60000 || taken.has(`${day}|${w.id}`)) continue;
      if (busy.some(([a, b]) => s < b + BUFFER && e + BUFFER > a)) continue;
      out.push({ day, win: w.id, weekend: dow(day) === 6 });
    }
  }
  return out;
}
export function windowsText(open, now, brand, maxDays = 7) {
  const today = local(now).day, by = new Map();
  for (const o of open) (by.get(o.day) || by.set(o.day, []).get(o.day)).push(o.win);
  const lines = [...by].slice(0, maxDays).map(([day, w]) => {
    const rel = day === today ? 'TODAY, ' : day === addDays(today, 1) ? 'TOMORROW, ' : '';
    const fee = brand === 'shain' && dow(day) === 6 ? ' (weekend: $139 after-hours fee, waived for members)' : '';
    return `${day} = ${rel}${dayLabel(day)}: ${w.join(', ')}${fee}`;
  });
  return lines.join('\n') || 'none';
}
