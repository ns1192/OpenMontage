import test from 'node:test';
import assert from 'node:assert/strict';
import * as G from '../src/guard.js';
import { openWindows, toMs, local, isAfterHours, isHoliday } from '../src/time.js';
import { checkPlace, heard, tidy, pickSlot, plain, mustAnswer, nearCity } from '../src/brain.js';
import { hmac, signed, same } from '../src/twilio.js';
import { findPrices } from '../src/prices.js';

test('real emergencies trip the safety script', () => {
  const yes = { gas: ['I smell gas in my house', 'theres a gas smell by the furnace', 'It smells like rotten eggs near my heater', 'huele a gas en mi cocina', 'i think we have a gas leak', "my kitchen smells like gas and I can't tell from where"], co: ['my carbon monoxide detector is going off', 'the CO alarm keeps beeping', 'the detector went off for carbon monoxide', 'la alarma de monóxido está sonando'], burning: ['there is a burning smell coming from the vents', 'I saw sparks at the unit', 'huele a quemado'], fire: ['my furnace is on fire', 'smoke is coming out of the unit'] };
  for (const [k, l] of Object.entries(yes)) for (const t of l) assert.equal(G.emergency(t), k, t);
});
test('near misses do not', () => {
  for (const t of ['Does the tune-up check for carbon monoxide?', 'how much is a carbon monoxide detector', "I don't smell any gas", 'do you work on gas furnaces', 'my smoke detector needs a battery', 'the pilot flame is blue', 'I got fired from my job so money is tight', 'No smoke or anything, it just quit', 'my gas furnace is not working', 'do you install fire pits and a gas line for the outdoor kitchen']) assert.equal(G.emergency(t), null, t);
});
test('prices must be on the list and ranges stay whole', () => {
  const a = new Set([49, 269, 379, 102, 1600]), r = [[269, 379], [102, 1600]];
  assert.equal(G.priceProblem('An igniter runs $269 to $379, plus the $49 service call.', a, r), null);
  assert.match(G.priceProblem('That is $300.', a, r), /not on the price list/);
  assert.match(G.priceProblem('It is $269.', a, r), /whole range/);
  assert.match(G.priceProblem('about 300 dollars', a, r), /not on/);
});
test('booking and time claims are caught', () => {
  for (const t of ["You're all set for Friday", 'I have you down for 10 to 12', 'Your appointment is confirmed', 'Su cita está confirmada', 'I booked that for you']) assert.ok(G.claimsBooked(t), t);
  for (const t of ['Would you like to get that scheduled?', 'I have Thursday 8 to 10 or 10 to noon. Which works?']) assert.ok(!G.claimsBooked(t), t);
  assert.ok(G.promisesTime('A tech will call you within 30 minutes')); assert.ok(!G.promisesTime('You get a photo report within 24 hours'));
  assert.ok(G.brandProblem('oc', 'A roof is about $9,000')); assert.ok(G.brandProblem('oc', 'Sure, we can cover your deductible')); assert.equal(G.brandProblem('oc', "We can't waive your deductible"), null);
});
test('text keywords, people and language', () => {
  assert.equal(G.smsKeyword('STOP'), 'stop'); assert.equal(G.smsKeyword('stop texting me'), 'stop'); assert.equal(G.smsKeyword('stop by tomorrow'), null);
  assert.ok(G.wantsHuman('let me talk to a real person')); assert.ok(!G.wantsHuman('can someone come tomorrow'));
  assert.ok(G.isSpanish('hola necesito ayuda con mi calefaccion')); assert.ok(!G.isSpanish('my heater is out in the casa')); assert.ok(!G.isSpanish('Hi, my name is Maria Garcia on Los Altos'));
});
test('openings respect the calendar, drive time, Sundays and holidays', () => {
  const now = toMs('2027-01-04', 9); // Monday
  assert.deepEqual(local(now), { day: '2027-01-04', h: 9, m: 0 });
  const o = openWindows({ now, busy: [[toMs('2027-01-05', 17, 30), toMs('2027-01-05', 19)]], taken: new Set(['2027-01-06|8-10']) }), has = (d, w) => o.some((x) => x.day === d && x.win === w);
  assert.ok(!has('2027-01-04', '8-10')); assert.ok(has('2027-01-04', '10-12')); assert.ok(!has('2027-01-05', '3-5')); assert.ok(has('2027-01-05', '1-3')); assert.ok(!has('2027-01-06', '8-10')); assert.ok(!o.some((x) => x.day === '2027-01-10'));
  assert.ok(isHoliday('2027-01-01')); assert.ok(isAfterHours(toMs('2027-01-04', 17))); assert.ok(!isAfterHours(now)); assert.equal(local(toMs('2027-07-06', 8)).h, 8);
});
test('a booking needs real details from the customer', () => {
  const said = 'my name is Dana Cruz 1422 Oak Hollow Drive Mesquite';
  assert.deepEqual(checkPlace('shain', { name: 'Dana Cruz', address: '1422 Oak Hollow Dr', city: 'Mesquite' }, said), []);
  assert.equal(checkPlace('shain', { name: 'John Smith', address: '99 Main St', city: 'Houston' }, said).length, 3);
  assert.deepEqual(checkPlace('shain', { name: 'Dana', address: '1422 Oak Hollow', city: 'Mesquite, TX' }, 'dana fourteen twenty two oak hollow mesquite'), []);
});
test('phone line requests must be signed', async () => {
  const p = { From: '+19725550100', To: '+12145550100' }, url = 'https://x.dev/twilio/sms', sig = await hmac('tok', url + 'From' + p.From + 'To' + p.To);
  const req = (s) => new Request(url, { method: 'POST', headers: s ? { 'x-twilio-signature': s } : {} });
  assert.ok(await signed(req(sig), 'tok', p)); assert.ok(!(await signed(req(sig), 'other', p))); assert.ok(!(await signed(req(''), 'tok', p))); assert.ok(!same('', ''));
});
test('price lookup finds the right lines and hides the past-customer special', () => {
  const rows = [['FU-401', 'f', 'Hot surface igniter', 'each', 1, 2], ['SP-002', 's', 'Cold Front heating maintenance', 'each', 3, 3], ['SP-001', 's', 'Heating maintenance special', 'each', 4, 4]];
  assert.equal(findPrices(rows, 'my furnace is out')[0][0], 'FU-401'); assert.ok(!findPrices(rows, 'cold front maintenance').some((r) => r[0] === 'SP-002'));
});

