// npm ci --ignore-scripts --no-audit --no-fund && npm run build
// Build locally. Deployment never installs packages or runs npx.
import {buildSync} from 'esbuild';
import {createHash} from 'node:crypto';
import {readFileSync, readdirSync, writeFileSync} from 'node:fs';
import {dirname} from 'node:path';
import {fileURLToPath} from 'node:url';

process.chdir(dirname(fileURLToPath(import.meta.url)));
const artifact = 'rail.bundle.mjs';
const {metafile} = buildSync({
  absWorkingDir: process.cwd(), entryPoints: ['./node_modules/12306-mcp/build/index.js'], outfile: artifact,
  platform: 'node', format: 'esm', target: 'node22', bundle: true,
  minify: true, legalComments: 'eof', metafile: true,
  banner: {js: 'import {createRequire} from "node:module"; const require=createRequire(import.meta.url);'},
});
const dirs = new Set(Object.keys(metafile.outputs[artifact].inputs).map(path =>
  path.match(/^(.*node_modules\/(?:@[^/]+\/)?[^/]+)/)?.[1]).filter(Boolean));
const notices = [];
for (const dir of [...dirs].sort()) {
  const pkg = JSON.parse(readFileSync(dir + '/package.json', 'utf8'));
  const files = readdirSync(dir).filter(file => /^(LICEN[SC]E|COPYING|NOTICE)([.-]|$)/i.test(file));
  const licenseText = files.map(file => readFileSync(dir + '/' + file, 'utf8').trim());
  if (!files.length) {
    const readme = readFileSync(dir + '/README.md', 'utf8');
    const license = readme.match(/\(The MIT License\)[\s\S]+?USE OR OTHER DEALINGS IN THE SOFTWARE\./);
    if (!license) throw new Error('Review missing license: ' + pkg.name);
    licenseText.push(license[0].replaceAll('&lt;', '<').replaceAll('&gt;', '>'));
  }
  notices.push(pkg.name + ' ' + pkg.version + ' (' + pkg.license + ')',
    'https://www.npmjs.com/package/' + pkg.name + '/v/' + pkg.version,
    ...licenseText, '');
}
writeFileSync('THIRD_PARTY_NOTICES.txt', notices.join('\n'));
console.log(artifact, createHash('sha256').update(readFileSync(artifact)).digest('hex'));
