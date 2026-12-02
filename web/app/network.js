// The whole Namma Metro network, planned on the phone (works offline).
//
// Data: /api/net/timetable (built by model/build_network.py from the BMRCL timetable, fares and
// ridership). The offline helper (sw.js) keeps a copy, so trips can be planned underground.
//
// Trip search uses the "connection scan" method: every hop of every train today (one station to
// the next) is listed in time order and scanned once, which finds the earliest arrival over all
// lines and changes in a few milliseconds even on a cheap phone.
//   earliest(): leave at a time -> soonest arrival
//   latest():   be there by a time -> the latest you can set off

const PLATFORM_MIN = 2;          // time from the station entrance to the platform
const LIFT_MIN = 3;              // extra when using lifts only
const MIN_CHANGE = 4;            // walking between lines at an interchange, with a small buffer
const SAME_LINE_CHANGE = 1;      // stepping off one train and onto the next on the same platform

let NET = null, BY_ID = null;
const DAYS = new Map();          // a couple of days of connections, built on demand

// The metro's day runs past midnight (last trains reach their ends around 00:30). Between midnight
// and 03:00 we are still on yesterday's timetable, at minute 24:xx.
export function serviceNow(d = new Date()) {
  const m = d.getHours() * 60 + d.getMinutes() + d.getSeconds() / 60;
  if (m < 180) { const y = new Date(d); y.setDate(y.getDate() - 1); return {date: y, minute: m + 1440}; }
  return {date: d, minute: m};
}
// a clock time the rider typed ("00:20") as a minute of the service day
export const serviceMinute = m => m < 180 ? m + 1440 : m;

export async function loadNetwork(fetcher = fetch) {
  if (NET) return NET;
  const r = await fetcher("/api/net/timetable");
  if (!r.ok) throw new Error("timetable unavailable");
  NET = await r.json();
  BY_ID = Object.fromEntries(NET.stations.map((s, i) => [s.id, {...s, i}]));
  NET.lineById = Object.fromEntries(NET.lines.map(l => [l.id, l]));
  return NET;
}
export const net = () => NET;
export const station = id => BY_ID?.[id] || null;
export const lineOf = id => NET?.lineById[id] || null;
export const stationByCorridor = i => NET?.stations.find(s => s.corridor === i) || null;
export const isInterchange = id => (station(id)?.lines.length || 0) > 1;

// ---------------------------------------------------------------- calendar
const ymdStr = d => `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, "0")}${String(d.getDate()).padStart(2, "0")}`;
export function servicesOn(date) {
  const key = ymdStr(date), dow = (date.getDay() + 6) % 7;          // Monday = 0
  const on = new Set();
  for (const c of NET.service.calendar) if (c.days[dow] && key >= c.start && key <= c.end) on.add(c.service);
  for (const [svc, kind] of Object.entries(NET.service.exceptions[key] || {})) kind === 1 ? on.add(svc) : on.delete(svc);
  return on;
}
// which ridership pattern a date follows (for typical crowding)
export function dayType(date) {
  const on = servicesOn(date);
  if (on.has("holiday")) return "holiday";
  if (date.getDay() === 0) return "sunday";
  if (date.getDay() === 6) return "saturday";
  return "weekday";
}

// ---------------------------------------------------------------- today's connections
function day(date) {
  const key = ymdStr(date);
  if (!DAYS.has(key)) {
    if (DAYS.size >= 3) DAYS.delete(DAYS.keys().next().value);
    const conns = buildConnections(date);
    DAYS.set(key, {conns, byArr: [...conns].sort((a, b) => b.arr - a.arr), hub: {}});
  }
  return DAYS.get(key);
}
function connectionsFor(date) { return day(date).conns; }
function buildConnections(date) {
  const on = servicesOn(date), conns = [];
  let trip = 0;
  NET.lines.forEach(L => L.patterns.forEach(p => {
    for (const [svc, starts] of Object.entries(p.starts)) {
      if (!on.has(svc)) continue;
      for (const s0 of starts) {
        trip++;
        for (let i = 0; i < p.stops.length - 1; i++) {
          conns.push({dep: s0 + p.times[i][1], arr: s0 + p.times[i + 1][0], from: p.stops[i], to: p.stops[i + 1],
                      trip, line: L.id, headsign: p.headsign, dir: p.dir});
        }
      }
    }
  }));
  conns.sort((a, b) => a.dep - b.dep || a.arr - b.arr);
  return conns;
}
const change = (st, sameLine) => sameLine ? SAME_LINE_CHANGE : Math.max(MIN_CHANGE, NET.transfers[st] || 0);

