// Race file reader and race state. No DOM here, so Node can test it.
// Everything on screen is a pure function of race time: a jump and a play-through
// to the same moment always give the same result.

export function parseRace(buffer) {
  const magic = String.fromCharCode(...new Uint8Array(buffer, 0, 4));
  if (magic !== 'F1R1') throw new Error('Not a race file');
  const headLength = new DataView(buffer).getUint32(4, true);
  const race = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 8, headLength)));
  const n = race.samples;
  let at = 8 + headLength;
  const take = (Type) => { const a = new Type(buffer.slice(at, at + n * Type.BYTES_PER_ELEMENT)); at += a.byteLength; return a; };
  for (const d of race.drivers) {
    d.x = take(Int16Array); d.y = take(Int16Array); d.frac = take(Int16Array);
    d.speed = take(Uint16Array); d.throttle = take(Uint8Array); d.gearBrake = take(Uint8Array);
  }
  return race;
}

const FRAC = 20000;
const inside = (periods, t) => periods.some(([a, b]) => t >= a && t < b);
const last = (a) => a[a.length - 1];

// Index of the last entry <= t (entries ascending), or -1.
export function lastAtOrBefore(list, t, get = (v) => v) {
  let lo = -1, hi = list.length - 1;
  while (lo < hi) { const m = (lo + hi + 1) >> 1; if (get(list[m]) <= t) lo = m; else hi = m - 1; }
  return lo;
}

// Laps completed plus the share of the current lap, exact at each line crossing.
export function progress(race, d, t) {
  const done = lastAtOrBefore(d.cross, t);
  if (done < 0) return d.frac[0] / FRAC;
  if (d.finished && done === d.cross.length - 1) return done;
  const i = Math.max(0, Math.min(race.samples - 1, Math.floor(t * race.hz + 1e-9)));
  const j = Math.min(race.samples - 1, i + 1);
  let t0 = i / race.hz, p0 = d.frac[i] / FRAC, t1 = j / race.hz, p1 = d.frac[j] / FRAC;
  if (d.cross[done] > t0) { t0 = d.cross[done]; p0 = 0; }
  if (d.cross[done + 1] <= t1) { t1 = d.cross[done + 1]; p1 = 1; }
  return done + (t1 > t0 ? p0 + (p1 - p0) * (t - t0) / (t1 - t0) : p0);
}

// When a car reached a given progress; null if before the start or not reached.
export function timeAtProgress(race, d, p, limit) {
  const lap = Math.floor(p);
  if (lap < 0 || lap >= d.cross.length) return null;
  if (p === lap) return d.cross[lap];
  let lo = d.cross[lap], hi = Math.min(limit, d.cross[lap + 1] ?? limit);
  if (lap === 0 && progress(race, d, 0) > p) return null;
  for (let i = 0; i < 24; i++) { const m = (lo + hi) / 2; if (progress(race, d, m) < p) lo = m; else hi = m; }
  return hi;
}

export function trackStatus(race, t) {
  return race.status[Math.max(0, lastAtOrBefore(race.status, t, (s) => s[0]))][1];
}

export function raceState(race, time) {
  const t = Math.max(0, Math.min(race.end, time));
  const over = t >= race.end;
  const cars = race.drivers.map((d, index) => {
    const finished = d.finished && t >= last(d.cross);
    const retired = d.retired !== null && t >= d.retired;
    const p = progress(race, d, retired ? d.retired : t);
    return {
      index, d, progress: p, finished, retired,
      laps: Math.max(0, lastAtOrBefore(d.cross, t)),
      inPit: !retired && !finished && inside(d.pits, t),
      faded: inside(d.gaps, t),
      tyre: d.tyres[Math.max(0, lastAtOrBefore(d.tyres, t, (s) => s[0]))]?.[1] ?? '?',
    };
  });
  cars.sort((a, b) => {
    if (over) return b.laps - a.laps || a.retired - b.retired || last(a.d.cross) - last(b.d.cross) || a.index - b.index;
    return a.retired - b.retired || b.progress - a.progress
      || (a.d.cross[a.laps] ?? 0) - (b.d.cross[b.laps] ?? 0) || a.index - b.index;
  });
  const leader = cars[0];
  cars.forEach((c, i) => {
    c.position = i + 1;
    c.gap = null; c.lapsDown = 0;
    if (!i || c.retired) return;
    c.lapsDown = leader.finished && c.finished ? leader.laps - c.laps : Math.floor(leader.progress - c.progress + 1e-9);
    if (c.lapsDown > 0) return;
    const reached = timeAtProgress(race, leader.d, c.progress, t);
    if (reached !== null) c.gap = Math.max(0, (c.finished ? last(c.d.cross) : t) - reached);
  });
  return { t, cars, lap: Math.min(race.laps, leader.laps + 1), status: trackStatus(race, t) };
}

// Map position in metres, interpolated between samples.
export function carPosition(race, d, t) {
  const f = Math.max(0, Math.min(race.samples - 1, t * race.hz));
  const i = Math.floor(f), j = Math.min(race.samples - 1, i + 1), u = f - i;
  return [(d.x[i] + (d.x[j] - d.x[i]) * u) * race.scale, (d.y[i] + (d.y[j] - d.y[i]) * u) * race.scale];
}

export function telemetry(race, d, t) {
  const i = Math.max(0, Math.min(race.samples - 1, Math.round(t * race.hz)));
  return { speed: d.speed[i], throttle: d.throttle[i], gear: d.gearBrake[i] & 15, brake: d.gearBrake[i] > 15 };
}

// The moment the leader starts a lap.
export function lapStart(race, lap) {
  const k = Math.max(1, Math.min(race.laps, lap)) - 1;
  return Math.min(...race.drivers.filter((d) => d.cross.length > k).map((d) => d.cross[k]));
}

// "h:mm:ss" or "m:ss" is a race time; a whole number is a lap. Returns seconds or null.
export function parseJump(race, text) {
  const s = text.trim();
  if (/^\d{1,3}$/.test(s)) return lapStart(race, +s);
  const m = s.match(/^(?:(\d{1,2}):)?(\d{1,3}):([0-5]\d)$/);
  if (!m || (m[1] !== undefined && +m[2] > 59)) return null;
  return Math.min(race.end, (+m[1] || 0) * 3600 + +m[2] * 60 + +m[3]);
}

export function formatTime(t) {
  const s = Math.floor(t + 1e-6), two = (v) => String(v).padStart(2, '0');
  return `${Math.floor(s / 3600)}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}`;
}

// Playback clock: race time is derived from an anchor, so it cannot drift.
export class Clock {
  constructor(end) { this.end = end; this.speed = 1; this.playing = false; this.base = 0; this.anchor = 0; }
  now(wall) { return this.playing ? Math.min(this.end, this.base + (wall - this.anchor) * this.speed / 1000) : this.base; }
  set(wall, change) { this.base = this.now(wall); this.anchor = wall; Object.assign(this, change); this.base = Math.max(0, Math.min(this.end, this.base)); }
}
