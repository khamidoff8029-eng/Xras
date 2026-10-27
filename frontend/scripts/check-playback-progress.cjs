const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const source = fs.readFileSync(__dirname+'/../src/lib/playbackProgress.js','utf8').replaceAll('export function','function');
const context = {Date, Number, Math, String};vm.createContext(context);vm.runInContext(source,context);
const {formatPlaybackTime:format,projectPlayback:project} = context;
const time='2026-10-26T10:00:00Z';
const sample={track_id:'track',position_ms:5075000,duration_ms:13200000,state:'playing',received_at:time};
assert.equal(format(5075000),'01:24:35');assert.equal(format(13200000),'03:40:00');
assert.equal(project(sample,time,1000,2000,true,'track').position,5076000);
assert.equal(project({...sample,state:'paused'},time,1000,9000,true,'track').position,5075000);
assert.equal(project(sample,time,1000,61000,true,'track').position,5082000);
assert.equal(project(sample,time,1000,61000,true,'track').stale,true);
assert.equal(project(sample,time,1000,2000,false,'track').stale,true);
assert.equal(project(sample,time,1000,2000,true,'other').known,false);
assert.equal(project({...sample,position_ms:-1},time,0,0,true,'track').known,false);
assert.equal(project({...sample,position_ms:13200000},time,0,9000,true,'track').position,13200000);
// Reconnect uses a fresh actual sample and an independent browser monotonic clock.
assert.equal(project({...sample,position_ms:8000,received_at:time},time,90000,91000,true,'track').position,9000);
console.log('PASS measured playback: long durations, pause, resume, stale bound, reconnect, track isolation');
