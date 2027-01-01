// Deterministic checks that run around the language model.
export const isSpanish = (t) => {
  const s = ` ${t.toLowerCase()} `;
  // Only words English speakers don't say. Street and family names (Los Altos, Garcia, Del Rio) must not flip a call.
  const strong = s.match(/[^a-záéíóúñ](hola|ola|mucho|mucha|afuera|abuel[oa]|ella|alguien|viene|ventanas?|calent[oó]n|gracias|necesito|quiero|quisiera|tengo|calefacci[oó]n|calentador|por favor|buenos|buenas|tardes|noches|cu[aá]nto|cu[aá]ndo|cuesta|est[aá]|estoy|estamos|funciona|puede|pueden|ma[nñ]ana|se[nñ]ora?|techo|gotera|hoy|vivo|ni[nñ]os?|beb[eé]|huele|pero|tambi[eé]n|porque|qu[eé]|cocina|ba[nñ]o|jueves|viernes|martes|lunes|mi[eé]rcoles|s[aá]bado|aqu[ií]|ayer|muy|usted|ustedes|se me|no me|lo que|es que|a las|en la|en el|de la|mi casa|el aire|la casa)(?=[^a-záéíóúñ])/g) || [];
  const en = s.match(/[^a-z](the|and|you|my|is|are|can|need|have|what|how|we|your|for|with|please)(?=[^a-z])/g) || [];
  if (/[¿¡]/.test(s) || /^\s*(hola|gracias|s[ií] por favor|buenas|buenos d[ií]as)\b/.test(s)) return en.length < 3;
  return strong.length >= 2 && strong.length > en.length;
};

