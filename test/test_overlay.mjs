// Node.js unit tests for extension/overlay.js (zero dependencies, v0.5.0 contract).
// Run with: node test/test_overlay.mjs
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { performance } from 'node:perf_hooks';

const require = createRequire(import.meta.url);
const tests = [];

function test(name, fn) {
  tests.push({ name, fn });
}

function textOf(cue) {
  if (!cue) return '';
  if (typeof cue.x === 'string') return cue.x;
  if (typeof cue.src === 'string') return cue.src;
  if (typeof cue.text === 'string') return cue.text;
  return '';
}

let overlay;
try {
  overlay = require('../extension/overlay.js');
} catch (err) {
  console.error('FAIL overlay.js failed to load:', err && err.stack ? err.stack : err);
  process.exit(1);
}

const H = overlay._helpers || {};

test('exports mount and all six helpers', () => {
  assert.equal(typeof overlay.mount, 'function', 'mount must be exported');
  assert.ok(H && typeof H === 'object', '_helpers must be exported');
  for (const name of ['findActiveCues', 'parseSrt', 'parseVtt', 'formatTime', 'toVtt', 'toSrt']) {
    assert.equal(typeof H[name], 'function', `_helpers.${name} must be a function`);
  }
});

test('parseSrt handles multiline, HTML tags, CRLF, comma and dot timestamps', () => {
  const srt = [
    '1',
    '00:00:01,000 --> 00:00:03,500',
    'Hello <i>world</i>',
    'Second line',
    '',
    '2',
    '00:00:04.000 --> 00:00:06.250',
    'Dot timestamp',
    ''
  ].join('\r\n');
  const cues = H.parseSrt(srt);
  assert.equal(cues.length, 2, `expected 2 cues, got ${cues.length}`);
  assert.equal(cues[0].s, 1);
  assert.equal(cues[0].e, 3.5);
  const first = textOf(cues[0]);
  assert.ok(/Hello/.test(first) && /world/.test(first), `missing text: ${JSON.stringify(first)}`);
  assert.ok(/Second line/.test(first), `multiline cue lost second line: ${JSON.stringify(first)}`);
  assert.ok(!/<i>|<\/i>/.test(first), `HTML tags not stripped: ${JSON.stringify(first)}`);
  assert.equal(cues[1].s, 4);
  assert.equal(cues[1].e, 6.25);
  assert.ok(/Dot timestamp/.test(textOf(cues[1])), 'dot timestamp cue text missing');
});

test('parseVtt handles BOM, WEBVTT header, NOTE/STYLE blocks, MM:SS and HH:MM:SS, settings', () => {
  const vtt = [
    '\uFEFFWEBVTT - demo',
    '',
    'NOTE this is a note',
    'with a second line',
    '',
    'STYLE',
    '::cue { color: red; }',
    '',
    'intro',
    '00:01.000 --> 00:03.500 align:start position:10%',
    'Hello <b>there</b>',
    '',
    '00:00:04.000 --> 00:00:06.250',
    'World',
    ''
  ].join('\n');
  const cues = H.parseVtt(vtt);
  assert.equal(cues.length, 2, `expected 2 cues, got ${cues.length}`);
  assert.equal(cues[0].s, 1);
  assert.equal(cues[0].e, 3.5);
  const first = textOf(cues[0]);
  assert.ok(/Hello/.test(first) && /there/.test(first), `missing first cue text: ${JSON.stringify(first)}`);
  assert.ok(!/<b>|<\/b>/.test(first), `HTML tags not stripped: ${JSON.stringify(first)}`);
  assert.equal(cues[1].s, 4);
  assert.equal(cues[1].e, 6.25);
  assert.ok(/World/.test(textOf(cues[1])), 'second cue text missing');
  const joined = cues.map(textOf).join(' | ');
  assert.ok(!/this is a note|::cue/.test(joined), `NOTE/STYLE block leaked into cues: ${joined}`);
});

