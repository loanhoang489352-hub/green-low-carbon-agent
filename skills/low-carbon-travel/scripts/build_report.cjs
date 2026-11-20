#!/usr/bin/env node
'use strict';
// Offline: uses the same deterministic renderer served by the host app.
const fs = require('node:fs');
const path = require('node:path');
const {build} = require('../assets/report.js');
try {
    if (process.argv.length !== 4) throw new Error('usage: node build_report.cjs input.json output.html');
    const input = path.resolve(process.argv[2]), output = path.resolve(process.argv[3]);
    if (input === output) throw new Error('input and output must differ');
    if (fs.statSync(input).size > 16 * 1024 * 1024) throw new Error('input exceeds 16 MiB');
    const report = build(JSON.parse(fs.readFileSync(input, 'utf8').replace(/^\uFEFF/, '')));
    fs.writeFileSync(output, report.html, {encoding:'utf8',flag:'wx'});
    console.log(JSON.stringify({ok:true,version:report.version,bytes:Buffer.byteLength(report.html)}));
} catch (error) {
    console.error(JSON.stringify({ok:false,error:error.message}));process.exitCode=1;
}