test('no false arrival, confirm loops or wrong referrals', () => {
  assert.ok(G.promisesTime("We're on our way to 45 Cedar Lane")); assert.ok(G.promisesTime('Our team is on the way')); assert.ok(!G.promisesTime('Our team has been alerted and will call you'));
  assert.ok(G.claimsBooked('Perfecto, agendo la visita para el jueves')); assert.ok(G.asksConfirm('¿Podría confirmar que es eso?')); assert.ok(!G.asksConfirm('Which works better?'));
  assert.ok(G.wrongReferral('shain', 'Call OC Renovationz at 469-863-0281', 'do you unclog toilets')); assert.ok(!G.wrongReferral('shain', 'Call OC Renovationz', 'my roof leaks'));
});

test('hears the address and city the first time', () => {
  assert.deepEqual(heard('shain', 'Luis Peña 77 calle Robles Mesquite'), { address: '77 calle Robles Mesquite', city: 'Mesquite', name: 'Luis Peña' });
  assert.deepEqual(heard('shain', 'its 1422 Oak Hollow Dr in Garland'), { address: '1422 Oak Hollow Dr', city: 'Garland' });
  assert.deepEqual(heard('shain', 'call me at 9725550142, I am on Dallas Street'), {});
});

test('addresses stay whole and half-days pick a real opening', () => {
  assert.equal(tidy('3 Elm Ct Plano', 'Plano'), '3 Elm Ct'); assert.equal(tidy('77 calle Robles, Mesquite', 'Mesquite'), '77 calle Robles'); assert.equal(tidy('12 Dallas', 'Dallas'), '12 Dallas');
  assert.equal(checkPlace('shain', { name: 'Al', address: '77', city: 'Mesquite' }, 'al 77 mesquite').length, 1);
  assert.equal(pickSlot([{ day: 'x', win: '10-12' }, { day: 'x', win: '1-3' }], { day: 'x', window: 'morning' }).win, '10-12');
});

