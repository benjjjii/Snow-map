import { parseRace, raceState, carPosition, telemetry, parseJump, formatTime, Clock } from '/replay.js';

const $ = (id) => document.getElementById(id);
const SPEEDS = [1, 2, 5, 10, 30, 60];
const STATUS = { green: 'Green flag', yellow: 'Yellow flag', sc: 'Safety car', vsc: 'Virtual safety car', red: 'Red flag' };
const TYRES = { S: 'Soft', M: 'Medium', H: 'Hard', I: 'Intermediate', W: 'Wet', SS: 'Supersoft', US: 'Ultrasoft', HS: 'Hypersoft', '?': 'Unknown' };

let race = null, clock = new Clock(0), selected = null, request = 0, view = null, rows = [], boardKey = '';
let speed = 1;
const canvas = $('map'), ctx = canvas.getContext('2d');

// ---- Choosing a race ----------------------------------------------------
async function getJSON(url, options) {
  const res = await fetch(url, options);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

function notice(text, percent = null) {
  $('notice').hidden = text === null;
  $('message').textContent = text ?? '';
  $('progress').hidden = percent === null;
  $('progress').value = percent ?? 0;
}

async function loadSeason() {
  const mine = ++request;
  unload();
  $('race').replaceChildren(new Option('Loading…', ''));
  notice('Loading the race calendar…');
  try {
    const { races, note } = await getJSON(`/api/seasons/${$('season').value}`);
    if (mine !== request) return;
    $('race').replaceChildren(new Option(races.length ? 'Choose a race' : 'No races', ''),
      ...races.map((r) => new Option(r.name + (r.ready ? ' (ready)' : ''), r.round)));
    notice(note ?? (races.length ? 'Choose a race to begin.' : 'No races have been run in this season yet.'));
  } catch {
    if (mine === request) notice('The race calendar could not be loaded. Is the server still running?');
  }
}

async function loadRace() {
  const mine = ++request;
  unload();
  if (!$('race').value) return notice('Choose a race to begin.');
  const base = `/api/races/${$('season').value}/${$('race').value}`;
  try {
    notice('Starting', 0);
    let job = await getJSON(`${base}/load`, { method: 'POST' });
    while (mine === request && job.state === 'loading') {
      notice(`${job.message}… A first load can take a few minutes.`, job.percent);
      await new Promise((r) => setTimeout(r, 400));
      job = await getJSON(`${base}/status`);
    }
    if (mine !== request) return;
    if (job.state !== 'ready') return notice(job.message || 'The race could not be loaded.');
    notice('Opening the replay…', 100);
    const res = await fetch(`${base}/file`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const loaded = parseRace(await res.arrayBuffer());
    if (mine === request) open(loaded);
  } catch {
    if (mine === request) notice('The race could not be opened. Is the server still running?');
  }
}

function enable(on) {
  for (const id of ['play', 'seek', 'jumpText', 'go']) $(id).disabled = !on;
  for (const b of $('speeds').children) b.disabled = !on;
}

function unload() {
  race = null; selected = null; clock = new Clock(0); rows = []; boardKey = '';
  enable(false);
  $('board').replaceChildren(); $('marks').replaceChildren();
  $('status').textContent = $('lap').textContent = $('clock').textContent = $('key').textContent = $('jumpError').textContent = '';
  $('detail').hidden = true; $('seek').value = 0;
  setPlayLabel();
}

function open(loaded) {
  race = loaded;
  clock = new Clock(race.end);
  clock.speed = speed;
  $('seek').max = race.end;
  rows = race.drivers.map((d, index) => {
    const tr = document.createElement('tr');
    tr.innerHTML = '<td></td><td><button type="button"><i></i><span></span></button></td><td class="num"></td><td class="num"></td>';
    tr.querySelector('i').style.background = d.colour;
    tr.querySelector('span').textContent = d.code;
    const button = tr.querySelector('button');
    button.title = [d.name, d.team].filter(Boolean).join(', ');
    button.onclick = () => select(index);
    return { tr, button, pos: tr.cells[0], gap: tr.cells[2], tyre: tr.cells[3] };
  });
  drawMarks();
  enable(true);
  notice(null);
  fitMap();
  $('play').focus();
}

function select(index) {
  selected = selected === index ? null : index;
  boardKey = '';
}

// ---- Timeline marks -----------------------------------------------------
function drawMarks() {
  const marks = [];
  const add = (cls, text, from, to, title) => {
    const s = document.createElement('span');
    s.className = cls; s.textContent = text; s.title = title;
    s.style.left = `${100 * from / race.end}%`;
    if (to !== null) s.style.width = `${100 * (to - from) / race.end}%`;
    marks.push(s);
  };
  race.status.forEach(([from, state], i) => {
    const label = { sc: 'SC', vsc: 'VSC', red: 'RED' }[state];
    if (label) add(state, label, from, race.status[i + 1]?.[0] ?? race.end, `${STATUS[state]} ${formatTime(from)}`);
  });
  for (const d of race.drivers) if (d.retired !== null) add('x', '×', d.retired, null, `${d.code} retired ${formatTime(d.retired)}`);
  $('marks').replaceChildren(...marks);
  $('key').textContent = (race.demo ? 'Made-up demo race. ' : '') + 'SC safety car · VSC virtual safety car · RED red flag · × retirement';
}

// ---- Map ----------------------------------------------------------------
function fitMap() {
  const w = canvas.clientWidth, h = canvas.clientHeight, ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(w * ratio); canvas.height = Math.round(h * ratio);
  if (!race || !w || !h) return;
  const xs = race.outline.map((p) => p[0]), ys = race.outline.map((p) => p[1]);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const pad = 44, k = Math.max(0.001, Math.min((w - 2 * pad) / (x1 - x0), (h - 2 * pad) / (y1 - y0)));
  const ox = w / 2 - k * (x0 + x1) / 2, oy = h / 2 + k * (y0 + y1) / 2;
  const project = (x, y) => [ox + k * x, oy - k * y];
  const track = new Path2D();
  for (const [x, y] of race.outline) track.lineTo(...project(x, y));
  track.closePath();
  const css = getComputedStyle(document.documentElement), colour = (n) => css.getPropertyValue(n).trim();
  const [a, b] = [project(...race.outline[0]), project(...race.outline[Math.min(3, race.outline.length - 1)])];
  const len = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1, nx = -(b[1] - a[1]) / len * 9, ny = (b[0] - a[0]) / len * 9;
  view = { w, h, ratio, project, track, line: [a[0] - nx, a[1] - ny, a[0] + nx, a[1] + ny], ink: colour('--ink'), road: colour('--track'), panel: colour('--panel') };
}

function drawMap(state) {
  const { w, h, ratio, project, ink, road, panel } = view;
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, w, h);
  ctx.lineJoin = 'round'; ctx.strokeStyle = road; ctx.lineWidth = 8; ctx.stroke(view.track);
  ctx.strokeStyle = ink; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(view.line[0], view.line[1]); ctx.lineTo(view.line[2], view.line[3]); ctx.stroke();
  ctx.font = '600 11.5px system-ui, sans-serif'; ctx.textAlign = 'center';
  // Leaders last so they sit on top; the selected car above everything.
  const cars = [...state.cars].reverse().sort((a, b) => (a.index === selected) - (b.index === selected));
  for (const c of cars) {
    if (!c.d.hasPosition) continue;
    const [x, y] = project(...carPosition(race, c.d, c.retired ? c.d.retired : state.t)), on = c.index === selected;
    ctx.globalAlpha = c.retired ? 0.3 : c.faded ? 0.3 : c.inPit ? 0.65 : 1;
    ctx.beginPath(); ctx.arc(x, y, on ? 9 : 6.5, 0, 7); ctx.fillStyle = c.d.colour; ctx.fill();
    ctx.lineWidth = on ? 3 : 1.25; ctx.strokeStyle = ink; ctx.stroke();
    const text = c.d.code + (c.retired ? ' out' : c.inPit ? ' pit' : '');
    ctx.lineWidth = 3; ctx.strokeStyle = panel; ctx.strokeText(text, x, y - 12);
    ctx.fillStyle = ink; ctx.fillText(text, x, y - 12);
  }
  ctx.globalAlpha = 1;
}

canvas.addEventListener('click', (e) => {
  if (!race) return;
  const t = clock.now(performance.now());
  let best = null, near = 20;
  race.drivers.forEach((d, i) => {
    if (!d.hasPosition) return;
    const [x, y] = view.project(...carPosition(race, d, d.retired !== null && t >= d.retired ? d.retired : t));
    const far = Math.hypot(x - e.offsetX, y - e.offsetY);
    if (far < near) { near = far; best = i; }
  });
  if (best !== null) select(best);
});

// ---- Leaderboard and readouts -------------------------------------------
const setText = (el, text) => { if (el.textContent !== text) el.textContent = text; };

function gapText(c) {
  if (c.retired) return 'Retired';
  if (c.inPit) return 'In pit';
  if (c.position === 1) return 'Leader';
  if (c.lapsDown > 0) return `+${c.lapsDown} lap${c.lapsDown > 1 ? 's' : ''}`;
  return c.gap === null ? '–' : `+${c.gap.toFixed(1)}`;
}

function drawBoard(state) {
  const key = state.cars.map((c) => c.index).join() + selected;
  if (key !== boardKey) {
    const focus = document.activeElement;
    $('board').replaceChildren(...state.cars.map((c) => rows[c.index].tr));
    if (focus !== document.activeElement) focus.focus({ preventScroll: true });
    boardKey = key;
  }
  for (const c of state.cars) {
    const r = rows[c.index];
    setText(r.pos, String(c.position)); setText(r.gap, gapText(c)); setText(r.tyre, c.tyre);
    r.tyre.title = TYRES[c.tyre] ?? '';
    r.tr.className = (c.index === selected ? 'on ' : '') + (c.retired ? 'out' : '');
    r.button.setAttribute('aria-pressed', c.index === selected);
  }
}

function drawDetail(state) {
  const box = $('detail');
  box.hidden = selected === null;
  if (selected === null) return;
  const d = race.drivers[selected];
  if (box.dataset.for !== d.number + race.name) {
    box.dataset.for = d.number + race.name;
    box.innerHTML = '<strong></strong><dl><dt>Speed</dt><dd></dd><dt>Gear</dt><dd></dd><dt>Throttle</dt><dd></dd><dt>Brake</dt><dd></dd></dl>';
    box.firstChild.textContent = d.name;
  }
  const v = telemetry(race, d, state.t), out = !d.hasTelemetry || (d.retired !== null && state.t >= d.retired);
  const text = out ? ['–', '–', '–', '–'] : [`${v.speed} km/h`, v.gear ? String(v.gear) : 'N', `${v.throttle}%`, v.brake ? 'On' : 'Off'];
  box.querySelectorAll('dd').forEach((el, i) => setText(el, text[i]));
}

function frame(wall) {
  requestAnimationFrame(frame);
  if (!race || !view) return;
  // A frame's timestamp can predate a click handled just before it.
  const now = Math.max(wall, clock.anchor);
  const state = raceState(race, clock.now(now));
  if (clock.playing && state.t >= race.end) { clock.set(now, { playing: false }); setPlayLabel(); }
  drawMap(state); drawBoard(state); drawDetail(state);
  setText($('clock'), formatTime(state.t));
  setText($('lap'), `Lap ${state.lap} / ${race.scheduledLaps}`);
  setText($('status'), STATUS[state.status]);
  $('status').className = `status ${state.status}`;
  $('seek').value = state.t;
  const spoken = `${formatTime(state.t)}, lap ${state.lap}`;
  if ($('seek').getAttribute('aria-valuetext') !== spoken) $('seek').setAttribute('aria-valuetext', spoken);
}

// ---- Controls -----------------------------------------------------------
function setPlayLabel() { setText($('play'), clock.playing ? 'Pause' : 'Play'); }

function togglePlay() {
  if (!race) return;
  const now = performance.now();
  if (!clock.playing && clock.now(now) >= race.end) clock.base = 0;
  clock.set(now, { playing: !clock.playing });
  setPlayLabel();
}

function jump(t) {
  if (!race) return;
  clock.set(performance.now(), { base: t });
}

for (const s of SPEEDS) {
  const b = document.createElement('button');
  b.type = 'button'; b.textContent = `${s}×`; b.disabled = true;
  b.setAttribute('aria-pressed', s === speed);
  b.onclick = () => {
    speed = s;
    clock.set(performance.now(), { speed: s });
    for (const o of $('speeds').children) o.setAttribute('aria-pressed', o === b);
  };
  $('speeds').append(b);
}
$('play').onclick = togglePlay;
$('seek').oninput = (e) => jump(+e.target.value);
$('jump').onsubmit = (e) => {
  e.preventDefault();
  if (!race) return;
  const t = parseJump(race, $('jumpText').value);
  setText($('jumpError'), t === null ? 'Enter a time such as 0:45:00, or a lap number.' : '');
  if (t !== null) { jump(t); $('jumpText').blur(); }
};
document.addEventListener('keydown', (e) => {
  if (!race || e.ctrlKey || e.metaKey || e.altKey || e.target.matches('#jumpText, select')) return;
  if (e.code === 'Space') { e.preventDefault(); if (!e.repeat) togglePlay(); }
  const step = { ArrowLeft: -10, ArrowRight: 10 }[e.key];
  if (step) { e.preventDefault(); jump(clock.now(performance.now()) + step); }
});
// Space on a focused button would also click it on key-up.
document.addEventListener('keyup', (e) => { if (race && e.code === 'Space' && e.target.matches('button')) e.preventDefault(); });
// Hold the race while the tab is hidden, so nothing is missed.
let heldByTab = false;
document.addEventListener('visibilitychange', () => {
  const now = performance.now();
  if (document.hidden) { heldByTab = clock.playing; clock.set(now, { playing: false }); }
  else if (heldByTab) { clock.set(now, { playing: true }); heldByTab = false; }
  setPlayLabel();
});
new ResizeObserver(fitMap).observe(canvas);
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', fitMap);

$('season').onchange = loadSeason;
$('race').onchange = loadRace;
try {
  const seasons = await getJSON('/api/seasons');
  $('season').replaceChildren(...seasons.map((y) => new Option(y || 'Demo', y)));
  loadSeason();
} catch { notice('The season list could not be loaded. Is the server still running?'); }
requestAnimationFrame(frame);