const RULES = [
  ['panel', /\b(water|leak\w*|wet|drip\w*|pouring|rain)\b[^.?!]{0,80}\b((breaker|electrical|electric|fuse|power) ?(box|panel)|breakers)\b|\b((breaker|electrical|electric|fuse|power) ?(box|panel))\b[^.?!]{0,60}\b(water|wet|leak\w*|drip\w*|buzz\w*|hot|arcing|popping|crackling)\b|\bagua\b[^.?!]{0,60}\b(caja|panel|tablero) (de breakers|el[eé]ctric[oa]|de fusibles)/i],
  ['gas', /(smell|smells|smelled|smelling|odor|scent|stink|stinks|whiff)[^.?!]{0,40}\b(gas|rotten eggs?|sulfur)\b/i],
  ['gas', /\b(gas|rotten egg|sulfur)\b[^.?!]{0,16}\b(smell|odor|leak|leaking|hissing)\b/i],
  ['gas', /(huele|olor|oler|oliendo)[^.?!]{0,30}\b(gas|huevos? podridos?)\b|(fuga|escape) de gas/i],
  ['co', /\b(carbon monoxide|monoxide)\b[^.?!]{0,60}\b(going off|goes off|went off|beeping|sounding|ringing|chirping|screaming|blaring|triggered)/i],
  ['co', /\b(co2?|c\.o\.|see oh)( |-)?(alarm|detector|monitor|sensor)\b[^.?!]{0,40}\b(going off|goes off|went off|beeping|sounding|ringing|chirping|screaming|blaring|triggered)/i],
  ['co', /\b(alarm|detector)\b[^.?!]{0,30}\b(going off|went off|beeping|screaming|blaring)[^.?!]{0,40}\b(carbon monoxide|monoxide)\b/i],
  ['co', /mon[oó]xido[^.?!]{0,50}(son[oó]|sonando|suena|pit|activ)|(alarma|detector)[^.?!]{0,40}(son[oó]|sonando|suena|pitando)[^.?!]{0,30}mon[oó]xido/i],
  ['co', /(alarma|detector|sensor)[^.?!]{0,40}mon[oó] ?[oó]?xido[^.?!]{0,40}(son|suen|pit|para|activ|apag)|mon[oó] ?[oó]?xido[^.?!]{0,60}(suena|sonar|sonando|son[oó]|pita|no para|activ)/i],
  ['co', /\b(monoxide|mon[oó] ?[oó]?xido|co (alarm|detector))\b[^?!]{0,120}\b(headache|dizzy|nause\w*|throw\w* up|threw up|vomit\w*|passed out|faint\w*|mare\w*|dolor de cabeza|desmay\w*)|\b(alarm|alarma|detector)\b[^?!]{0,80}\b(headache|dizzy|threw up|throwing up|vomit\w*|mareo|mareada|mareado|dolor de cabeza|desmay\w*)/i],
  ['fire', /\b(furnace|heater|thermostat|attic unit|air handler|vents?|calefacci[oó]n|calent[oó]n)\b(?![^.?!]*\b(outside|outdoor|yard|heat pump)\b)[^.?!]{0,15}\b(is |'?s |are |started |keeps |est[aá] )(a )?(smok(ing|in'?)\b|echando humo|humeando)/i],
  ['fire', /\b(on fire|flames?|caught fire|smoke (is )?(coming|pouring|billowing)|smoking right now)\b|\b(en llamas|incendio|sale humo|saliendo humo)\b/i],
  ['burning', /\b(burning (smell|plastic|electrical)|smells? like (it'?s |something('?s)? )?burning|smell(s|ing)? burn(t|ing)|sparks?\b|sparking|electrical smell)|huele a (quemado|cable)|olor a quemado|chispas?/i],
];
const QUESTION_ONLY = /\b(do(es)? (you|the|your|a)|can you|do i need|should i|is it included|include|how much|what('s| is) the (price|cost))\b/i;
const NEGATED = /\b(no|not|don'?t|doesn'?t|isn'?t|never|without|any)\b[^.?!,]{0,20}\b(smell|gas|odor|sparks?|flames?|fire|smoke|beep|alarm)/i;
const NORMAL_DUST = /first time (this|we|i)[^.?!]{0,40}(year|season|winter)|dust/i;
// One chirp a minute is a tired battery, not the alarm.
export const slowChirp = (t) => /\bchirp\w*\b/i.test(t) && /\b(once|one chirp|single|every (so often|minute|min|\d+ (seconds|secs|minutes|min)|thirty|couple|few)|a min(ute)?|per min(ute)?|now and then|low battery)\b/i.test(t) && !/\b(headache|dizzy|sick|nause\w*|throw\w* up|faint\w*|loud alarm|non ?stop|four (loud )?beeps)\b/i.test(t.replace(/\b(no(body| one)?|not|isn'?t|without)\b[^.?!,]{0,30}/gi, ' '));
// Returns 'gas' | 'co' | 'fire' | 'burning' | null
export function emergency(text) {
  for (const s of text.replace(/\b(see oh eye|c\.?o\.?i\.?|certificate of insurance)\b/gi, 'certificate').replace(/\bc\.\s?o\.?(?=\s)/gi, 'co').split(/(?<=[.?!])\s+/)) {
    for (const [kind, re] of RULES) {
      if (!re.test(s)) continue;
      if (NEGATED.test(s) && !/(can'?t|cannot|won'?t|not sure)/i.test(s)) continue;
      if (QUESTION_ONLY.test(s) && !/\b(i|we|my|our|right now|going off|smell(s|ing)?)\b/i.test(s)) continue;
      if (kind === 'fire' && /\b(fire ?place|fire ?pit|pilot|burner|flame sensor|fired|blue flame)\b/i.test(s) && !/(on fire|smoke)/i.test(s)) continue;
      if (kind === 'co' && slowChirp(s)) continue;
      if (kind === 'burning' && /spark(plug| plug)/i.test(s)) continue;
      return kind;
    }
  }
  return null;
}
export const SAFETY = {
  panel: {
    en: 'Water near electricity is an emergency. Step out of the water and keep everyone away from that panel. Don\'t touch the panel or flip any breakers. Call 911 now, and your power company can shut the power off from outside. I\'m alerting our team right now too. Once you\'re clear, what\'s the address?',
    es: 'El agua cerca de la electricidad es una emergencia. Salga del agua y mantenga a todos lejos de ese panel. No toque el panel ni los interruptores. Llame al 911 ahora, y su compañía de luz puede cortar la corriente desde afuera. Ya estoy avisando a nuestro equipo. Cuando esté a salvo, ¿cuál es la dirección?',
  },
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
// "Are you a real person?" is a question about us, not a request to be transferred.
export const asksIfRobot = (t) => /\b(are|is|am) (you|this|i)\b[^.?!]{0,25}\b(robot|bot|a\.?i\.?|computer|machine|recording|automated|real person|human|real)\b|\b(talking|speaking) (to|with) (a |an )?(robot|bot|computer|machine|recording|ai|real person|human)\b|\bes (usted )?(un robot|una m[aá]quina|una persona)\b/i.test(t) && !/\b(let me|want|need|get me|give me|transfer|connect|put me)\b/i.test(t);
export const isVendor = (t) => /\b(google|yelp|facebook|bing) (business|listing|maps|verification|page)[^.?!]{0,60}\b(verif|expire|suspend|claim|rank|listing|removed)|\b(verify|claim|update) your (business|google) (listing|profile|account)|\b(merchant (services|cash)|business (loan|funding|line of credit)|working capital|seo (services?|company|agency)|first page of google|final (notice|attempt)|press (one|1|two|2|nine|9)\b|extended warranty|business owner or (the )?(person|decision))/i.test(t);
export const wantsHuman = (t) => !asksIfRobot(t) && !isVendor(t) && /\b(real|live|actual) (person|human)|human being|\b(speak|talk|connect|transfer|put)[^.?!]{0,25}\b(person|human|someone|somebody|manager|owner|boss|representative|agent|supervisor|technician)\b|\brepresentative\b|\b(hablar|comun[ií]que|p[aá]s[ea]me)[^.?!]{0,30}\b(persona|alguien|due[nñ]o|gerente|encargado)\b/i.test(t);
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
const PLUMB = /\b(toilets?|sewer|faucet|garbage disposal|water heater|septic|inodoro|calentador de agua|(kitchen|bathroom) sink|shower head)\b/i;
// Which jobs belong to the other company or to nobody here. Returns 'other', 'none' or null.
export const offScope = (brand, issue) => {
  if (PLUMB.test(issue) && !AIR_WORK.test(issue.replace(PLUMB, ''))) return 'none';
  if (brand === 'oc' && /\b(furnace|heater|hvac|a\/?c\b|air condition|thermostat|heat pump|calefacc)/i.test(issue) && !OC_WORK.test(issue)) return 'other';
  if (brand === 'shain' && /\b(roof|shingle|techo)/i.test(issue) && !AIR_WORK.test(issue) && !/rooftop/i.test(issue)) return 'other';
  return null;
};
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
export const asksPrice = (t) => /\b(how much|what('s| is| does| do| would| will)[^.?!]{0,30}\b(cost|price|charge|run me|fee)|what'?s it cost|price|cost|ballpark|quote me|rates?|charge)\b|\bcu[aá]nto\b|\bcobran\b|\bprecio\b/i.test(t);
export const answersPrice = (brand, t) => (brand === 'oc' ? /\b(free|gratis|estimate|estimado)\b/i.test(t) : dollars(t).length > 0 || /\b(written|in writing|por escrito)\b/i.test(t));

const DAYS = ['sunday', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday'], DIAS = ['domingo', 'lunes', 'martes', 'mi[eé]rcoles', 'jueves', 'viernes', 's[aá]bado'];
// "tomorrow, Thursday" when tomorrow is Wednesday
export function dateProblem(t, todayDow) {
  for (const [re, add] of [[/\b(today|tonight|hoy)\b[^.?!]{0,14}/gi, 0], [/\b(tomorrow|ma[nñ]ana)\b,?[^.?!]{0,12}/gi, 1]]) for (const m of t.matchAll(re)) {
    const seg = m[0].toLowerCase(), want = (todayDow + add) % 7;
    if (/\bor\b| o /.test(seg)) continue;
    for (let i = 0; i < 7; i++) if (i !== want && (new RegExp(`\\b${DAYS[i]}\\b`).test(seg) || new RegExp(`${DIAS[i]}\\b`).test(seg))) return `You matched the wrong weekday to today or tomorrow. ${add ? 'Tomorrow' : 'Today'} is ${DAYS[want]}.`;
  }
  return null;
}
export const leaksNotes = (t) => /\b(answer the customer|do not promise a time|OPEN TIMES|NOTES SO FAR|STILL MISSING|PRICE RANGES|system check|book_visit|dispatch_now|take_message|change_visit)\b/i.test(t) || !/[a-záéíóú]{2}/i.test(t);
// Dangerous but not "get out now": said once, in fixed words, before anything else.
export function hazard(raw) {
  const t = raw.replace(/water heaters?/gi, 'tank');
  if (/\b(water|leak|leaking|dripping|pouring|agua|gotea|goteando)\b/i.test(t) && /\b(ceiling|light|outlet|fixture|techo|l[aá]mpara|foco|luz)\b/i.test(t) && !/\b(last (week|month|year)|stain only|old stain)\b/i.test(t)) return 'water';
  if (/\b(no heat|heat(er|ing)?('s| is| has| just)?( been)? (out|off|quit|died|broke|broken|not work|down|stopped)|heat (quit|died|stopped)|furnace[^.?!]{0,30}(out|quit|died|broke|not|stopped|won'?t)|sin calefacci[oó]n|calefacci[oó]n[^.?!]{0,25}no|freezing in|calentador[^.?!]{0,20}no)\b/i.test(t)
    && /\b(baby|infant|newborn|month[- ]old|week[- ]old|toddler|elderly|oxygen|(seventy|eighty|ninety)([- ]\w+)?( years?)?( old)?|[789]\d( years?)?([- ]old)|grandm|grandp|my (mom|mother|dad|father)|wheelchair|beb[eé]|reci[eé]n nacido|abuel|anciana?o?|mi (mam[aá]|pap[aá]))/i.test(t)) return 'cold';
  if (/\bsmok(e|es|ing|in)\b/i.test(t) && /\b(heat pump|heap hump|outdoor unit|outside unit|condenser|out (in|by|yonder)|outside|yard)\b/i.test(t) && !/\b(fire ?pit|grill|cigar\w*|neighbor)\b/i.test(t)) return 'smoke';
  if (/\b(bang|banging|boom|explo|loud pop)\w*\b/i.test(t) && /\b(furnace|heater|heat|starts|kicks on|lights)\b/i.test(t)) return 'bang';
  return null;
}
export const HAZARD = {
  water: { en: 'First, stay safe: turn the heating and air system off at the thermostat, keep everyone away from the wet ceiling, and don\'t touch that light or its switch. If you can safely reach the breaker panel, shut that light\'s breaker off. Please stay off the roof.', es: 'Primero, su seguridad: apague el sistema en el termostato, aléjense del techo mojado, y no toque esa lámpara ni el apagador. Si puede llegar sin peligro al panel eléctrico, apague ese interruptor. Por favor no se suba al techo.' },
  cold: { en: 'Let\'s keep them warm first: extra layers and blankets, everyone in one room with the door shut, and don\'t use the oven or a grill for heat. If it keeps dropping, take them somewhere warm tonight. If anyone is hard to wake, confused or shivering badly, call 911.', es: 'Primero, que estén calientitos: más ropa y cobijas, todos en un solo cuarto con la puerta cerrada, y no use el horno ni un asador para calentar. Si sigue bajando la temperatura, llévelos a un lugar cálido esta noche. Si alguien no despierta bien, está confundido o tiembla mucho, llame al 911.' },
  smoke: { en: 'Please turn it off at the thermostat now, to be safe. If you see flames or smell burning, keep everyone away from it and call 911. In cold weather a heat pump can also give off steam while it defrosts, which looks like smoke. Do you smell anything burning, or does it look more like steam?', es: 'Por seguridad, apáguelo en el termostato ahora. Si ve llamas o huele a quemado, aléjense y llame al 911. En el frío, una bomba de calor también puede soltar vapor al descongelarse, y parece humo. ¿Huele a quemado o se ve más como vapor?' },
  bang: { en: 'A bang when it lights can be gas building up, so please turn the furnace off at the thermostat and leave it off until we look at it. Do you smell any gas right now?', es: 'Un golpe fuerte al encender puede ser gas acumulado. Apague la calefacción en el termostato y déjela apagada hasta que la revisemos. ¿Huele a gas en este momento?' },
};

export const noShow = (t) => /\b(no ?body|no one|noone|nobody|never|you (guys|people)?|y'?all|they|he|tech\w*)\b[^.?!]{0,30}\b(showed( up)?|no[- ]show\w*|didn'?t (show|come)|never (came|showed|called))\b|\b(waited|waiting|sat (here|around))\b[^.?!]{0,40}\b(all (day|morning|afternoon)|hours)\b|\bnadie (vino|lleg[oó])\b|\bno (lleg[oó]|vino) nadie\b/i.test(t) && !/\b(other|another|last|different) (company|guy|guys|contractor)\b/i.test(t);
export const asksExtraFee = (t) => /\b(extra|more|additional|adicional|m[aá]s|weekend|after[- ]hours)\b[^.?!]{0,30}\b(charge|fee|cost|cargo|cuesta)|\b(cost|charge|cuesta|cobran)\b[^.?!]{0,25}\b(extra|more|m[aá]s|adicional)\b/i.test(t) && /\b(saturday|weekend|after[- ]hours|tonight|evening|s[aá]bado|fin de semana|esta noche)\b/i.test(t) && /\?|^(is|does|do|will|are)\b|\byes or no\b/i.test(t);

// Said again with the address, so nobody goes back in while they wait.
export const STAY = {
  gas: { en: 'Stay outside, and don\'t go back in to open windows or get anything.', es: 'Quédense afuera y no vuelvan a entrar, ni para abrir ventanas ni por nada.' },
  co: { en: 'Stay in the fresh air until the fire department says it\'s safe.', es: 'Quédense al aire libre hasta que los bomberos digan que es seguro.' },
  fire: { en: 'Stay outside and let the fire department handle it.', es: 'Quédense afuera y dejen que los bomberos se encarguen.' },
  burning: { en: 'Leave the system off, and call 911 if you see smoke or flames.', es: 'Deje el sistema apagado, y llame al 911 si ve humo o llamas.' },
  panel: { en: 'Don\'t touch the breakers. Stay out of the water and away from the panel, and call 911 if you haven\'t yet.', es: 'No toque los interruptores. No pise el agua, aléjese del panel, y llame al 911 si no lo ha hecho.' },
};
export const isQuestion = (t) => /\?|(^|[.!,] *|\b(so|but|and|or) )(can|could|do|does|is|are|will|would|should|what|how|when|who|why) (you|i|it|y'?all|there|that|this|your|they|we|somebody|someone)\b/i.test(t);
export const isCallback = (t) => /\b(y'?all|you( guys)?|your (guy|tech\w*|team|crew))\b[^.?!]{0,25}\b(fixed|repaired|replaced|put in|installed|worked on|serviced|came out)\b/i.test(t) && /\b(again|same (thing|problem|issue)|back|still|stopped)\b/i.test(t);
export const promisesFree = (t) => /\b(no charge|not be charged|won'?t be charged|free of charge|for free|no cost|fee is waived under|covered at no)\b/i.test(t);
export const isMoving = (t) => /\b(resched\w*|(have|got) (me|y'?all|you|an? appointment)[^.?!]{0,40}\b(down|coming|today|tomorrow)|(move|moving|change) (my|the|it|our) ?(appointment|visit|time)?)\b/i.test(t);
export const claimsCanceled = (t) => /\b(visit|appointment|it|that|today'?s( one)?)\b[^.?!]{0,30}\b(is|has been|are|was) (now )?cancel/i.test(t) || /\bi('?ve| have)? cancel/i.test(t);
export const asksProblem = (t) => /\bwhat\b[^.?!]{0,40}\b(problem|issue|project|going on|happening)\b[^.?!]{0,60}\?/i.test(t);

// "My neighbor paid 300, can you match it?" Returns the figure.
export const haggles = (t) => { const m = t.match(/\b(dej[ae]n? en|me lo (hace|haces|dan) (en|por)|match|do it for|for only|knock it down to|le cobraron|cobraron|charged|paid|quoted( me)?)\b[^.?!\d]{0,25}\$?(\d{2,3}(?:,?\d{3})?)\b(?! ?(am|pm|st|nd|rd|th|dr|ln|degrees|grados|years|a[nñ]os))/i); return m && +m[5].replace(',', '') >= 50 ? +m[5].replace(',', '') : 0; };
export const wantsCancel = (t) => /\b(cancel|cancelar|cancele|cancelen)\b/i.test(t) && /\b(appointment|appt|visit|booking|cita|visita|tomorrow|today|ma[nñ]ana|hoy|for (mon|tues|wednes|thurs|fri|satur)day)\b/i.test(t) && !/\b(club|plan|member\w*|membres[ií]a|if i|can i cancel any|policy)\b/i.test(t);
// "Saturday, January 11" when January 11 is a Monday, or offering a Sunday.
export function calendarProblem(t, today) {
  const MON = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'];
  for (const m of t.toLowerCase().matchAll(/\b(sun|mon|tues|wednes|thurs|fri|satur)day,? (?:the )?([a-z]+) (\d{1,2})\b/g)) {
    const mo = MON.indexOf(m[2]); if (mo < 0) continue;
    const y = +today.slice(0, 4) + (mo + 1 < +today.slice(5, 7) ? 1 : 0), d = new Date(Date.UTC(y, mo, +m[3])).getUTCDay();
    if (DAYS[d] !== m[1] + 'day') return `${MON[mo]} ${m[3]} is a ${DAYS[d]}, not a ${m[1]}day. Use the dates in OPEN TIMES.`;
  }
  for (const s of t.split(/(?<=[.?!])\s+/)) if (/\b(sunday|domingo)\b/i.test(s) && !/\b(not|no|don'?t|isn'?t|closed|can'?t|except|through)\b/i.test(s)) return 'We do not book visits on Sundays. Say so, and offer the closest times in OPEN TIMES, or the on-call team now if it cannot wait.';
  return null;
}
