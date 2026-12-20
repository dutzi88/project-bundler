// Nutzt zwei Pakete mit plattformspezifischen Binaerdateien wirklich (esbuild: .exe, rollup: .node)
// esbuild laedt ein fehlendes Binaerpaket am Offline-Schutz vorbei selbst nach: es muss aus dem Paket stammen
require.resolve(`@esbuild/${process.platform}-${process.arch}/package.json`);
const code = require('esbuild').transformSync('let x: number = 1', { loader: 'ts' }).code;
require('rollup/parseAst').parseAst('const a = 1');
console.log(`Binaerpakete ok: ${process.platform}-${process.arch} ${code.trim()}`);
