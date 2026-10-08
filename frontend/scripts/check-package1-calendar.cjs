const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const babel = require('@babel/core');
const source = fs.readFileSync(path.join(__dirname, '../src/lib/scheduling.js'), 'utf8');
const code = babel.transformSync(source, {babelrc: false, configFile: false,
  plugins: [require.resolve('@babel/plugin-transform-modules-commonjs')]}).code;
const moduleUnderTest = {exports: {}};
new Function('module', 'exports', code)(moduleUnderTest, moduleUnderTest.exports);
const {dateKey, occursOn, minutes, validTiming} = moduleUnderTest.exports;
const date = new Date(2026, 9, 7);
const cases = [
  () => assert.equal(dateKey(date), '2026-10-07'),
  () => assert.equal(occursOn({active: true, date: '2026-10-07'}, date), true),
  () => assert.equal(occursOn({active: true, date: '2026-10-08'}, date), false),
  () => assert.equal(occursOn({active: true, days: ['Çar']}, date), true),
  () => assert.equal(occursOn({active: true, days: ['Pzt']}, date), false),
  () => assert.equal(occursOn({active: false}, date), false),
  () => assert.equal(occursOn({active: true, days: []}, date), true),
  () => assert.equal(occursOn({active: true, date: '2026-10-07', days: ['Pzt']}, date), false),
  () => assert.equal(occursOn({active: true}, undefined), false),
  () => assert.equal(minutes('08:15'), 495),
  () => assert.equal(minutes('23:59'), 1439),
  () => assert.equal(minutes('99:99'), null),
  () => assert.equal(validTiming({start_time: '08:15', end_time: '09:45'}), true),
  () => assert.equal(validTiming({start_time: '08:15', end_time: '08:15'}), false),
  () => assert.equal(validTiming({start_time: '23:00', end_time: '01:00'}), false),
  () => assert.equal(validTiming({start_time: '00:00', end_time: ''}), true),
];
cases.forEach(test => test());
console.log(`PASS calendar/timing: ${cases.length} assertions; FAIL 0`);
