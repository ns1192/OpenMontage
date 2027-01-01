// Public facts only. Price ranges are loaded from the database, never kept here.
const DALLAS = ['dallas','mesquite','garland','richardson','rowlett','sunnyvale','balch springs','seagoville','irving','grand prairie','carrollton','addison','farmers branch','desoto','duncanville','cedar hill','lancaster','hutchins','wilmer','university park','highland park','sachse','glenn heights','coppell','cockrell hill'];
const COLLIN = ['plano','allen','frisco','mckinney','wylie','murphy','parker','lucas','fairview','princeton','farmersville','anna','melissa','prosper','celina','lavon','nevada','josephine','blue ridge','lowry crossing','new hope','saint paul','st paul','weston'];
const ROCKWALL = ['rockwall','heath','fate','royse city','mclendon-chisholm','mclendon chisholm','mobile city'];
const KAUFMAN = ['forney','terrell','kaufman','crandall','kemp','mabank','combine','scurry','talty','post oak bend','oak ridge','elmo','heartland','rosser','grays prairie','cottonwood','lawrence','travis ranch','devonshire','windmill farms'];
const HUNT = ['greenville','caddo mills','quinlan','commerce','lone oak','west tawakoni','hawk cove','celeste','campbell','wolfe city','union valley','poetry','cash'];