// soonest arrival at `to`, on the platform at `from` from minute t0
export function earliest(date, from, to, t0) {
  const conns = connectionsFor(date);
  const best = {[from]: t0}, lineAt = {}, boarded = new Map(), via = {};
  let lo = 0, hi = conns.length;
  while (lo < hi) { const m = (lo + hi) >> 1; conns[m].dep < t0 ? lo = m + 1 : hi = m; }
  for (let k = lo; k < conns.length; k++) {
    const c = conns[k];
    if (best[to] !== undefined && c.dep >= best[to]) break;
    let ok = boarded.has(c.trip);
    if (!ok && best[c.from] !== undefined) {
      const wait = c.from === from ? 0 : change(c.from, lineAt[c.from] === c.line);
      ok = best[c.from] + wait <= c.dep + 1e-9;
    }
    if (!ok) continue;
    if (!boarded.has(c.trip)) boarded.set(c.trip, k);
    if (best[c.to] === undefined || c.arr < best[c.to] - 1e-9) {
      best[c.to] = c.arr; lineAt[c.to] = c.line; via[c.to] = {board: boarded.get(c.trip), alight: k};
    }
  }
  if (best[to] === undefined) return null;
  const legs = [];
  for (let st = to, guard = 0; st !== from && guard < 12; guard++) {
    const v = via[st], b = conns[v.board], a = conns[v.alight];
    legs.unshift({line: b.line, headsign: b.headsign, from: b.from, to: a.to, dep: b.dep, arr: a.arr,
                  stops: countStops(conns, v.board, v.alight)});
    st = b.from;
  }
  return legs;
}
function countStops(conns, i, j) {
  const trip = conns[i].trip; let n = 0;
  for (let k = i; k <= j; k++) if (conns[k].trip === trip) n++;
  return n;
}

// latest minute you can be on the platform at `from` and still reach `to` by T
export function latest(date, from, to, T) {
  const byArr = day(date).byArr;
  const best = {[to]: T}, lineAt = {}, alighted = new Set();
  for (const c of byArr) {
    if (c.arr > T + 1e-9) continue;
    if (best[from] !== undefined && c.arr <= best[from]) break;
    let ok = alighted.has(c.trip);
    if (!ok && best[c.to] !== undefined) {
      const wait = c.to === to ? 0 : change(c.to, lineAt[c.to] === c.line);
      ok = c.arr + wait <= best[c.to] + 1e-9;
    }
    if (!ok) continue;
    alighted.add(c.trip);
    if (best[c.from] === undefined || c.dep > best[c.from]) { best[c.from] = c.dep; lineAt[c.from] = c.line; }
  }
  return best[from] ?? null;
}

// ---------------------------------------------------------------- fares and crowding
export function fare(a, b) {
  const F = NET.fares, j = F.order.indexOf(b), row = F.token[a];
  if (!row || j < 0) return null;
  const v = +row[j] * 10;
  return v || null;
}
export function isPeak(date, minute) {
  const on = servicesOn(date), hm = `${String(Math.floor(minute / 60) % 24).padStart(2, "0")}:${String(Math.floor(minute % 60)).padStart(2, "0")}`;
  return NET.fares.peak_times.some(f => f.group === "peak" && on.has(f.service) && hm >= f.start && hm < f.end);
}
export function crowdAt(id, date, minute) {
  const c = NET.crowd.stations[id]?.[dayType(date)];
  if (!c) return null;
  const h = Math.floor(minute / 60) % 24, l = c.level[h];
  return {level: NET.crowd.levels[l] || "low", entries: c.entries[h], hour: h};
}

// The end of the line each direction goes to (from its longest route), e.g. Green dir 0 -> "Madavara".
export function terminus(lineId, dir) {
  const L = lineOf(lineId);
  const ps = L.patterns.filter(p => p.dir === dir);
  return ps.length ? ps.reduce((a, p) => p.stops.length > a.stops.length ? p : a).headsign : "";
}
// How a line is running now. Frequency = the typical gap between trains passing its busiest station
// in the next hour (not trains leaving the end of the line), so short trips and partial routes count.
export function lineService(date, lineId, minute) {
  const D = day(date), conns = D.conns.filter(c => c.line === lineId);
  if (!conns.length) return {state: "none"};
  const first = conns[0].dep, last = conns.reduce((m, c) => Math.max(m, c.dep), 0);
  if (!D.hub[lineId]) {
    const n = {}; conns.forEach(c => { n[c.from] = (n[c.from] || 0) + 1; });
    D.hub[lineId] = Object.entries(n).sort((a, b) => b[1] - a[1])[0][0];
  }
  const hub = D.hub[lineId];
  const at = dir => conns.filter(c => c.from === hub && c.dir === dir).map(c => c.dep);
  const deps = at(0).length ? at(0) : at(1);
  const soon = deps.filter(d => d >= minute - 1 && d < minute + 60);
  let every = null;
  if (soon.length >= 2) {
    const gaps = soon.slice(1).map((d, i) => d - soon[i]).sort((a, b) => a - b);
    every = Math.max(1, Math.round(gaps[Math.floor(gaps.length / 2)]));
  }
  const state = minute < first - 0.5 ? "before" : minute > last + 0.5 ? "after" : "running";
  return {state, first, last, every, hub, next: deps.find(d => d >= minute) ?? null};
}

