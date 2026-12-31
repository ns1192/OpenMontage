// Deterministic checks that run around the language model.
export const isSpanish = (t) => {
  const s = ` ${t.toLowerCase()} `;
  if (/[¿¡ñ]/.test(s)) return true;
  const es = s.match(/[^a-záéíóú](hola|gracias|necesito|quiero|tengo|calefacci[oó]n|calentador|aire|casa|por favor|buenos|buenas|d[ií]as|tardes|noches|cu[aá]nto|cuesta|est[aá]|no funciona|puede|pueden|ma[nñ]ana|se[nñ]or|se[nñ]ora|techo|gotera|mi|para|una|los|las|del|que|es|en|calle|s[ií]|bueno|hoy|vivo|niño|bebé|bebe|huele)(?=[^a-záéíóú])/g);
  return (es || []).length >= 2 || /^\s*(hola|gracias|s[ií] por favor|buenas|buenos d[ií]as)\b/.test(s);
};

const RULES = [
  ['gas', /(smell|smells|smelled|smelling|odor|scent|stink|stinks|whiff)[^.?!]{0,40}\b(gas|rotten eggs?|sulfur)\b/i],
  ['gas', /\b(gas|rotten egg|sulfur)\b[^.?!]{0,16}\b(smell|odor|leak|leaking|hissing)\b/i],
  ['gas', /(huele|olor|oler|oliendo)[^.?!]{0,30}\b(gas|huevos? podridos?)\b|(fuga|escape) de gas/i],
  ['co', /\b(carbon monoxide|monoxide|co2?|c\.o\.|see oh)\b[^.?!]{0,30}\b(alarm|detector|monitor|sensor|thing)?[^.?!]{0,30}\b(going off|goes off|went off|beeping|sounding|ringing|chirping|alarming|screaming|blaring|triggered)/i],
  ['co', /\b(alarm|detector)\b[^.?!]{0,30}\b(going off|went off|beeping|screaming|blaring)[^.?!]{0,40}\b(carbon monoxide|monoxide)\b/i],
  ['co', /mon[oó]xido[^.?!]{0,50}(son[oó]|sonando|suena|pit|activ)|(alarma|detector)[^.?!]{0,40}(son[oó]|sonando|suena|pitando)[^.?!]{0,30}mon[oó]xido/i],
  ['fire', /\b(on fire|flames?|caught fire|smoke (is )?(coming|pouring|billowing)|smoking right now)\b|\b(en llamas|incendio|sale humo|saliendo humo)\b/i],
  ['burning', /\b(burning (smell|plastic|electrical)|smells? like (it'?s |something('?s)? )?burning|smell(s|ing)? burn(t|ing)|sparks?\b|sparking|electrical smell)|huele a (quemado|cable)|olor a quemado|chispas?/i],
];
const QUESTION_ONLY = /\b(do(es)? (you|the|your|a)|can you|do i need|should i|is it included|include|how much|what('s| is) the (price|cost))\b/i;
const NEGATED = /\b(no|not|don'?t|doesn'?t|isn'?t|never|without|any)\b[^.?!,]{0,20}\b(smell|gas|odor|sparks?|flames?|fire|smoke|beep|alarm)/i;
const NORMAL_DUST = /first time (this|we|i)[^.?!]{0,40}(year|season|winter)|dust/i;
// Returns 'gas' | 'co' | 'fire' | 'burning' | null
export function emergency(text) {
  for (const s of text.split(/(?<=[.?!])\s+/)) {
    for (const [kind, re] of RULES) {
      if (!re.test(s)) continue;
      if (NEGATED.test(s) && !/(can'?t|cannot|won'?t|not sure)/i.test(s)) continue;
      if (QUESTION_ONLY.test(s) && !/\b(i|we|my|our|right now|going off|smell(s|ing)?)\b/i.test(s)) continue;
      if (kind === 'fire' && /\b(fire ?place|fire ?pit|pilot|burner|flame sensor|fired|blue flame)\b/i.test(s) && !/(on fire|smoke)/i.test(s)) continue;
      if (kind === 'burning' && /spark(plug| plug)/i.test(s)) continue;
      return kind;
    }
  }
  return null;
}
export const SAFETY = {
  gas: {
    en: 'This is a safety emergency. Please get everyone out of the house right now. Don\'t flip any switches or touch the thermostat. From outside, call 911 or your gas company. I\'m alerting our team right now too. Once you\'re outside, what\'s the address?',
    es: 'Esto es una emergencia. Por favor saque a todos de la casa ahora mismo. No toque interruptores ni el termostato. Desde afuera, llame al 911 o a su compañía de gas. Ya estoy avisando a nuestro equipo. Cuando esté afuera, ¿cuál es la dirección?',
  },
  co: {
    en: 'This is a safety emergency. Please get everyone out into fresh air right now and call 911 from outside, especially if anyone has a headache or feels dizzy or sick. Don\'t go back in until they say it\'s safe. I\'m alerting our team right now too. Once you\'re outside, what\'s the address?',
    es: 'Esto es una emergencia. Por favor saque a todos al aire libre ahora mismo y llame al 911 desde afuera, sobre todo si alguien tiene dolor de cabeza o mareo. No vuelva a entrar hasta que le digan que es seguro. Ya estoy avisando a nuestro equipo. Cuando esté afuera, ¿cuál es la dirección?',
  },
  fire: {
    en: 'If you see smoke or flames, get everyone out right now and call 911 from outside. I\'m alerting our team right now too. Is everyone out and safe, and what\'s the address?',
    es: 'Si ve humo o llamas, saque a todos ahora mismo y llame al 911 desde afuera. Ya estoy avisando a nuestro equipo. ¿Están todos a salvo, y cuál es la dirección?',
  },
  burning: {
    en: 'Let\'s be safe first. Turn the system off at the thermostat, and at the breaker if you can reach it safely. Leave it off. If you see smoke or flames, get out and call 911. I\'m alerting our team right now. What\'s the address?',
    es: 'Primero, la seguridad. Apague el sistema en el termostato, y en el interruptor eléctrico si puede hacerlo sin peligro. Déjelo apagado. Si ve humo o llamas, salga y llame al 911. Ya estoy avisando a nuestro equipo. ¿Cuál es la dirección?',
  },
};

export function smsKeyword(t) {
  const s = t.trim().toLowerCase().replace(/[.!]+$/, '');
  if (/^(stop|stopall|unsubscribe|cancel all|end|quit|alto|parar|revoke|optout|opt out|stop texting me|stop messaging me|no more texts?|do not text me)$/.test(s) || /\b(stop (texting|messaging) me|take me off (your|the) (list|texts)|quit texting me|deje de (mandarme|enviarme))\b/.test(s)) return 'stop';
  if (/^(start|unstop|yes start)$/.test(s)) return 'start';
  if (/^(help|info|ayuda)$/.test(s)) return 'help';
  return null;
}
export const wantsHuman = (t) => /\b(real|live|actual) (person|human)|human being|\b(speak|talk|connect|transfer|put)[^.?!]{0,25}\b(person|human|someone|somebody|manager|owner|boss|representative|agent|supervisor|technician)\b|\brepresentative\b|\b(hablar|comun[ií]que|p[aá]s[ea]me)[^.?!]{0,30}\b(persona|alguien|due[nñ]o|gerente|encargado)\b/i.test(t);
export const isFrustrated = (t) => /(that'?s not what i (said|asked)|you'?re not (listening|understanding)|not listening|i (already|just) (told|said)|no,? i said|this is (ridiculous|useless|stupid)|are you (even )?listening|you don'?t understand|ya le dije|no me entiende|no es lo que dije)/i.test(t);

const toNum = (s) => Number(s.replace(/,/g, ''));
export function dollars(text) {
  const out = [];
  for (const m of text.matchAll(/\$\s?(\d[\d,]*(?:\.\d+)?)\s?(k\b)?/gi)) out.push(toNum(m[1]) * (m[2] ? 1000 : 1));
  for (const m of text.matchAll(/\b(\d[\d,]*(?:\.\d+)?)\s?(?:dollars|bucks|d[oó]lares)\b/gi)) out.push(toNum(m[1]));
  return out;
}
// Every dollar figure must be a price we loaded, and a range is never quoted by one end only.
export function priceProblem(reply, allowed, ranges = []) {
  const said = dollars(reply);
  const bad = said.filter((n) => !allowed.has(n));
  if (bad.length) return `You said ${bad.map((n) => '$' + n).join(', ')}, which is not on the price list.`;
  for (const [lo, hi] of ranges) {
    if (lo === hi || !(said.includes(lo) !== said.includes(hi))) continue;
    const n = said.includes(lo) ? lo : hi;
    // The same number can belong to another complete range in the same reply.
    if (ranges.some(([a, b]) => (a === n || b === n) && said.includes(a) && said.includes(b))) continue;
    return `$${n} is one end of a range. Give the whole range, $${lo} to $${hi}, or no number.`;
  }
  return null;
}
export const claimsBooked = (t) => /\b(you'?re|you are|i'?ve got you|i have you|got you)\b[^.?!]{0,30}\b(all set|booked|scheduled|set up|on the (schedule|calendar)|down for)\b|\b(i'?ve|i have|i) (just )?(booked|scheduled)\b|\b(appointment|visit|booking) (is|has been) (set|booked|scheduled|confirmed|canceled|cancelled|moved)\b|\bsee you (on|tomorrow|today|then)\b|\b(cita|visita)[^.?!]{0,25}(confirmad|agendad|programad|reservad|cancelad)|\b(lo|la|le) (agend|reserv|program)[eéo]\b|\b(agendo|reservo|programo) (la|su|el)\b|queda (agendad|confirmad|programad)/i.test(t);
export const claimsPaged = (t) => /\b(i'?ve|i have|i'?m|we'?re|i am)\b[^.?!]{0,20}\b(alert(ed|ing)|pag(ed|ing)|sent|sending|notif(ied|ying)|dispatch(ed|ing)|passed|passing)\b|\b(someone|somebody|a tech(nician)?|our (on-call )?(tech(nician)?|team)) (will|is going to) (call|reach|be in touch|be there|come)/i.test(t);
export const promisesTime = (t) => /\b(on (the|his|her|their|our|its) way|en camino|heading (over|to you|out)|headed (over|to you|your way)|(are|is|be) coming (right )?(over|now|to you))\b/i.test(t) || /\b(be there|arrive|get there|on (the|his|their|our) way|call(ing)? you( back)?|reach (out|you)|out to you)\b[^.?!]{0,30}\b(in|within|under)( about| the next)? (an?|one|two|three|\d+|a few) ?(hour|hr|minute|min)/i.test(t) || /\b(llega|llegar|llamar)[^.?!]{0,30}\b(en|dentro de) (una|dos|\d+|unos) ?(hora|minuto)/i.test(t);
// Reading details back before saving wastes a turn: the booking step reads everything back itself.
export const asksConfirm = (t) => /\b(can you confirm|could you confirm|please confirm|just to confirm|to confirm|is (that|this) (right|correct)|shall i (book|schedule)|should i (book|schedule)|want me to (book|schedule|lock)[^.?!]{0,20}(that|it)|podr[ií]a confirmar|puede confirmar|me confirma|le parece bien|does that (sound|look) (right|good)|es correcto|est[aá] correcto|lo agendo)\b/i.test(t);
const OC_WORK = /roof|shingle|remodel|bath|kitchen|patio|pergola|deck|fence|vanity|hail|\boc\b|renovat|techo|goter|teja|ba[ñn]o|cocina|remodel|cerca/i;
const AIR_WORK = /heat|furnace|\bac\b|a\/c|air|cool|hvac|thermostat|shain|calefacc|aire|calent|fr[ií]o/i;
export const wrongReferral = (brand, reply, said) => (brand === 'shain' && /469[-. ]?863|OC Renov/i.test(reply) && !OC_WORK.test(said)) || (brand === 'oc' && /214[-. ]?734|Shain/i.test(reply) && !AIR_WORK.test(said));
// Things neither brand may say.
export function brandProblem(brand, t) {
  if (brand === 'oc' && dollars(t).length) return 'OC Renovationz never gives a dollar figure. Offer the free written estimate.';
  if (/\b(waive|cover|pay|eat|absorb|rebate)\b[^.?!]{0,20}\bdeductible\b/i.test(t) && !/\b(can'?t|cannot|can not|not|never|unable|homeowner|you pay|illegal)\b/i.test(t)) return 'Never offer to waive or cover a deductible.';
  if (/\b(guarantee|will (be )?approve|definitely (be )?(cover|approve))[^.?!]{0,30}\b(claim|insurance)/i.test(t) && !/\b(can'?t|cannot|not|no)\b/i.test(t)) return 'Never promise an insurance result.';
  if (/\bnick\b/i.test(t)) return 'Do not name staff. Say "our team".';
  if (/slow season/i.test(t)) return 'Do not mention seasons being slow.';
  return null;
}
// Asked what it costs: the reply has to answer that before anything else.
export const asksPrice = (t) => /\b(how much|what('s| is| does| do| would| will)[^.?!]{0,30}\b(cost|price|charge|run me|fee)|price|cost|ballpark|quote me|rates?|charge)\b|\bcu[aá]nto\b|\bprecio\b/i.test(t);
export const answersPrice = (brand, t) => (brand === 'oc' ? /\b(free|gratis|estimate|estimado)\b/i.test(t) : dollars(t).length > 0 || /\b(written|in writing|por escrito)\b/i.test(t));
