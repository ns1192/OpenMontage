// rows: [code, category, task, unit, lo, hi, warranty]
const HINTS = [
  [/no heat|not heating|won'?t heat|heat(er|ing)?\b.*(not|out|isn'?t|quit|stopped)|furnace|cold air|igniter|no calienta|calefacci|calent/i, ['FU-401', 'FU-402', 'FU-404', 'FU-405', 'FU-409']],
  [/heat pump|heat strip|electric heat|bomba de calor/i, ['AC-108', 'AC-109', 'AC-115', 'IN-208', 'IN-209']],
  [/no(t)? (cool|cold|ac\b)|warm air|hot air|won'?t cool|no enfr[ií]a|aire caliente|\bac\b.*(out|broke|not|quit)/i, ['AC-102', 'AC-104', 'AC-105', 'RF-601', 'RF-605']],
  [/capacitor|condensador|humming|won'?t start/i, ['AC-101', 'AC-102', 'AC-103']],
  [/leak|water|drip|drain|agua|gotea|drenaje/i, ['DR-301', 'DR-302', 'DR-303', 'IN-218']],
  [/refrigerant|freon|recharge|410|r-?22|refrigerante|gas para el aire/i, ['RF-601', 'RF-602', 'RF-605', 'RF-608']],
  [/thermostat|nest|ecobee|termostato/i, ['TS-501', 'TS-502', 'TS-503', 'TS-504', 'TS-505']],
  [/blower|fan|ventilador|not blowing|weak air/i, ['IN-201', 'IN-202', 'IN-204', 'AC-105']],
  [/ice|frozen|freez|hielo|congelad/i, ['AC-127', 'RF-601', 'RF-605', 'IN-217']],
  [/duct|vent|ductos/i, ['DU-701', 'DU-702', 'DU-706', 'DU-707']],
  [/tune|maintenance|check ?up|mantenimiento/i, ['SP-001', 'CL-801', 'CL-802']],
  [/carbon|monoxide|\bco\b|mon[oó]xido/i, ['FU-410', 'UP-908', 'SP-001']],
  [/filter|filtro/i, ['DU-704', 'UP-904', 'UP-905']],
  [/compressor|compresor/i, ['AC-116', 'AC-117', 'UP-902']],
  [/coil|serpent/i, ['IN-212', 'IN-216', 'IN-217', 'AC-114']],
  [/uv|air (scrubber|cleaner|quality)|humidif/i, ['CL-803', 'CL-808', 'CL-805', 'CL-807']],
  [/short cycl|turns? (on and )?off|keeps? (shutting|turning)/i, ['FU-402', 'FU-406', 'FU-405', 'AC-102']],
];
const STOP = new Set('the and for with from replace replacement install installed repair each new unit system clean basic single'.split(' '));
export function findPrices(rows, text, extra = [], max = 7) {
  const t = text.toLowerCase(), score = new Map();
  const add = (c, n) => score.set(c, (score.get(c) || 0) + n);
  HINTS.forEach(([re, codes]) => { if (re.test(t)) codes.forEach((c, i) => add(c, 2 - i * 0.1)); });
  extra.forEach((c) => add(c, 6));
  const words = new Set(t.match(/[a-z]{4,}/g) || []);
  for (const r of rows) {
    const hits = (r[2].toLowerCase().match(/[a-z]{4,}/g) || []).filter((w) => !STOP.has(w) && words.has(w));
    if (hits.length) add(r[0], hits.length * 1.5);
  }
  const byCode = new Map(rows.map((r) => [r[0], r]));
  return [...score].sort((a, b) => b[1] - a[1]).map(([c]) => byCode.get(c)).filter((r) => r && r[4] && r[0] !== 'SP-002').slice(0, max);
}
export const priceLine = (r) => `${r[2]}: ${r[4] === r[5] ? '$' + r[4] : `$${r[4].toLocaleString('en-US')} to $${r[5].toLocaleString('en-US')}`}${r[3] && r[3] !== 'each' ? ' ' + r[3] : ''}`;