// ---------------------------------------------------------------- the trip answer
// opts: {from, to, mode: "arrive"|"depart", time (minutes), walk, stepfree}
export function planTrip(date, nowMinute, o) {
  const access = o.walk + PLATFORM_MIN + (o.stepfree ? LIFT_MIN : 0);
  if (o.from === o.to) return {error: "same"};
  const noTrains = () => {
    const first = firstTrain(date, o.from), tmr = new Date(date); tmr.setDate(tmr.getDate() + 1);
    // past the start of service the problem is the end of the day: point to tomorrow's first train
    const later = first == null || Math.max(o.time, nowMinute) >= first;
    return {error: "none", first, afterLast: later, firstTomorrow: later ? firstTrain(tmr, o.from) : null};
  };
  let t0;
  if (o.mode === "arrive") {
    const back = latest(date, o.from, o.to, o.time);
    if (back == null) return noTrains();
    t0 = back;
  } else {
    t0 = Math.max(o.time, nowMinute) + access;
  }
  const options = [];
  let start = t0;
  for (let k = 0; k < 3; k++) {
    const legs = earliest(date, o.from, o.to, start);
    if (!legs) break;
    options.push(describe(date, o, legs, access));
    start = legs[0].dep + 0.5;                              // the next train after this one
  }
  if (!options.length) return noTrains();
  // in "be there by" mode also offer one earlier train, as a buffer
  let earlier = null;
  if (o.mode === "arrive") {
    const back = latest(date, o.from, o.to, options[0].arrive - 0.5);
    if (back != null) { const legs = earliest(date, o.from, o.to, back); if (legs) earlier = describe(date, o, legs, access); }
  }
  const best = options[0];
  const late = o.mode === "arrive" && best.arrive > o.time + 1e-6;
  return {best, next: options.slice(1), earlier, late, leaveIn: best.leave - nowMinute};
}
function describe(date, o, legs, access) {
  const dep = legs[0].dep, arr = legs[legs.length - 1].arr;
  const f = fare(o.from, o.to), peak = isPeak(date, dep);
  return {legs, board: dep, arrive: arr, leave: dep - access, ride: arr - dep, changes: legs.length - 1,
          fare: f, card: f ? Math.round(f * (peak ? NET.fares.smartcard.peak : NET.fares.smartcard.offpeak) * 100) / 100 : null,
          peak, crowd: crowdAt(o.from, date, dep)};
}
export function firstTrain(date, id) {
  const conns = connectionsFor(date);
  const c = conns.find(c => c.from === id);
  return c ? c.dep : null;
}
// Station board: the next trains from a station, one group per line and direction
// ("Green Line towards Madavara"), each train noting where it ends if it stops short.
export function board(date, id, minute, perGroup = 3) {
  const groups = new Map();
  for (const c of connectionsFor(date)) {
    if (c.from !== id || c.dep < minute - 0.2) continue;
    const k = c.line + "|" + c.dir;
    if (!groups.has(k)) groups.set(k, {line: c.line, dir: c.dir, towards: terminus(c.line, c.dir), trains: []});
    const g = groups.get(k);
    if (g.trains.length < perGroup) g.trains.push({dep: c.dep, endsAt: c.headsign !== g.towards ? c.headsign : null});
  }
  const order = l => NET.lines.findIndex(x => x.id === l);
  return [...groups.values()].sort((a, b) => order(a.line) - order(b.line) || a.dir - b.dir);
}
// first and last train times of the day anywhere on the network (for the time picker)
export function serviceHours(date) {
  const c = connectionsFor(date);
  if (!c.length) return null;
  return {first: c[0].dep, last: c.reduce((m, x) => Math.max(m, x.arr), 0)};
}

// first and last train from a station, per line and direction (for the station page)
export function stationHours(date, id) {
  const out = new Map();
  for (const c of connectionsFor(date)) {
    if (c.from !== id) continue;
    const k = c.line + "|" + c.dir;
    const o = out.get(k) || {line: c.line, dir: c.dir, towards: terminus(c.line, c.dir), first: c.dep, last: c.dep};
    o.first = Math.min(o.first, c.dep); o.last = Math.max(o.last, c.dep); out.set(k, o);
  }
  return [...out.values()];
}
// typical crowding for a whole day at a station: [{hour, entries, level}] (day type: weekday / saturday / sunday / holiday)
export function crowdDay(id, dayKind) {
  const c = NET.crowd.stations[id]?.[dayKind];
  if (!c) return [];
  return c.entries.map((n, h) => ({hour: h, entries: n, level: NET.crowd.levels[c.level[h]] || "low"}));
}
