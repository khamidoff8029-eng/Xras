const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const babel = require('@babel/core');
const path = require('path');
const root = path.resolve(__dirname, '..');
const code = babel.transformSync(fs.readFileSync(path.join(root,'src/lib/api.js'),'utf8'), {
  configFile: false, babelrc: false, plugins: [require.resolve('@babel/plugin-transform-modules-commonjs')],
}).code;
function load(mode, url) {
  const context = {exports:{}, URL, process:{env:{NODE_ENV:mode,REACT_APP_BACKEND_URL:url}},
    require: () => ({create: config => ({config,interceptors:{request:{use(){}},response:{use(){}}}})})};
  vm.runInNewContext(code, context);
  return context.exports;
}
for (const url of [undefined,'','http://remote.invalid','https://user:synthetic@remote.invalid','https://remote.invalid/api','https://remote.invalid?query=1']) {
  assert.throws(()=>load('production',url));
}
assert.equal(load('development',undefined).API,'/api');
assert.equal(load('development','http://localhost:8000/').API,'http://localhost:8000/api');
assert.equal(load('production','https://backend.example.invalid/').API,'https://backend.example.invalid/api');
const html = fs.readFileSync(path.join(root,'public/index.html'),'utf8');
assert(!/<script\b/i.test(html));
assert(html.includes('%REACT_APP_CSP%'));
assert(!fs.existsSync(path.join(root,'yarn.lock')));
console.log('PASS frontend config/template: 12 assertions; FAIL 0');
