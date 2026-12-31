import { build } from 'esbuild';
import { readFileSync } from 'node:fs';
// The Google script is embedded in the page so the owner can copy it with the key filled in.
const gs = JSON.stringify(readFileSync('google/Code.gs', 'utf8')).replace(/</g, '\\u003c');
const page = { name: 'page', setup(b) { b.onLoad({ filter: /page\.html$/ }, (a) => ({ loader: 'text', contents: readFileSync(a.path, 'utf8').replace("/*GS*/''", () => gs) })); } };
await build({ entryPoints: ['src/worker.js'], bundle: true, format: 'esm', target: 'es2022', outfile: 'dist/worker.js', plugins: [page], charset: 'utf8' });
