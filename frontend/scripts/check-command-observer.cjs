// Deterministic request/clock tests. No network, users or production URLs.
const assert = require('assert/strict');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const source = fs.readFileSync(path.join(__dirname, '../src/lib/musicCommandObserver.js'), 'utf8')
  .replace('import { api } from "./api";', '').replace('export function', 'function') + '\nthis.watch = watchMusicCommand;';
let now = 0, token = 'synthetic', calls = [], pending = [], timers = [], visibility;
const document = { hidden: false, addEventListener(_, fn) { visibility = fn; }, removeEventListener() { visibility = null; } };
const context = { document, AbortController, Date: { now: () => now, parse: Date.parse },
  sessionStorage: { getItem: () => JSON.stringify({token}) },
  setTimeout(fn, ms) { const t = {fn, at: now + ms}; timers.push(t); return t; },
  clearTimeout(timer) { timers = timers.filter(t => t !== timer); },
  api: { post(url, body, config) { calls.push({url, body, config}); return new Promise((resolve, reject) => pending.push({resolve, reject})); } } };
vm.createContext(context); vm.runInContext(source, context);
const watch = (id, updates, errors) => context.watch({deviceId:id, command:{id:'command-'+id, expires_at:'2099-01-01T00:00:00Z'}, token,
  onUpdate: row => updates.push(row), onError: error => errors.push(error)});
const flush = async () => { for (let i = 0; i < 6; i++) await Promise.resolve(); };
async function tick(ms) { now += ms; const due = timers.filter(t => t.at <= now); timers = timers.filter(t => t.at > now); due.forEach(t => t.fn()); await flush(); }
const row = (id, status='applied') => ({id, activated:true, status:'online', music_command:{id:'command-'+id,status}});
async function main() {
  const updates=[], errors=[];
  const a=watch('a',updates,errors), b=watch('b',updates,errors);
  await tick(1000); assert.equal(calls.length,1); assert.equal(JSON.stringify(calls[0].body.device_ids),'["a","b"]');
  await tick(2000); assert.equal(calls.length,1,'single in-flight status read');
  pending.shift().resolve({data:[row('a'),row('b','failed')]}); await flush();
  assert.equal(updates.length,2); await tick(5000); assert.equal(calls.length,1,'terminal ACK stops fast polling');
  a(); b();
  const c=watch('c',updates,errors); await tick(1000); const late=pending.shift(); c();
  assert(calls.at(-1).config.signal.aborted,'unmount cancels in-flight read');
  late.resolve({data:[row('c')]}); await flush(); assert.equal(updates.length,2,'late response cannot update unmounted control');
  const d=watch('d',updates,errors); document.hidden=true; visibility(); await tick(5000); const before=calls.length;
  document.hidden=false; visibility(); await tick(0); assert.equal(calls.length,before+1);
  token='another-session'; pending.shift().resolve({data:[row('d')]}); await flush(); assert.equal(updates.length,2,'old session data is discarded'); d();
  watch('expired',updates,errors); await tick(61000); assert(errors.some(e=>e.includes('Süre doldu'))); const count=calls.length;
  await tick(1000); assert.equal(calls.length,count,'expiry stops polling');
  watch('offline',updates,errors); await tick(1000); pending.shift().resolve({data:[{...row('offline'),status:'offline'}]}); await flush();
  assert.equal(updates.length,2,'offline is never reported as applied');
  const hooks={}; let reads=0;
  const client={get:async()=>{reads++;return {data:[{id:'customer'}],headers:{}};},interceptors:{request:{use(){}},response:{use(ok){hooks.ok=ok;}}}};
  const apiSource=fs.readFileSync(path.join(__dirname,'../src/lib/api.js'),'utf8').replace('import axios from "axios";','').replaceAll('export ','')+'\nthis.getList=getList;';
  const apiContext={axios:{create:()=>client},URL,Date,process:{env:{NODE_ENV:'test'}},sessionStorage:{getItem:()=>JSON.stringify({token})},window:{location:{pathname:'/giris'}}};
  vm.createContext(apiContext);vm.runInContext(apiSource,apiContext);
  await apiContext.getList('/customers');hooks.ok({config:{method:'post',url:'/operations/device-telemetry'}});
  await apiContext.getList('/customers');assert.equal(reads,1,'read-only ACK polling does not evict customer cache');
  hooks.ok({config:{method:'post',url:'/devices/a/music'}});await apiContext.getList('/customers');assert.equal(reads,2,'business writes still invalidate');
  token='next-session';await apiContext.getList('/customers');assert.equal(reads,3,'tenant/session caches stay isolated');
  console.log('PASS command observer: batching, single flight, stop, late/session/hidden/offline/expiry, cache isolation');
}
main().catch(e=>{console.error(e);process.exitCode=1;});
