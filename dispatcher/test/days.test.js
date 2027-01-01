import test from 'node:test';
import assert from 'node:assert/strict';
import { daysIn, settleDay } from '../src/days.js';
import { toMs } from '../src/time.js';
import * as G from '../src/guard.js';
import { cityFix } from '../src/brain.js';
const WED = toMs('2027-01-06', 9), C = (body) => ({ role: 'customer', body }), U = (body) => ({ role: 'agent', body });
test('the day comes from the customer, not from a wrong note', () => {
  assert.equal(settleDay('2027-01-13', [C('tomorrow like three to five'), U('I do have Thursday, January 7, from 1 to 3 or 3 to 5.'), C("three to five thursday's good"), U('What city?'), C('Wylie, 903 Kirbee Street')], WED), '2027-01-07');
  assert.equal(settleDay('2027-01-14', [C('didnt we say tomorrow, thursday?')], WED), '2027-01-07');
  assert.equal(settleDay('2027-01-09', [U('I have you down for Saturday, January 9'), C('wait did you say saturday? I said friday, friday ten to twelve')], WED), '2027-01-08');
  assert.equal(settleDay('2027-01-07', [C('No, I said Wednesday 3-5, not Thursday.')], WED), '2027-01-06');
  assert.equal(settleDay('2027-01-04', [C('today wont work tho, could do tues 10-12')], toMs('2027-01-04', 9)), '2027-01-05');
});
test('a day we offered counts when they take it, and a guess does not', () => {
  const offer = [C('can you come tuesday at 9'), U('That is not open. I have Thursday, January 7, 8 to 10 AM, or Friday, January 8, 8 to 10 AM.'), C('the first one')];
  assert.equal(settleDay('2027-01-07', offer, WED), '2027-01-07'); assert.equal(settleDay('2027-01-11', offer, WED), '');
  assert.equal(settleDay('2027-01-08', [C('my heat has been out since Monday'), U('What is your name?'), C('Al')], WED), '2027-01-08');
});
test('past days, mornings and dates read correctly', () => {
  assert.deepEqual(daysIn('it broke last tuesday', '2027-01-06'), []); assert.deepEqual(daysIn('en la mañana', '2027-01-06'), []);
  assert.equal(daysIn('mañana en la tarde', '2027-01-06')[0].day, '2027-01-07'); assert.equal(daysIn('Thursday the 14th', '2027-01-06')[0].day, '2027-01-14');
  assert.equal(daysIn('thursday 3-5', '2027-01-06')[0].day, '2027-01-07'); assert.equal(daysIn('thursday 3 to 5', '2027-01-06')[0].day, '2027-01-07'); assert.equal(daysIn('the sun room needs heat', '2027-01-06').length, 0);
  assert.equal(daysIn('el jueves', '2027-01-06')[0].day, '2027-01-07');
});
test('city corrections, missed visits and weekend fee questions', () => {
  assert.equal(cityFix('shain', 'no its Rowlett, not Wylie'), 'Rowlett'); assert.equal(cityFix('shain', "you still said Wylie. my mom's house is in Rowlett"), 'Rowlett'); assert.equal(cityFix('shain', '12 Dallas Street'), '');
  assert.ok(G.noShow('i took off work and sat here all morning and nobody showed up')); assert.ok(!G.noShow('my furnace never came on')); assert.ok(!G.noShow('the other company never showed up'));
  assert.ok(G.asksExtraFee('Is Saturday gonna cost me extra?')); assert.ok(G.asksExtraFee('is there an extra charge on saturday, yes or no? because')); assert.ok(!G.asksExtraFee('saturday works')); assert.ok(!G.asksExtraFee('can you come saturday?'));
});
