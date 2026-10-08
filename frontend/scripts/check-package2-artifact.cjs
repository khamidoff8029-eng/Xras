const assert = require('assert');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const root = path.resolve(__dirname,'..');
const output = path.resolve(process.argv[2]);
const hash = crypto.createHash('sha256');
function hashFile(relative) {
  const bytes=fs.readFileSync(path.join(root,relative));
  hash.update(relative.replaceAll(path.sep,'/')+'\0'+bytes.length+'\0'); hash.update(bytes);
}
function walk(relative) {
  for (const entry of fs.readdirSync(path.join(root,relative),{withFileTypes:true}).sort((a,b)=>a.name.localeCompare(b.name,'en'))) {
    if (/^\.env(?:\.|$)|\.env$/i.test(entry.name)) continue;
    const name=path.join(relative,entry.name);
    if (entry.isDirectory()) walk(name); else if(entry.isFile()) hashFile(name);
  }
}
for (const directory of ['src','public']) walk(directory);
for (const file of ['package.json','package-lock.json','.npmrc','.node-version','craco.config.js','tailwind.config.js','postcss.config.js','jsconfig.json','scripts/build-production.cjs']) {
  if (fs.existsSync(path.join(root,file))) hashFile(file);
}
const meta=JSON.parse(fs.readFileSync(path.join(output,'build-meta.json'),'utf8'));
assert.equal(meta.sourceSha256,hash.digest('hex'),'Artifact does not identify current source');
assert(meta.dirty===true,'Working tree was dirty; commit alone cannot identify source');
const html=fs.readFileSync(path.join(output,'index.html'),'utf8');
assert(!/emergent-main|posthog|%REACT_APP_/i.test(html));
assert(html.includes("script-src 'self'"));
assert(html.includes("object-src 'none'"));
assert(!/<script[^>]*>[^<]+<\/script>/i.test(html));
let files=[];
function outputFiles(directory) {
  for(const entry of fs.readdirSync(directory,{withFileTypes:true})) {
    const file=path.join(directory,entry.name); if(entry.isDirectory())outputFiles(file);else files.push(file);
  }
}
outputFiles(output);
assert(!files.some(file=>file.endsWith('.map')));
assert.equal(files.filter(file=>/static[\\/]js[\\/]main\.[a-f0-9]+\.js$/.test(file)).length,1);
assert(!JSON.stringify(meta).includes(root));
console.log('PASS artifact: current source digest, dirty metadata, clean HTML, one main bundle, no source maps');