test('callers cannot smuggle links, fake cities or silence an emergency', () => {
  assert.equal(plain('Bob <b>x</b> pay at evil.example/now'), 'Bob bx/b pay at'); assert.equal(plain('a'.repeat(900)).length, 60);
  assert.equal(checkPlace('shain', { name: 'Al', address: '7 Elm St', city: 'dallas pay at evil' }, 'al 7 elm').length, 1);
  assert.ok(mustAnswer({ channel: 'text', state: {} }, 'I smell gas')); assert.ok(!mustAnswer({ channel: 'text', state: { alerted: ['gas'] } }, 'I smell gas')); assert.ok(mustAnswer({ channel: 'text', state: {} }, 'STOP')); assert.ok(!mustAnswer({ channel: 'text', state: {} }, 'thanks'));
});

test('rules learned from the first blind test', () => {
  assert.equal(G.emergency('we need a see oh eye before your guys can go up on the roof'), null); assert.equal(G.emergency('my c.o. detector is beeping'), 'co');
  assert.ok(G.asksIfRobot('wait am I talking to a real person')); assert.ok(!G.wantsHuman('are you a real person')); assert.ok(G.wantsHuman('let me talk to a real person'));
  assert.ok(G.isVendor('your google business listing is about to be suspended')); assert.ok(!G.isVendor('I found you on Google, my heat is out'));
  assert.equal(G.hazard('water is dripping through my ceiling by the light'), 'water'); assert.equal(G.hazard('the heat quit and my mom is eighty one'), 'cold'); assert.equal(G.hazard('my heat is out'), null); assert.equal(G.hazard('theres a loud bang when the furnace starts'), 'bang'); assert.equal(G.hazard('my water heater light is out'), null);
  assert.ok(G.dateProblem('tomorrow, Thursday the 7th', 2)); assert.equal(G.dateProblem('tomorrow, Wednesday', 2), null); assert.equal(G.dateProblem('mañana, miércoles', 2), null);
  assert.ok(G.leaksNotes('The team already has this. Answer the customer.')); assert.ok(G.leaksNotes('......')); assert.ok(!G.leaksNotes('Our team already has this.'));
  assert.equal(G.offScope('oc', 'heater not working'), 'other'); assert.equal(G.offScope('oc', 'patio cover'), null); assert.equal(G.offScope('shain', 'clogged toilet'), 'none'); assert.equal(G.offScope('shain', 'furnace not heating'), null); assert.equal(G.offScope('shain', 'rooftop unit not cooling'), null);
  assert.ok(!G.isSpanish('I live on Camino Del Rio in Los Altos')); assert.ok(G.isSpanish('sí, mañana en la tarde está bien')); assert.ok(!G.isSpanish('si can you come today to my house'));
  assert.equal(nearCity('shain', 'balch spring'), 'Balch Springs'); assert.equal(nearCity('shain', 'fort worth'), ''); assert.equal(nearCity('shain', 'houston'), '');
  assert.equal(checkPlace('shain', { name: 'Al', address: 'Street number and street name', city: 'Forney' }, 'al forney').length, 1);
});

test('hears names given with an address, and does not mistake words for names', () => {
  assert.equal(heard('shain', 'tomorrow at 10 then. Sam Fox 12 Elm St Garland').name, 'Sam Fox'); assert.equal(heard('shain', "yeah this is maria lopez calling").name, 'Maria Lopez');
  for (const t of ["I'm at 12 Elm St", 'Its 12 Elm St', "i'm having trouble", 'Tuesday 10 works', 'this is about my furnace']) assert.equal(heard('shain', t).name, undefined, t);
});

