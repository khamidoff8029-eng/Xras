// Isolated test bundle from current source. Never loads dotenv or writes frontend/build.
const fs = require('fs');
const path = require('path');
const webpack = require('webpack');
const root = path.resolve(__dirname, '..');
const output = path.resolve(process.argv[2]);
if (!output.startsWith(path.resolve(require('os').tmpdir()) + path.sep)) {
  throw new Error('Test output must be under the OS temporary directory');
}
const loader = (name) => require.resolve(name);
webpack({
  mode: 'development', devtool: false, context: root,
  entry: path.join(root, 'src/index.js'), output: {path: output, filename: 'bundle.js'},
  resolve: {extensions: ['.js', '.jsx'], alias: {'@': path.join(root, 'src')},
    modules: [path.join(root, 'node_modules'), 'node_modules']},
  plugins: [new webpack.DefinePlugin({'process.env.REACT_APP_BACKEND_URL': JSON.stringify('')})],
  module: {rules: [
    {test: /\.[jt]sx?$/, include: path.join(root, 'src'), use: {
      loader: loader('babel-loader'), options: {babelrc: false, configFile: false,
        presets: [[loader('@babel/preset-react'), {runtime: 'automatic'}]]}}},
    {test: /\.css$/, use: [loader('style-loader'), loader('css-loader'), {
      loader: loader('postcss-loader'), options: {postcssOptions: {config: false,
        plugins: [require('tailwindcss')(path.join(root, 'tailwind.config.js')), require('autoprefixer')()]}}}]},
  ]},
}, (error, stats) => {
  if (error || stats.hasErrors()) {
    console.error(error ? error.message : stats.toString({all: false, errors: true}));
    process.exitCode = 1;
    return;
  }
  fs.writeFileSync(path.join(output, 'index.html'), '<!doctype html><html><head><meta charset="utf-8"></head><body><div id="root"></div><script src="/bundle.js"></script></body></html>');
  console.log('PASS isolated current-source webpack build (production artifact untouched)');
});
