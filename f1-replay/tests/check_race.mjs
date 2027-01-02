// Checks a race file against the spec's order rules. Usage: node check_race.mjs file.f1r
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import { parseRace, raceState, carPosition, lapStart, parseJump, formatTime, Clock } from '../static/replay.js';

const raw = gunzipSync(readFileSync(process.argv[2]));
const race = parseRace(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.length));
let failed = 0;
const check = (name, ok, detail = '') => { console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${ok ? '' : '  ' + detail}`); if (!ok) failed++; };
const code = (n) => race.drivers.find((d) => d.number === n).code;

// Order at the end of every lap, compared with FastF1's own lap positions.
const bad = [];
for (let lap = 1; lap <= race.laps; lap++) {
  const expected = Object.entries(race.lapPositions).flatMap(([n, ps]) => ps.filter(([l]) => l === lap).map(([, p]) => [n, p]))
    .sort((a, b) => a[1] - b[1]).map(([n]) => n);
  expected.forEach((n, i) => {
    const d = race.drivers.find((x) => x.number === n);
    const shown = raceState(race, d.cross[lap]).cars.filter((c) => !c.retired).map((c) => c.d.number);
    const at = shown.indexOf(n);
    if (at < 0) return;
    for (const m of expected.slice(0, i)) { const j = shown.indexOf(m); if (j > at) bad.push(`lap ${lap}: ${code(m)} should be ahead of ${code(n)}`); }
    for (const m of expected.slice(i + 1)) { const j = shown.indexOf(m); if (j >= 0 && j < at) bad.push(`lap ${lap}: ${code(n)} should be ahead of ${code(m)}`); }
  });
}
check('order at the end of every lap matches the lap data', !bad.length, `${bad.length} mismatches: ${bad.slice(0, 5).join('; ')}`);

const final = raceState(race, race.end).cars.map((c) => c.d);
const lastLap = (d) => race.lapPositions[d.number].at(-1) ?? [0, 99];
const recorded = [...race.drivers].sort((a, b) => lastLap(b)[0] - lastLap(a)[0] || lastLap(a)[1] - lastLap(b)[1]);
check('final order matches the recorded finish', final.every((d, i) => d === recorded[i]),
  `shown ${final.map((d) => d.code)} / recorded ${recorded.map((d) => d.code)}`);

const t = race.end * 0.37, snap = (s) => JSON.stringify(s.cars.map((c) => [c.index, c.progress, c.gap, c.tyre, carPosition(race, c.d, s.t)]));
const direct = snap(raceState(race, t));
for (let u = 0; u < t; u += 7) raceState(race, u);
check('a jump shows the same state as playing through', snap(raceState(race, t)) === direct);

const clock = new Clock(race.end);
clock.set(0, { playing: true, speed: 10 });
let gone = 0; for (let w = 0; w <= 60000; w += 16.7) gone = clock.now(w);
check('10x for 60 s moves the clock 10 minutes', Math.abs(gone - 600) < 1, String(gone));
clock.set(60000, { speed: 60 });
check('a speed change keeps the position', Math.abs(clock.now(60000) - 600) < 0.01);

check('lap jump goes to the leader starting that lap', parseJump(race, '5') === lapStart(race, 5) && raceState(race, lapStart(race, 5)).lap === 5);
check('out-of-range jumps clamp', parseJump(race, '9:00:00') === race.end && parseJump(race, '999') === lapStart(race, race.laps) && parseJump(race, '0') === 0);
check('bad jump text is refused', parseJump(race, 'abc') === null && parseJump(race, '1:75:00') === null);

const from = performance.now(); let frames = 0;
for (let u = 0; u < race.end; u += race.end / 2000) { raceState(race, u); frames++; }
const ms = (performance.now() - from) / frames;
check('state is worked out in under 5 ms', ms < 5, `${ms.toFixed(2)} ms`);
console.log(`${race.name}: ${race.drivers.length} cars, ${race.laps} laps, ${formatTime(race.end)}, ${(raw.length / 1e6).toFixed(1)} MB (${ms.toFixed(2)} ms a state)`);
process.exit(failed ? 1 : 0);
