// Works out which day the customer chose from their own words. The note-taking model gets dates wrong by a day or a week.
import { addDays, dow, local } from './time.js';
const NAMES = [['sunday', 'domingo'], ['monday', 'mon', 'lunes'], ['tuesday', 'tues', 'tue', 'martes'], ['wednesday', 'weds', 'wed', 'miercoles'], ['thursday', 'thurs', 'thur', 'thu', 'jueves'], ['friday', 'fri', 'viernes'], ['saturday', 'sabado']];
const WORD = new Map(NAMES.flatMap((l, i) => l.map((w) => [w, i])));
const RE = new RegExp(`\\b(${[...WORD.keys(), 'today', 'tonight', 'hoy', 'esta noche', 'day after tomorrow', 'pasado manana', 'tomorrow', 'manana'].sort((a, b) => b.length - a.length).join('|')})(?:'?s)?\\b`, 'g');
// Something that already happened, or a day they are turning down.
const PAST = /\b(since|last|past|previous|pasado|desde|broke|quit|died|stopped|started|came|were here|was here|been|fixed|installed|happened|called)\b[^.?!,]{0,18}$/;
const NOT_BEFORE = /\b(not|no|isn'?t|instead of|rather than|except|anything but|can'?t (do|make)|did you say|you said|said (saturday|sunday)|en vez de|no puedo)\s+(el |on |this |for )?$/;
const NOT_AFTER = /^\s*(,? ?(won'?t|wont|doesn'?t|doesnt|isn'?t|is no|'?s no|no good|not|can'?t|is bad|is out|no puedo|no me|no se puede)|(at )?work(s)? out\b.*not)/;
const norm = (s) => String(s || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[’]/g, "'");

// Every day named in a line of text, as dates, skipping past events. `no` marks a day being turned down.
export function daysIn(text, today) {
  const t = norm(text), out = [];
  for (const m of t.matchAll(RE)) {
    const w = m[1], before = t.slice(0, m.index), after = t.slice(m.index + m[0].length);
    // "en la manana" and "por la manana" mean morning, not tomorrow
    if (w === 'manana' && /\b(la|de la|por la|en la)\s+$/.test(before)) continue;
    if (PAST.test(before)) continue;
    let day;
    if (/^(today|tonight|hoy|esta noche)$/.test(w)) day = today;
    else if (/^(day after tomorrow|pasado manana)$/.test(w)) day = addDays(today, 2);
    else if (/^(tomorrow|manana)$/.test(w)) day = addDays(today, 1);
    else {
      day = addDays(today, (WORD.get(w) - dow(today) + 7) % 7);
      const num = after.match(/^,?\s*(?:the |el |january |february |march |april |may |june |july |august |september |october |november |december )*(\d{1,2})(?:st|nd|rd|th)?\b(?!\s*(?:to|-|am|pm|a\.m|p\.m|:|o'?clock|ish))/);
      if (num && +num[1] !== +day.slice(8)) { const d = [0, 7, 14, 21].map((n) => addDays(day, n)).find((x) => +x.slice(8) === +num[1]); if (d) day = d; }
      else if (/\b(next|a week from|el proximo)\s+$/.test(before) && day.slice(0, 10) <= addDays(today, 6)) { out.push({ day, vague: true }); continue; }
    }
    out.push({ day, no: NOT_BEFORE.test(before) || NOT_AFTER.test(after) });
  }
  return out;
}

// Checks the model's chosen day against the words. Returns the day to use, or '' when nobody said it.
export function settleDay(modelDay, history, now) {
  if (!modelDay) return '';
  const today = local(now).day;
  let us = new Set(), ever = false;
  for (const m of [...history].reverse()) {
    const d = daysIn(m.body, today);
    if (m.role !== 'customer') { for (const x of d) us.add(x.day); continue; }
    if (!d.length) continue;
    ever = true;
    const yes = [...new Set(d.filter((x) => !x.no).map((x) => x.day))], no = d.filter((x) => x.no).map((x) => x.day);
    if (d.some((x) => x.vague)) return modelDay;
    if (!yes.length) { return no.includes(modelDay) ? '' : modelDay; }
    if (yes.includes(modelDay) || us.has(modelDay)) return modelDay; // said it, or took one we offered afterwards
    const offered = [...us].filter((x) => !yes.includes(x));
    return yes.length === 1 && !offered.length ? yes[0] : '';
  }
  return us.has(modelDay) || !ever && !us.size ? modelDay : '';
}
