const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const storage = new Map();
let sequence = 0;
const environment = {
  localStorage: { getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value) },
  crypto: { randomUUID: () => `request-${++sequence}` },
};
const source = fs.readFileSync(path.join(__dirname, '../src/lib/broadcastRequests.js'), 'utf8').replaceAll('export function', 'function');
const load = () => vm.runInNewContext(source + '\n({ broadcastScope, pendingBroadcast, confirmBroadcast })', environment);
let client = load();
const user = { id: 'manager', role: 'manager', customer_id: 'a' };
const announcement = { id: 'ann', customer_id: 'a' };
const scope = client.broadcastScope('https://synthetic.invalid/api', user, announcement);
const first = client.pendingBroadcast(scope);
client = load(); // Reload/new module, no in-memory request reference.
assert.equal(client.pendingBroadcast(scope), first);
assert.equal(client.pendingBroadcast(scope), first); // Repeated timeout/retry.
const foreign = client.broadcastScope('https://synthetic.invalid/api', { ...user, id: 'other' }, { ...announcement, customer_id: 'b' });
assert.notEqual(client.pendingBroadcast(foreign), first);
client.confirmBroadcast(scope, first);
assert.notEqual(client.pendingBroadcast(scope), first); // Explicit next publish after acknowledgement.
storage.set(scope, 'invalid');
assert.throws(() => client.pendingBroadcast(scope)); // Never replace an ambiguous saved request.
environment.localStorage.setItem = () => { throw new Error('Storage unavailable'); };
assert.throws(() => client.pendingBroadcast('fresh-scope'));
console.log('PASS publication identity: reload, timeouts, tenant/actor scope, deliberate new request, storage failure');
