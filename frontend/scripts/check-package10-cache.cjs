// Synthetic adapter only: no credentials, network, backend startup or database.
const assert = require('assert/strict');
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const hooks = {};
let session = 'synthetic-admin-session';
let pretty = false;
let now = 1000;
const client = {interceptors: {
  request: {use(fn) {hooks.request = fn;}},
  response: {use(ok, fail) {hooks.ok = ok; hooks.fail = fail;}},
}};
const source = fs.readFileSync(path.join(__dirname, '../src/lib/api.js'), 'utf8')
  .replace('import axios from "axios";', '').replaceAll('export ', '')
  + '\nthis.getList = getList; this.clearListCache = clearListCache;';
const context = {axios: {create: () => client}, process: {env: {NODE_ENV: 'test'}}, URL,
  Date: {now: () => now}, localStorage: {getItem: () => session ? JSON.stringify({token: session, user: {id: 'synthetic', role: 'xras'}}, null, pretty ? 2 : 0) : null, removeItem: () => {session = '';}},
  window: {location: {pathname: '/giris'}}};
vm.createContext(context); vm.runInContext(source, context);
let calls = 0;
const response = () => ({data: [{id: 'customer', active: true}], headers: {}});
const adapter = async () => {calls++; return response();};
async function main() {
  client.get = adapter;
  const [a, b] = await Promise.all([context.getList('/customers'), context.getList('/customers')]);
  assert.equal(calls, 1, 'concurrent requests share one fetch');
  a.data[0].active = false;
  assert.equal(b.data[0].active, true, 'consumers cannot mutate shared rows');
  assert.equal((await context.getList('/customers')).data[0].active, true);
  assert.equal(calls, 1, 'navigation reuses customer list');
  pretty = true;
  await context.getList('/customers');
  assert.equal(calls, 1, 'equivalent session serialization preserves cache');
  now += 30001;
  await context.getList('/customers'); assert.equal(calls, 2, 'expired cache reloads');
  hooks.ok({config: {method: 'patch'}});
  await context.getList('/customers'); assert.equal(calls, 3, 'writes invalidate counts and names');
  session = 'synthetic-manager-session';
  await context.getList('/customers'); assert.equal(calls, 4, 'sessions never share cache');
  await context.getList('/branches'); await context.getList('/branches');
  assert.equal(calls, 6, 'non-customer results are not cached');
  await context.getList('/customers', {params: {customer_id: 'own'}});
  assert.equal(calls, 7, 'filtered reads bypass default cache');
  context.clearListCache();
  let release;
  client.get = () => new Promise(resolve => {release = resolve;});
  const old = context.getList('/customers');
  session = 'synthetic-next-session'; release(response());
  await assert.rejects(old, /Oturum değişti/);
  client.get = async () => {throw new Error('synthetic failure');};
  await assert.rejects(context.getList('/customers'), /synthetic failure/);
  client.get = adapter;
  await context.getList('/customers'); assert.equal(calls, 8, 'failed requests can retry');
  const failure = new Error('unauthorized'); failure.response = {status: 401};
  await assert.rejects(hooks.fail(failure));
  await context.getList('/customers'); assert.equal(calls, 9, '401 clears cache');
  context.clearListCache();
  client.get = async (_, config) => ({data: [{id: config.params.offset}], headers: {
    'x-has-more': config.params.offset ? 'false' : 'true', 'x-next-offset': '500'}});
  assert.equal((await context.getList('/customers')).data.length, 2, 'cache stores complete pagination');
  console.log('PASS Package 10 cache: deduplication, expiry, mutations, session isolation, failures, 401, pagination');
}
main().catch(error => {console.error(error); process.exitCode = 1;});