test('findActiveCues respects start/end boundaries and gaps', () => {
  const a = { s: 10, e: 12, x: 'A' };
  const b = { s: 15, e: 17, x: 'B' };
  const cues = [a, b];

  assert.deepEqual(H.findActiveCues(cues, 9.99), [], 'before first cue');
  assert.deepEqual(H.findActiveCues(cues, 10), [a], 'exact start boundary is active');
  assert.deepEqual(H.findActiveCues(cues, 10.5), [a], 'inside cue A');
  assert.deepEqual(H.findActiveCues(cues, 12), [], 'exact end boundary is inactive');
  assert.deepEqual(H.findActiveCues(cues, 13), [], 'gap between cues');
  assert.deepEqual(H.findActiveCues(cues, 14.99), [], 'just before cue B');
  assert.deepEqual(H.findActiveCues(cues, 15), [b], 'exact start of cue B');
  assert.deepEqual(H.findActiveCues(cues, 16.5), [b], 'inside cue B');
  assert.deepEqual(H.findActiveCues(cues, 17), [], 'exact end of cue B');
  assert.deepEqual(H.findActiveCues(cues, 20), [], 'after last cue');
});

test('findActiveCues returns overlapping dual-speaker cues ordered by start, max 2', () => {
  const a = { s: 10, e: 15, x: 'Speaker A' };
  const b = { s: 12, e: 14, x: 'Speaker B' };
  const two = H.findActiveCues([a, b], 13);
  assert.equal(two.length, 2, `expected both overlapping cues, got ${two.length}`);
  assert.equal(two[0], a);
  assert.equal(two[1], b);

  // At b's exact start both are active, ordered by start time.
  const atStart = H.findActiveCues([a, b], 12);
  assert.deepEqual(atStart, [a, b]);

  // Three simultaneous lines must still cap at 2 and stay ordered by start.
  const c = { s: 11, e: 13.5, x: 'Speaker C' };
  const three = H.findActiveCues([a, c, b], 12.5);
  assert.equal(three.length, 2, `expected at most 2 cues, got ${three.length}`);
  assert.ok(three[0].s <= three[1].s, 'overlapping cues must be ordered by start time');
});

test('findActiveCues binary search stays accurate and fast on 2,000 cues', () => {
  const cues = [];
  for (let i = 0; i < 2000; i++) {
    cues.push({ s: i * 2, e: i * 2 + 1.5, x: `line ${i}` });
  }

  assert.deepEqual(H.findActiveCues(cues, -0.01), [], 'before first of large array');
  assert.deepEqual(H.findActiveCues(cues, 0), [cues[0]], 'exact start of first cue');
  assert.deepEqual(H.findActiveCues(cues, 1.5), [], 'exact end of first cue');
  assert.deepEqual(H.findActiveCues(cues, 1.75), [], 'gap in large array');

  for (let i = 0; i < 2000; i++) {
    const active = H.findActiveCues(cues, i * 2 + 0.25);
    assert.equal(active.length, 1, `cue ${i} should be active at its start window`);
    assert.equal(active[0], cues[i], `wrong cue returned for index ${i}`);
  }
  // Exact start/end boundaries across a sample of indices.
  for (const i of [1, 100, 500, 1000, 1999]) {
    assert.deepEqual(H.findActiveCues(cues, i * 2), [cues[i]], `exact start ${i}`);
    assert.deepEqual(H.findActiveCues(cues, i * 2 + 1.5), [], `exact end ${i}`);
  }
  assert.deepEqual(H.findActiveCues(cues, 4000), [], 'after last of large array');

  const started = performance.now();
  for (let q = 0; q < 20000; q++) {
    const t = (q * 0.7919) % 4000;
    H.findActiveCues(cues, t);
  }
  const elapsed = performance.now() - started;
  assert.ok(elapsed < 250, `20000 lookups on 2000 cues took ${elapsed.toFixed(1)}ms (expected binary search <250ms)`);
});