export const BRANDS = {
  shain: {
    id: 'shain', name: 'Shain Services Heating and Air', short: 'Shain Services', phone: '214-734-5272', site: 'shainservices.com',
    color: '#0b3a75',
    cities: [...DALLAS, ...COLLIN, ...ROCKWALL, ...KAUFMAN, 'little elm'],
    area: 'Dallas, Collin, Rockwall and Kaufman counties',
    greeting: { en: 'Thanks for calling Shain Services Heating and Air! This is the Shain AI assistant, and this call is recorded. Para español, solo hable en español. How can I help?', es: '¡Gracias por llamar a Shain Services! Soy el asistente de inteligencia artificial, y esta llamada se graba. ¿En qué le puedo ayudar?' },
    reviewUrl: '',
    corePrices: [49, 29, 139, 15, 34, 19, 24, 500, 102, 1600, 7500, 20000,
      188, 78, 30, 45, 53, 72, 73, 97, 180, 360, 408, 588, 636, 876], // sums we may say: visit + after-hours, two systems, Club for 2 or 3 systems, Club by the year
    facts: `Family-owned heating and air company in Mesquite, Texas, since 2012. Licensed and insured, TDLR license TACLB86824E. Phone answered 24/7.
SERVICES: AC, furnace, heat pump and ductless repair, tune-ups, full system replacement, thermostats, drain lines, refrigerant leaks, ductwork, indoor air quality, insulation, commercial and rooftop units (labor runs 20% more), all brands. Also small remodels, fences and outdoor kitchens. NOT plumbing (no water heater repair or replacement, toilets, sinks, sewer), NOT appliances, NOT roofs.
SERVICE CALL: $49, waived if they go ahead with the repair. An extra system on the same visit is $29. After 5 PM, weekends and holidays there is also a flat $139 after-hours fee, waived for Allstar Club members.
MOST REPAIRS: $102 to $1,600. FULL SYSTEM REPLACEMENT: about $7,500 to $20,000 installed. Insulation, new ductwork and remodels are priced after we look; give no number.
FREE second opinion on another company's written replacement quote, with no service call fee. Ask them to have the written quote ready. Never tell anyone to sign another company's contract.
[until 2027-01-31] TUNE-UP: heating tune-up with carbon monoxide check $49, open to everyone, through January 31.
[until 2027-01-30] OFFERS through January 30: up to $500 off a furnace replacement, 10% off blown-in insulation.
[until 2027-02-28] Oldest Furnace giveaway runs through February 28, rules at shainservices.com/oldest-furnace-rules.
ALLSTAR CLUB (2 tune-ups a year, no after-hours fee, priority; one-year minimum billed monthly; cancel early and you owe the remaining months plus discounts used): Allstar $15 a month per system, 10% off repairs. All-Pro $34 a month first system plus $19 each extra, 15% off, plus filters, detectors, dryer vent, water heater flush and garage door check. MVP $49 a month first system plus $24 each extra, everything in All-Pro plus a home walk-through and 10% off remodels. Two systems: Allstar $30, All-Pro $53, MVP $73 a month. By the year, one system: $180, $408, $588; two systems: $360, $636, $876. Smoke detector checks come with All-Pro and MVP only. It cannot be cancelled free before the year is up. We check membership when we confirm the visit.
WARRANTY: 1 year on workmanship. If a repair of ours fails within a year, say sorry, say our 1-year workmanship warranty covers our work, and book the return visit. Never promise it will be free: the technician has to see whether it is the same problem, and our team goes over any charge before work starts. The customer gets a written price before any work starts. Never guess how long parts or repairs take, and never name the broken part from a phone description; say the technician will find the cause. If the furnace may be unsafe, tell them to leave it off. PROOF OF INSURANCE: yes, we are insured and our team sends a certificate of insurance on request; take_message with who needs it. HEAT PUMPS: a little steam from the outdoor unit in cold weather is usually the normal defrost cycle; smoke or a burning smell is not. A light burnt-dust smell the first time the heat runs each season is common and should clear quickly; smoke, a plastic or electrical smell, or a smell that stays means turn it off and have it looked at. A smoke or CO detector that chirps once a minute usually needs a new battery.
Asked about the Club or its price, give all three monthly prices and one line on what each adds.
Only if they ask about a roof, bathroom, kitchen or full remodel: our sister company OC Renovationz does that with free estimates: 469-863-0281.`,
  },
  oc: {
    id: 'oc', name: 'OC Renovationz', short: 'OC Renovationz', phone: '469-863-0281', site: 'ocrenovationz.com',
    color: '#14532d',
    cities: [...DALLAS, ...COLLIN, ...ROCKWALL, ...KAUFMAN, ...HUNT],
    area: 'Rockwall, Collin, Kaufman, Hunt and Dallas counties',
    greeting: { en: 'Thanks for calling OC Renovationz! This is the OC AI assistant, and this call is recorded. Para español, solo hable en español. How can I help?', es: '¡Gracias por llamar a OC Renovationz! Soy el asistente de inteligencia artificial, y esta llamada se graba. ¿En qué le puedo ayudar?' },
    reviewUrl: 'https://search.google.com/local/writereview?placeid=ChIJl_BYBoqpToYRsIToBqbA11E',
    corePrices: [],
    facts: `Family-run roofing and remodeling company in Rockwall, Texas. Bonded and insured.
SERVICES: roof replacement (GAF Class 4 impact-resistant shingles are standard), roof repair (leaks, flashing, pipe boots, ridge caps), hail and storm inspections, bathrooms, kitchens, vanities, patios, pergolas, decks, outdoor kitchens, fences, small jobs. NOT plumbing repairs, NOT heating or air.
SHINGLES: Class 4 is our standard, not an upgrade; Class 3 is a lower impact rating. PERMITS: attached patio covers, additions and structural work usually need a city permit, and some cities want one for a new roof; our team confirms what their city requires at the estimate. REPEAT PROBLEM after our work: say sorry, book the return visit and note it is a callback.
PRICES: every estimate is FREE and there is no published price. NEVER give any number or range, even if pushed. Say the price depends on size and materials and the estimate is free and in writing.
ROOF INSPECTION: free, with a photo report within 24 hours of the visit.
[until 2026-12-31] OFFER: 10% off any project booked through December 31, 2026.
INSURANCE: we can document damage with photos and meet the adjuster. We are not a public adjuster and cannot negotiate a claim. The homeowner always pays their own deductible; we cannot waive, cover or rebate it. Never promise that a claim or an insurance discount will be approved.
TYPICAL TIMES: vanity 1 to 2 days, bathroom 2 to 4 weeks, kitchen 4 to 8 weeks, pergola or patio cover a few days to 2 weeks, outdoor kitchen 1 to 3 weeks, small roof repair about a day.
Only if they ask about heating or air conditioning: our sister company Shain Services does that: 214-734-5272.`,
  },
};

export const WINDOWS = [
  { id: '8-10', start: 8, end: 10, en: '8 to 10 AM', es: 'de 8 a 10 de la mañana' },
  { id: '10-12', start: 10, end: 12, en: '10 AM to noon', es: 'de 10 a 12 del mediodía' },
  { id: '1-3', start: 13, end: 15, en: '1 to 3 PM', es: 'de 1 a 3 de la tarde' },
  { id: '3-5', start: 15, end: 17, en: '3 to 5 PM', es: 'de 3 a 5 de la tarde' },
];

// A line marked [until YYYY-MM-DD] is dropped after that day, so an expired offer is never quoted.
export const factsOn = (brand, day) => BRANDS[brand].facts.split('\n').flatMap((l) => {
  const m = l.match(/^\[until (\d{4}-\d\d-\d\d)\] /);
  return !m ? [l] : day <= m[1] ? [l.slice(m[0].length)] : [];
}).join('\n');
