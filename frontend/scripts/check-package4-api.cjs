// Run the actual helper with a synthetic axios adapter; no dotenv or network.
const assert = require('assert/strict');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const client = { interceptors: {request: {use() {}}, response: {use() {}}} };
const source = fs.readFileSync(path.join(__dirname, '../src/lib/api.js'), 'utf8')
  .replace('import axios from "axios";', '').replaceAll('export ', '') + '\nthis.getList = getList;';
const context = {axios: {create: () => client}, process: {env: {NODE_ENV: 'test'}}, URL};
vm.createContext(context); vm.runInContext(source, context);
async function main() {
  const calls = [];
  client.get = async (url, config) => {
    calls.push(config.params);
    const offset = config.params.offset;
    return {data: Array.from({length: offset ? 1 : 500}, (_, i) => ({id: i + offset, customer_id: 'own'})),
      headers: {'x-has-more': offset ? 'false' : 'true', 'x-next-offset': offset ? '' : '500'}};
  };
  const result = await context.getList('/devices', {params: {customer_id: 'own'}});
  assert.equal(result.data.length, 501); assert.equal(calls.length, 2);
  assert.equal(result.data[500].id, 500);
  assert.equal(calls[1].offset, 500); assert.equal(calls[0].customer_id, 'own'); assert.equal(calls[0].limit, 500);
  client.get = async () => ({data: [{id: 'legacy'}], headers: {}});
  assert.equal((await context.getList('/devices')).data[0].id, 'legacy');
  client.get = async () => ({data: {}, headers: {}});
  await assert.rejects(context.getList('/devices'), /yanıtı geçersiz/);
  client.get = async () => ({data: [], headers: {'x-has-more': 'true', 'x-next-offset': '500'}});
  await assert.rejects(context.getList('/devices'), /ilerleyemedi/);
  client.get = async () => ({data: [{}], headers: {'x-has-more': 'true', 'x-next-offset': '0'}});
  await assert.rejects(context.getList('/devices'), /ilerleyemedi/);
  let count = 0;
  client.get = async (_, config) => { count++; return {data: [{}], headers: {'x-has-more': 'true', 'x-next-offset': String(config.params.offset + 1)}}; };
  await assert.rejects(context.getList('/devices'), /Eksik liste gösterilmedi/);
  assert.equal(count, 100);
  console.log('PASS package4 pagination: 12 assertions, legacy compatibility, bounded requests, tenant params, invalid paging');
}
main().catch(error => {console.error(error); process.exitCode = 1;});