test('formatTime formats seconds and hours', () => {
  assert.equal(H.formatTime(0), '0:00');
  assert.equal(H.formatTime(65), '1:05');
  assert.equal(H.formatTime(3661), '1:01:01');
});

test('toVtt and toSrt round-trip monolingual cues', () => {
  const cues = [
    { s: 1.5, e: 3, x: 'Hello', src: 'Hello' },
    { s: 4, e: 5.25, x: 'Goodbye', src: 'Goodbye' }
  ];

  const vtt = H.toVtt(cues, false);
  assert.ok(/^WEBVTT/.test(vtt), 'VTT must start with WEBVTT');
  assert.ok(vtt.includes('00:00:01.500 --> 00:00:03.000'), 'VTT timestamp missing');
  assert.ok(vtt.includes('Hello') && vtt.includes('Goodbye'), 'VTT cue text missing');
  const vttParsed = H.parseVtt(vtt);
  assert.equal(vttParsed.length, 2);
  assert.equal(vttParsed[0].s, 1.5);
  assert.equal(vttParsed[0].e, 3);
  assert.ok(/Hello/.test(textOf(vttParsed[0])));
  assert.equal(vttParsed[1].s, 4);
  assert.equal(vttParsed[1].e, 5.25);
  assert.ok(/Goodbye/.test(textOf(vttParsed[1])));

  const srt = H.toSrt(cues, false);
  assert.ok(srt.includes('1\n00:00:01,500 --> 00:00:03,000') ||
    srt.replace(/\r\n/g, '\n').includes('1\n00:00:01,500 --> 00:00:03,000'), 'SRT sequence/timestamp missing');
  assert.ok(srt.replace(/\r\n/g, '\n').includes('2\n00:00:04,000 --> 00:00:05,250'), 'SRT second cue timestamp missing');
  assert.ok(srt.includes('Hello') && srt.includes('Goodbye'), 'SRT cue text missing');
  const srtParsed = H.parseSrt(srt);
  assert.equal(srtParsed.length, 2);
  assert.equal(srtParsed[0].s, 1.5);
  assert.equal(srtParsed[0].e, 3);
  assert.ok(/Hello/.test(textOf(srtParsed[0])));
  assert.equal(srtParsed[1].s, 4);
  assert.equal(srtParsed[1].e, 5.25);
  assert.ok(/Goodbye/.test(textOf(srtParsed[1])));
});

test('toVtt and toSrt emit bilingual source + translation lines', () => {
  const cues = [
    { s: 1.5, e: 3, x: 'Hello', src: 'Hello', t: 'Hallo', dst: 'Hallo' }
  ];

  const vtt = H.toVtt(cues, true);
  assert.ok(vtt.includes('00:00:01.500 --> 00:00:03.000'));
  const vttBody = vtt.replace(/\r\n/g, '\n');
  assert.ok(/Hello\s*\n\s*Hallo/.test(vttBody), `VTT bilingual lines missing/out of order:\n${vtt}`);
  assert.ok(vttBody.indexOf('Hello') < vttBody.indexOf('Hallo'), 'VTT source must precede translation');

  const srt = H.toSrt(cues, true).replace(/\r\n/g, '\n');
  assert.ok(srt.includes('00:00:01,500 --> 00:00:03,000'), 'SRT comma timestamp missing');
  assert.ok(/Hello\s*\n\s*Hallo/.test(srt), `SRT bilingual lines missing/out of order:\n${srt}`);
  assert.ok(srt.indexOf('Hello') < srt.indexOf('Hallo'), 'SRT source must precede translation');
});

let failures = 0;
for (const { name, fn } of tests) {
  try {
    fn();
    console.log('ok   ' + name);
  } catch (err) {
    failures += 1;
    console.log('FAIL ' + name + ' ' + (err && err.message ? err.message : String(err)));
  }
}
process.exit(failures ? 1 : 0);