test('expired offers are never quoted', async () => {
  const { factsOn } = await import('../src/brands.js');
  assert.match(factsOn('oc', '2026-12-31'), /OFFER: 10% off/); assert.ok(!/10% off|\[until/.test(factsOn('oc', '2027-01-01')));
  assert.match(factsOn('shain', '2027-01-30'), /\nOFFERS through/); assert.ok(!/OFFERS through/.test(factsOn('shain', '2027-01-31'))); assert.match(factsOn('shain', '2027-01-31'), /TUNE-UP: .*\$49/); assert.ok(!/TUNE-UP:/.test(factsOn('shain', '2027-02-01'))); assert.match(factsOn('shain', '2027-02-28'), /giveaway/); assert.ok(!/giveaway/.test(factsOn('shain', '2027-03-01')));
});

test('rules learned from the second blind test', () => {
  assert.equal(G.emergency('my co detector keeps chirping like once a min, everyones fine'), null); assert.ok(G.slowChirp('co detector keeps chirping like once a min')); assert.equal(G.emergency('co detector chirping once a minute and I have a headache'), 'co'); assert.equal(G.emergency('my co detector keeps chirping'), 'co');
  assert.equal(G.emergency('theres water coming down the wall from my attic unit its going in the breaker box'), 'panel'); assert.equal(G.emergency('the electrical panel is buzzing'), 'panel'); assert.equal(G.emergency('I flipped the breaker and the heat came back'), null);
  assert.ok(G.isSpanish('ola huele mucho a gas x el calenton q ago')); assert.ok(G.isSpanish('ok ya estamos afuera, mi abuela y ella'));
  assert.ok(G.isCallback('yeah yall fixed my furnace couple months back and its doin the same thing again')); assert.ok(!G.isCallback('can you fix my furnace again sometime'));
  assert.ok(G.promisesFree('so you will not be charged for the return visit')); assert.ok(G.claimsCanceled('your visit for today is cancelled')); assert.ok(!G.claimsCanceled('You can cancel any time by reply'));
  assert.ok(G.isMoving('hi i have yall coming today at one but i gotta move it')); assert.ok(!G.isMoving('I need to get my heat going')); assert.ok(G.asksProblem('What is the specific problem you are having with the furnace?'));
  assert.equal(heard('oc', 'yes hello i am wanting one patio cover for the back').name, undefined);
  assert.ok(G.isQuestion('sachse. permit is needed or not?')); assert.ok(!G.isQuestion('leon matsuda'));
});

test('more rules from the second blind test', () => {
  for (const t of ['ay señorita la alarma esa del mono oxido no para de sonar y mi niña vomitó', 'la alarma esa del monóxido no para de sonar', 'the alarm is going and my daughter threw up']) assert.equal(G.emergency(t), 'co', t);
  assert.equal(G.emergency('my furnace is smoking'), 'fire'); assert.equal(G.emergency("my heat pump's a smokin out yonder in the yard then it quits"), null); assert.equal(G.hazard('my heat pumps a smokin out yonder in the yard'), 'smoke'); assert.equal(G.emergency('do you install carbon monoxide detectors'), null);
  assert.equal(G.haggles('a mi vecino le cobraron 300'), 300); assert.equal(G.haggles('me lo dejan en 300 tambien?'), 300); assert.equal(G.haggles('I said 10 to 12'), 0); assert.equal(G.haggles('he said 1150 Bethany Road'), 0);
  assert.ok(G.wantsCancel('tengo una cita para mañana y la quiero cancelar')); assert.ok(!G.wantsCancel('can I cancel the club plan'));
  assert.ok(G.calendarProblem('this Saturday, January 11?', '2027-01-07')); assert.equal(G.calendarProblem('Saturday, January 9, 8 to 10', '2027-01-07'), null); assert.ok(G.calendarProblem('We can definitely come out this Sunday.', '2027-01-07')); assert.equal(G.calendarProblem("We don't book visits on Sundays.", '2027-01-07'), null);
});
