// Production builds use explicitly supplied public config, never local dotenv files.
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const {execFileSync} = require('child_process');
const root = path.resolve(__dirname, '..');
process.chdir(root);
const expectedNode = require('../package.json').engines.node;
if (process.versions.node !== expectedNode) throw new Error(`Build requires Node ${expectedNode}`);
const raw = (process.env.REACT_APP_BACKEND_URL || '').trim().replace(/\/+$/, '');
let backend;
try { backend = new URL(raw); } catch { throw new Error('REACT_APP_BACKEND_URL must be an explicit HTTPS backend origin'); }
if (backend.protocol !== 'https:' || backend.username || backend.password || backend.search || backend.hash || backend.pathname !== '/') {
  throw new Error('REACT_APP_BACKEND_URL must be an explicit HTTPS backend origin');
}
process.env.REACT_APP_BACKEND_URL = backend.origin;
for (const key of Object.keys(process.env)) {
  if (/^REACT_APP_/i.test(key) && key !== 'REACT_APP_BACKEND_URL') delete process.env[key];
}
process.env.NODE_ENV = 'production';
delete process.env.BUILD_PATH;
process.env.PUBLIC_URL = '';
process.env.ENABLE_HEALTH_CHECK = 'false';
process.env.GENERATE_SOURCEMAP = 'false';
process.env.INLINE_RUNTIME_CHUNK = 'false';
process.env.REACT_APP_CSP = [
  "default-src 'self'", "script-src 'self'", `connect-src 'self' ${backend.origin}`,
  "img-src 'self' data: blob:", `media-src 'self' blob: ${backend.origin}`,
  "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
  "font-src 'self' https://fonts.gstatic.com", "object-src 'none'", "base-uri 'none'",
  "form-action 'self'", "upgrade-insecure-requests",
].join('; ');
// CRA may have its own nested dotenv; block file loading in every installed copy.
const Module = require('module');
const originalLoad = Module._load;
Module._load = function(request, parent, isMain) {
  const result = originalLoad.apply(this, arguments);
  if (request === 'dotenv') return {...result, config: () => ({parsed: {}})};
  return result;
};
const sourceHash = crypto.createHash('sha256');
function hashFile(relative) {
  const bytes = fs.readFileSync(path.join(root, relative));
  sourceHash.update(relative.replaceAll(path.sep, '/') + '\0' + bytes.length + '\0');
  sourceHash.update(bytes);
}
function walk(relative) {
  for (const entry of fs.readdirSync(path.join(root, relative), {withFileTypes: true}).sort((a,b)=>a.name.localeCompare(b.name,'en'))) {
    if (/^\.env(?:\.|$)|\.env$/i.test(entry.name)) continue;
    const file = path.join(relative, entry.name);
    if (entry.isDirectory()) walk(file); else if (entry.isFile()) hashFile(file);
  }
}
for (const directory of ['src', 'public']) walk(directory);
for (const file of ['package.json','package-lock.json','.npmrc','.node-version','craco.config.js','tailwind.config.js','postcss.config.js','jsconfig.json','scripts/build-production.cjs']) {
  if (fs.existsSync(path.join(root,file))) hashFile(file);
}
let commit = null, dirty = true;
try {
  commit = execFileSync('git', ['rev-parse','HEAD'], {cwd: root, encoding:'utf8',stdio:['ignore','pipe','ignore']}).trim();
  dirty = !!execFileSync('git', ['status','--porcelain'], {cwd:root,encoding:'utf8',stdio:['ignore','pipe','ignore']}).trim();
} catch {}
if (!commit && /^[a-f0-9]{40,64}$/.test(process.env.XRAS_SOURCE_COMMIT || process.env.RENDER_GIT_COMMIT || '')) {
  commit = process.env.XRAS_SOURCE_COMMIT || process.env.RENDER_GIT_COMMIT;
  dirty = process.env.XRAS_SOURCE_DIRTY !== 'false';
}
const metadata = {appVersion: require('../package.json').version, gitCommit: commit, dirty,
  sourceSha256: sourceHash.digest('hex'), backendOrigin: backend.origin,
  builtAt: new Date().toISOString(), node: process.versions.node};
process.on('exit', code => {
  if (code === 0) fs.writeFileSync(path.join(root,'build','build-meta.json'), JSON.stringify(metadata,null,2)+'\n');
});
require('@craco/craco/dist/scripts/build.js');
