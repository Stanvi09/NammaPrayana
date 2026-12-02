// NammaPrayana 3D simulation page.
// Everything shown here comes from the real LiveSim through /api/sim/*; every button calls the same API,
// so each change reaches the passenger app and the staff portal through the data feed within seconds.
import * as THREE from "three";
import { OrbitControls } from "/static/vendor/OrbitControls.js";

const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
async function api(path, body) {
  const r = await fetch(path, body ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {});
  let j = null; try { j = await r.json(); } catch (e) {}
  if (!r.ok) throw new Error((j && (typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail))) || r.statusText);
  return j;
}
function toast(msg) { const el = $("toast"); el.textContent = msg; el.classList.add("on"); clearTimeout(toast.t); toast.t = setTimeout(() => el.classList.remove("on"), 2600); }

const COL = {green: 0x14a150, amber: 0xf2b552, red: 0xff6b6b};
let LAY = null, META = null, S = null;
let follow = "G1", camMode = "follow";
const UI = {mode: localStorage.getItem("np.boardMode2") || "wait", boardOn: localStorage.getItem("np.boardOn") !== "0",
            faultKind: "software", faultMin: "typical"};

// ======================================================================= three.js scene
const host = $("scene");
const renderer = new THREE.WebGLRenderer({antialias: true});
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.05;
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
host.prepend(renderer.domElement);
const scene = new THREE.Scene();
const SKY = new THREE.Color(0xc4d6df), SKY_RAIN = new THREE.Color(0x8796a0);
scene.background = SKY.clone();
scene.fog = new THREE.Fog(SKY.clone(), 300, 1400);
const camera = new THREE.PerspectiveCamera(40, 1, 0.5, 5000);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true; controls.dampingFactor = 0.08;
controls.maxPolarAngle = Math.PI * 0.46; controls.minDistance = 10; controls.maxDistance = 1400;
const hemi = new THREE.HemisphereLight(0xf2f7ff, 0x6b7466, 1.7);
scene.add(hemi);
const sun = new THREE.DirectionalLight(0xfff4e6, 2.2);
sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.bias = -0.0004;
const SUN_OFF = new THREE.Vector3(-40, 90, 60);
sun.shadow.camera.left = sun.shadow.camera.bottom = -90; sun.shadow.camera.right = sun.shadow.camera.top = 90; sun.shadow.camera.far = 400;
scene.add(sun, sun.target);
const mat = (c, r = .7, m = 0, extra = {}) => new THREE.MeshStandardMaterial({color: c, roughness: r, metalness: m, ...extra});
const glassMat = (c, o) => new THREE.MeshStandardMaterial({color: c, roughness: .3, metalness: .1, transparent: true, opacity: o, depthWrite: false});

function resize() {
  const w = host.clientWidth, h = host.clientHeight;
  renderer.setSize(w, h, false); camera.aspect = w / Math.max(1, h); camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe(host);

// ---- the line: real alignment (km -> scene units), arc-length lookups and a height profile
const SCALE = 200;                      // scene units per km: close to true scale (trains are drawn ~1.7x so they read)
const DECK_Y = 8, UG_Y = 0.5, TRACK_OFF = 1.75;
const COACH_LEN = 6.6, COACH_GAP = 0.45, PITCH = COACH_LEN + COACH_GAP;
let curve, N_ST, TOTAL = 1, SAMP = [], ST_S = [], ST_Y = [], center = new THREE.Vector3(), span = 300, OFFSET = {x: 0, z: 0};
const toV = (x, z, y = 0) => new THREE.Vector3(x * SCALE - OFFSET.x, y, z * SCALE - OFFSET.z);
function sOfT(t) {
  const f = t * (SAMP.length - 1), i = Math.max(0, Math.min(SAMP.length - 2, Math.floor(f)));
  return SAMP[i] + (SAMP[i + 1] - SAMP[i]) * (f - i);
}
function tOfS(s) {
  s = Math.max(0, Math.min(TOTAL, s));
  let lo = 0, hi = SAMP.length - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (SAMP[m] < s) lo = m; else hi = m; }
  const seg = SAMP[hi] - SAMP[lo] || 1;
  return (lo + (s - SAMP[lo]) / seg) / (SAMP.length - 1);
}
const smooth = x => x <= 0 ? 0 : x >= 1 ? 1 : x * x * (3 - 2 * x);
function yAt(s) {                       // track height: elevated viaduct or tunnel, with ramps at the portals
  if (s <= ST_S[0]) return ST_Y[0];
  for (let i = 0; i < N_ST - 1; i++) {
    if (s <= ST_S[i + 1]) {
      if (ST_Y[i] === ST_Y[i + 1]) return ST_Y[i];
      const f = (s - ST_S[i]) / (ST_S[i + 1] - ST_S[i]);
      return ST_Y[i] + (ST_Y[i + 1] - ST_Y[i]) * smooth((f - 0.25) / 0.5);
    }
  }
  return ST_Y[N_ST - 1];
}
function frameAt(s) {
  const t = tOfS(s), p = curve.getPoint(t), tg = curve.getTangent(t);
  p.y = yAt(s);
  const n = new THREE.Vector3(-tg.z, 0, tg.x).normalize();
  return {p, tg, n};
}
const sOfX = x => {
  const i = Math.max(0, Math.min(N_ST - 2, Math.floor(x))), f = x - i;
  return ST_S[i] + (ST_S[i + 1] - ST_S[i]) * f;
};

// a strip swept along the line between arc lengths s0..s1 (box cross-section width x thick, top at height y+yOff)
function sweep(width, yOff, thick, material, off = 0, s0 = 0, s1 = TOTAL, step = 2) {
  const pos = [], idx = [];
  const n = Math.max(2, Math.ceil((s1 - s0) / step));
  for (let k = 0; k <= n; k++) {
    const {p, n: nn} = frameAt(s0 + (s1 - s0) * k / n);
    const c = p.clone().addScaledVector(nn, off), y = p.y + yOff;
    const a = c.clone().addScaledVector(nn, -width / 2), b = c.clone().addScaledVector(nn, width / 2);
    pos.push(a.x, y, a.z, b.x, y, b.z, a.x, y - thick, a.z, b.x, y - thick, b.z);
    if (k < n) {
      const o = k * 4, q = o + 4;
      idx.push(o, q, o + 1, o + 1, q, q + 1, o + 2, o + 3, q + 2, o + 3, q + 3, q + 2,
               o, o + 2, q, o + 2, q + 2, q, o + 1, q + 1, o + 3, o + 3, q + 1, q + 3);
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setIndex(idx); g.computeVertexNormals();
  const m = new THREE.Mesh(g, material); m.receiveShadow = true;
  scene.add(m); return m;
}
// a flat strip along any polyline (context lines)
function polyStrip(points, width, y, material) {
  if (points.length < 2) return;
  const pos = [], idx = [];
  points.forEach((p, k) => {
    const a = points[Math.max(0, k - 1)], b = points[Math.min(points.length - 1, k + 1)];
    const tx = b.x - a.x, tz = b.z - a.z, L = Math.hypot(tx, tz) || 1, nx = -tz / L, nz = tx / L;
    pos.push(p.x + nx * width / 2, y, p.z + nz * width / 2, p.x - nx * width / 2, y, p.z - nz * width / 2);
    if (k < points.length - 1) { const o = k * 2; idx.push(o, o + 2, o + 1, o + 1, o + 2, o + 3); }
  });
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setIndex(idx); g.computeVertexNormals();
  const m = new THREE.Mesh(g, material); scene.add(m); return m;
}

let rng = 7;
const rand = () => ((rng = (rng * 16807) % 2147483647) / 2147483647);

const PER_PLAT = 40;
let bodies, heads, platSlots = [];
const TRAINS = new Map();
let rainPts, rainGeo;
const RAIN_N = 3000;
let linePts = [];        // sampled track points for keeping scenery off the line
const CITY = [];         // buildings + trees: hidden in the whole-line view so the line reads like a map
let mapGlow = null;      // wide soft green band under the line, only in the whole-line view
const PLAT_MATS = [];    // one platform material per station: tinted by the next-hour demand forecast
const DEMAND_COL = {low: new THREE.Color(0xe4e4df), medium: new THREE.Color(0xf1d79c), high: new THREE.Color(0xf2b394)};

function buildScene() {
  // ---- line geometry
  const raw = LAY.shape && LAY.shape.length > 1 ? LAY.shape : LAY.stations.map(s => [s.x, s.z]);
  const xs = raw.map(p => p[0] * SCALE), zs = raw.map(p => p[1] * SCALE);
  OFFSET = {x: (Math.min(...xs) + Math.max(...xs)) / 2, z: (Math.min(...zs) + Math.max(...zs)) / 2};
  // resample the OSM polyline every ~4 units, then round the corners a little (Chaikin) so trains bend smoothly
  let pts = raw.map(p => toV(p[0], p[1]));
  const res = [pts[0]];
  for (let k = 1; k < pts.length; k++) {
    const a = pts[k - 1], b = pts[k], n = Math.max(1, Math.round(a.distanceTo(b) / 4));
    for (let j = 1; j <= n; j++) res.push(a.clone().lerp(b, j / n));
  }
  pts = res;
  for (let it = 0; it < 3; it++) {
    const out = [pts[0]];
    for (let k = 0; k < pts.length - 1; k++) { out.push(pts[k].clone().lerp(pts[k + 1], .25), pts[k].clone().lerp(pts[k + 1], .75)); }
    out.push(pts[pts.length - 1]); pts = out;
  }
  const clean = [pts[0]];
  for (const p of pts.slice(1)) if (p.distanceTo(clean[clean.length - 1]) > 1.0) clean.push(p);
  curve = new THREE.CatmullRomCurve3(clean, false, "centripetal", 0.5);
  N_ST = LAY.stations.length;
  const lens = curve.getLengths(12000); SAMP = lens; TOTAL = lens[lens.length - 1];
  // station positions along the curve: nearest curve sample to each station's coordinates
  const probe = Array.from({length: 4001}, (_, k) => curve.getPoint(k / 4000));
  let last = 0;
  ST_S = LAY.stations.map(st => {
    const v = toV(st.x, st.z); let best = last, bd = 1e18;
    for (let k = last; k < probe.length; k++) { const d = (probe[k].x - v.x) ** 2 + (probe[k].z - v.z) ** 2; if (d < bd) { bd = d; best = k; } }
    last = best; return sOfT(best / 4000);
  });
  ST_Y = LAY.stations.map(s => s.level === "underground" ? UG_Y : DECK_Y);
  const box = new THREE.Box3().setFromPoints(clean); box.getCenter(center); center.y = DECK_Y * 0.5;
  span = Math.max(box.max.x - box.min.x, box.max.z - box.min.z, 80);
  scene.fog.near = span * 0.9; scene.fog.far = span * 3.2;
  // the whole Green Line is ~30 km (~6000 units): let the camera see and zoom out that far
  camera.far = Math.max(5000, span * 4); camera.near = span > 3000 ? 1 : 0.5; camera.updateProjectionMatrix();
  controls.maxDistance = Math.max(1400, span * 1.6);
  for (let s = 0; s <= TOTAL; s += 6) linePts.push(frameAt(s).p);

  // ---- ground, low city blocks and trees (kept off the line)
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(span * 8, span * 8), mat(0x93a08f, .95));
  ground.rotation.x = -Math.PI / 2; ground.position.y = -0.02; ground.receiveShadow = true; scene.add(ground);
  const nearLine = (x, z, r) => linePts.some(p => (p.x - x) ** 2 + (p.z - z) ** 2 < r * r);
  const bcols = [0xcbc7bd, 0xbfc3bd, 0xd5cec2, 0xb9bdb3];
  const bGeo = new THREE.BoxGeometry(1, 1, 1), NB = 1400;
  const blds = bcols.map(c => { const m = new THREE.InstancedMesh(bGeo, mat(c, .95), NB); m.count = 0; m.castShadow = m.receiveShadow = true; scene.add(m); CITY.push(m); return m; });
  const bm = new THREE.Matrix4(), bq = new THREE.Quaternion(), bs = new THREE.Vector3(), up = new THREE.Vector3(0, 1, 0);
  for (let k = 0; k < NB * 2; k++) {
    const s = rand() * TOTAL, {p, n} = frameAt(s), side = rand() < .5 ? -1 : 1, d = 34 + Math.pow(rand(), 1.5) * 260;
    const x = p.x + n.x * side * d, z = p.z + n.z * side * d;
    if (nearLine(x, z, 32)) continue;
    // low near the line (the follow camera sits about 30 units to the side, 15 up), taller further out
    const w = 8 + rand() * 14, h = Math.min(4 + rand() * rand() * 22, 3 + (d - 30) * 0.12), dd = 8 + rand() * 14;
    bq.setFromAxisAngle(up, Math.atan2(n.x, n.z) + (rand() - .5) * .25);
    bm.compose(new THREE.Vector3(x, h / 2, z), bq, bs.set(w, h, dd));
    const m = blds[k % 4]; if (m.count < NB) m.setMatrixAt(m.count++, bm);
  }
  const trunkG = new THREE.CylinderGeometry(0.25, 0.35, 2.2, 6), crownG = new THREE.IcosahedronGeometry(2.1, 0);
  const trees = 1600, trunks = new THREE.InstancedMesh(trunkG, mat(0x6d5a45, .9), trees), crowns = new THREE.InstancedMesh(crownG, mat(0x5f8a55, .9), trees);
  const tm = new THREE.Matrix4(), q = new THREE.Quaternion(), sc = new THREE.Vector3();
  let ti = 0;
  for (let k = 0; k < trees * 3 && ti < trees; k++) {
    const s = rand() * TOTAL, {p, n} = frameAt(s), side = rand() < .5 ? -1 : 1, d = 14 + rand() * 240;
    const x = p.x + n.x * side * d, z = p.z + n.z * side * d;
    if (nearLine(x, z, d < 45 && side === 1 ? 45 : 12)) continue;
    const g = 0.8 + rand() * 0.9;
    tm.compose(new THREE.Vector3(x, 1.1 * g, z), q, sc.set(g, g, g)); trunks.setMatrixAt(ti, tm);
    tm.compose(new THREE.Vector3(x, 3.4 * g, z), q, sc.set(g, g * 1.1, g)); crowns.setMatrixAt(ti, tm);
    ti++;
  }
  trunks.count = crowns.count = ti; crowns.castShadow = true;
  scene.add(trunks, crowns); CITY.push(trunks, crowns);
  mapGlow = sweep(46, -DECK_Y + 0.08, 0.05, glassMat(0x1f9d55, .22), 0, 0, TOTAL, 4);
  mapGlow.position.y = 0; mapGlow.visible = false;

  // ---- the rest of the Green Line and the connecting lines, faded (context only)
  if (LAY.beyond) for (const side of ["south", "north"]) {
    const b = LAY.beyond[side]; if (!b || b.shape.length < 2) continue;
    polyStrip(b.shape.map(p => toV(p[0], p[1])), 3.2, DECK_Y - 0.4, glassMat(0x1f9d55, .35));
  }
  for (const c of LAY.connections || []) {
    if (c.shape.length < 2) continue;
    const y = c.line.startsWith("Purple") ? 0.25 : DECK_Y + 4.5;          // Purple is underground at Majestic
    polyStrip(c.shape.map(p => toV(p[0], p[1])), 2.2, y, glassMat(new THREE.Color(c.color).getHex(), .45));
  }

  // ---- viaduct deck, rails, pillars; tunnels where the line is underground
  sweep(TRACK_OFF * 2 + 3.6, 0, 1.2, mat(0x9aa09a, .85));
  const paraM = mat(0xb3b8b2, .85);          // concrete parapets (the viaducts are plain concrete)
  for (const side of [-1, 1]) sweep(0.3, 0.7, 0.7, paraM, side * (TRACK_OFF + 1.65), 0, TOTAL, 3);
  const railM = mat(0x5c646a, .4, .7);
  for (const side of [-1, 1]) for (const r of [-0.72, 0.72]) sweep(0.16, 0.24, 0.24, railM, side * TRACK_OFF + r, 0, TOTAL, 1.5);
  const pierG = new THREE.CylinderGeometry(1.0, 1.25, 1, 12), pierM = mat(0xb4b8b2, .85), capG = new THREE.BoxGeometry(TRACK_OFF * 2 + 4, 1.0, 2.2);
  const NP = Math.ceil(TOTAL / 8) + 2;
  const piers = new THREE.InstancedMesh(pierG, pierM, NP), caps = new THREE.InstancedMesh(capG, pierM, NP);
  piers.count = caps.count = 0; piers.castShadow = true;
  for (let s = 4; s < TOTAL; s += 8) {
    const {p, tg} = frameAt(s);
    if (p.y < 4) continue;
    const h = p.y - 1.2;
    bq.setFromAxisAngle(up, Math.atan2(tg.x, tg.z));
    bm.compose(new THREE.Vector3(p.x, h / 2, p.z), bq, bs.set(1, h, 1)); piers.setMatrixAt(piers.count++, bm);
    bm.compose(new THREE.Vector3(p.x, p.y - 1.4, p.z), bq, bs.set(1, 1, 1)); caps.setMatrixAt(caps.count++, bm);
  }
  scene.add(piers, caps);
  // tunnel: a see-through box over the underground stretch (you watch the trains through it)
  let inT = null;
  const tunnels = [];
  for (let s = 0; s <= TOTAL + 2; s += 2) {
    const under = s <= TOTAL && yAt(s) < 3.0;
    if (under && inT === null) inT = s;
    if (!under && inT !== null) { tunnels.push([inT, s]); inT = null; }
  }
  const tunM = glassMat(0x39464c, .26), roofM = glassMat(0x2d383d, .34);
  for (const [a, b] of tunnels) {
    sweep(TRACK_OFF * 2 + 6, 6.2, 0.4, roofM, 0, a, b);
    for (const side of [-1, 1]) sweep(0.4, 6.0, 6.0, tunM, side * (TRACK_OFF + 3), a, b);
  }

  // ---- stations: side platforms + canopy (elevated) or a see-through station box (underground)
  const platLen = PITCH * (LAY.coaches || 4) + 8, platW = 3.8;
  const platM = mat(0xe4e4df, .8), edgeM = mat(0xe8b631, .6), roofM2 = mat(0xf3f5f2, .6), postM = mat(0xdfe3df, .6);
  const greenBand = mat(0x1f9d55, .5);
  LAY.stations.forEach((st, i) => {
    const {p, tg, n} = frameAt(ST_S[i]);
    const ang = Math.atan2(tg.x, tg.z), y = p.y;
    const pm = platM.clone(); pm.userData.want = DEMAND_COL.low.clone(); PLAT_MATS[i] = pm;
    for (const side of [-1, 1]) {
      const c = p.clone().addScaledVector(n, side * (TRACK_OFF + 1.6 + platW / 2));
      const pf = new THREE.Mesh(new THREE.BoxGeometry(platW, 1.2, platLen), pm);
      pf.position.set(c.x, y, c.z); pf.rotation.y = ang; pf.receiveShadow = pf.castShadow = true; scene.add(pf);
      const ce = p.clone().addScaledVector(n, side * (TRACK_OFF + 1.6 + 0.3));
      const ed = new THREE.Mesh(new THREE.BoxGeometry(0.35, 0.06, platLen), edgeM);
      ed.position.set(ce.x, y + 0.62, ce.z); ed.rotation.y = ang; scene.add(ed);
      const dir = side === 1 ? 0 : 1;
      const slots = [];
      for (let k = 0; k < PER_PLAT; k++) {
        const along = (rand() - .5) * (platLen - 4), across = 0.6 + rand() * (platW - 1.3);
        slots.push(p.clone().addScaledVector(tg, along).addScaledVector(n, side * (TRACK_OFF + 1.6 + across)));
      }
      platSlots.push({station: i, dir, slots, y});
      if (st.level !== "underground") for (const e of [-1, 0, 1]) {
        const qp = p.clone().addScaledVector(n, side * (TRACK_OFF + 1.6 + platW - 0.4)).addScaledVector(tg, e * platLen * 0.4);
        const col = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.16, 6, 8), postM); col.position.set(qp.x, y + 3.4, qp.z); scene.add(col);
      }
    }
    const wide = TRACK_OFF * 2 + 3.2 + platW * 2 + 1.2;
    if (st.level === "underground") {
      const boxM = glassMat(0x405058, .2);
      const bx = new THREE.Mesh(new THREE.BoxGeometry(wide + 1.5, 7, platLen + 6), boxM);
      bx.position.set(p.x, y + 3, p.z); bx.rotation.y = ang; scene.add(bx);
      const top = new THREE.Mesh(new THREE.BoxGeometry(wide + 1.5, 0.3, platLen + 6), glassMat(0x5e7a70, .3));
      top.position.set(p.x, y + 6.6, p.z); top.rotation.y = ang; scene.add(top);
    } else {
      const roof = new THREE.Mesh(new THREE.BoxGeometry(wide, 0.3, platLen + 2), roofM2);
      roof.position.set(p.x, y + 6.5, p.z); roof.rotation.y = ang; roof.castShadow = true; scene.add(roof);
      for (const e of [-1, 1]) {
        const fa = new THREE.Mesh(new THREE.BoxGeometry(wide + 0.1, 0.55, 0.3), greenBand);
        const qp = p.clone().addScaledVector(tg, e * (platLen / 2 + 1));
        fa.position.set(qp.x, y + 6.35, qp.z); fa.rotation.y = ang; scene.add(fa);
      }
    }
  });

  // ---- people on platforms (instanced)
  const nAll = platSlots.length * PER_PLAT;
  bodies = new THREE.InstancedMesh(new THREE.CapsuleGeometry(0.27, 0.75, 3, 8), new THREE.MeshStandardMaterial({roughness: .8}), nAll);
  heads = new THREE.InstancedMesh(new THREE.SphereGeometry(0.21, 10, 8), mat(0x8d5f45, .8), nAll);
  const shirts = [0x3d6f8f, 0x8c5a7c, 0xc0913f, 0x4f7f62, 0x6d6f80, 0xb0564a, 0xd9d3c3].map(c => new THREE.Color(c));
  for (let k = 0; k < nAll; k++) bodies.setColorAt(k, shirts[k % shirts.length]);
  bodies.castShadow = true;
  scene.add(bodies, heads);
  setPeople([]);
  // ---- rain
  rainGeo = new THREE.BufferGeometry();
  const rp = new Float32Array(RAIN_N * 3);
  for (let k = 0; k < RAIN_N; k++) { rp[k * 3] = (rand() - .5) * 180; rp[k * 3 + 1] = rand() * 70; rp[k * 3 + 2] = (rand() - .5) * 180; }
  rainGeo.setAttribute("position", new THREE.BufferAttribute(rp, 3));
  rainPts = new THREE.Points(rainGeo, new THREE.PointsMaterial({color: 0xe8f3ff, size: 0.2, transparent: true, opacity: .7, depthWrite: false}));
  rainPts.visible = false; scene.add(rainPts);
  buildLabels();
}

const M4 = new THREE.Matrix4(), ZERO = new THREE.Matrix4().makeScale(0, 0, 0);
let lastPeopleKey = "";
function setPeople(platforms) {
  const want = new Map(platforms.map(p => [p.station + ":" + p.direction, p.waiting]));
  const key = platSlots.map(ps => Math.min(PER_PLAT, Math.ceil((want.get(ps.station + ":" + ps.dir) || 0) / 8))).join(",");
  if (key === lastPeopleKey) return;
  lastPeopleKey = key;
  const counts = key.split(",").map(Number);
  platSlots.forEach((ps, j) => {
    for (let k = 0; k < PER_PLAT; k++) {
      const idx = j * PER_PLAT + k;
      if (k < counts[j]) {
        const q = ps.slots[k];
        M4.makeTranslation(q.x, ps.y + 1.25, q.z); bodies.setMatrixAt(idx, M4);
        M4.makeTranslation(q.x, ps.y + 2.02, q.z); heads.setMatrixAt(idx, M4);
      } else { bodies.setMatrixAt(idx, ZERO); heads.setMatrixAt(idx, ZERO); }
    }
  });
  bodies.instanceMatrix.needsUpdate = true; heads.instanceMatrix.needsUpdate = true;
}

// ---- trains: silver BEML-style coaches with the Green Line's bright green streak (procedural, not a CAD model)
const CW = 2.55, CH = 2.95, FLOOR = 0.75;
function bodyShape() {          // coach cross-section (x = across, y = up): straight sides, rounded roof corners
  const s = new THREE.Shape(), w = CW / 2, r = 0.45, b = 0.12;
  s.moveTo(-w + b, 0); s.lineTo(w - b, 0); s.quadraticCurveTo(w, 0, w, b);
  s.lineTo(w, CH - r); s.quadraticCurveTo(w, CH, w - r, CH); s.lineTo(-w + r, CH); s.quadraticCurveTo(-w, CH, -w, CH - r);
  s.lineTo(-w, b); s.quadraticCurveTo(-w, 0, -w + b, 0);
  return s;
}
const G = {};
function trainGeoms() {
  if (G.body) return G;
  G.body = new THREE.ExtrudeGeometry(bodyShape(), {depth: COACH_LEN, bevelEnabled: false, curveSegments: 6});
  G.body.translate(0, FLOOR, -COACH_LEN / 2);
  G.streak = new THREE.BoxGeometry(CW + 0.04, 0.34, COACH_LEN - 0.06);
  G.thin = new THREE.BoxGeometry(CW + 0.04, 0.08, COACH_LEN - 0.06);
  G.win = new THREE.BoxGeometry(CW + 0.03, 0.82, 1.0);
  G.door = new THREE.BoxGeometry(CW + 0.035, 1.95, 0.62);
  G.doorWin = new THREE.BoxGeometry(CW + 0.045, 0.75, 0.42);
  G.skirt = new THREE.BoxGeometry(CW - 0.25, 0.5, COACH_LEN - 1.2);
  G.bogie = new THREE.BoxGeometry(CW - 0.5, 0.42, 1.7);
  G.wheel = new THREE.CylinderGeometry(0.36, 0.36, 0.16, 14);
  G.ac = new THREE.BoxGeometry(1.5, 0.28, 1.6);
  G.gang = new THREE.BoxGeometry(CW * 0.8, CH * 0.82, COACH_GAP + 0.2);
  G.cab = new THREE.BoxGeometry(CW - 0.04, CH - 0.25, 0.5);
  G.screen = new THREE.PlaneGeometry(CW * 0.72, 1.05);
  G.light = new THREE.BoxGeometry(0.34, 0.16, 0.05);
  G.dest = new THREE.PlaneGeometry(1.4, 0.26);
  return G;
}
const TM = {
  body: mat(0xd3d8dc, .32, .55), streak: mat(0x1aa34a, .45, .05), thin: mat(0x9aa3a8, .4, .5),
  win: mat(0x18262e, .15, .5), door: mat(0xc5cbcf, .3, .55), doorW: mat(0x22323a, .15, .5),
  doorWomen: mat(0xe46aa0, .45, .1), dark: mat(0x23292e, .7, .3), roof: mat(0xa8afb3, .5, .4),
  cab: mat(0x1aa34a, .4, .1), screen: mat(0x0e171c, .1, .6),
  head: new THREE.MeshStandardMaterial({color: 0xffffff, emissive: 0xfff3d6, emissiveIntensity: 2.2}),
  tail: new THREE.MeshStandardMaterial({color: 0x550000, emissive: 0xff2a2a, emissiveIntensity: 1.6}),
  off: mat(0x2a2f33, .5, .3),
};
const DOOR_Z = [-2.35, -0.78, 0.78, 2.35];
function destTexture(text) {
  const cv = document.createElement("canvas"); cv.width = 512; cv.height = 96;
  const c = cv.getContext("2d"); c.fillStyle = "#0b0f10"; c.fillRect(0, 0, 512, 96);
  c.fillStyle = "#ffb43a"; c.font = "bold 54px Arial, sans-serif"; c.textAlign = "center"; c.textBaseline = "middle";
  c.fillText(String(text || "").toUpperCase().slice(0, 18), 256, 50);
  const t = new THREE.CanvasTexture(cv); t.colorSpace = THREE.SRGBColorSpace; return t;
}
function makeCoach(id, c, n) {
  const g = trainGeoms(), cg = new THREE.Group();
  const add = (geo, m, x, y, z, ry = 0) => { const o = new THREE.Mesh(geo, m); o.position.set(x, y, z); o.rotation.y = ry; o.userData.train = id; cg.add(o); return o; };
  const body = add(g.body, TM.body, 0, 0, 0); body.castShadow = true;
  add(g.streak, TM.streak, 0, FLOOR + 0.62, 0);              // the Green Line's bright green streak
  add(g.thin, TM.thin, 0, FLOOR + 2.05, 0);
  const women = c + 1 === LAY.women_coach;
  // windows between doors, doors with their own windows (both sides: the boxes span the full width)
  const segs = [[-COACH_LEN / 2 + 0.55, DOOR_Z[0] - 0.36], [DOOR_Z[0] + 0.36, DOOR_Z[1] - 0.36], [DOOR_Z[1] + 0.36, DOOR_Z[2] - 0.36],
                [DOOR_Z[2] + 0.36, DOOR_Z[3] - 0.36], [DOOR_Z[3] + 0.36, COACH_LEN / 2 - 0.55]];
  for (const [a, b] of segs) { const w = add(g.win, TM.win, 0, FLOOR + 1.55, (a + b) / 2); w.scale.z = Math.max(0.1, (b - a) / 1.0); }
  for (const z of DOOR_Z) {
    add(g.door, women ? TM.doorWomen : TM.door, 0, FLOOR + 1.08, z);
    add(g.doorWin, TM.doorW, 0, FLOOR + 1.45, z);
  }
  add(g.skirt, TM.dark, 0, FLOOR - 0.2, 0);
  for (const bz of [-COACH_LEN / 2 + 1.25, COACH_LEN / 2 - 1.25]) {
    add(g.bogie, TM.dark, 0, 0.5, bz);
    for (const wz of [-0.55, 0.55]) for (const wx of [-0.72, 0.72]) { const w = add(g.wheel, TM.dark, wx, 0.38, bz + wz); w.rotation.z = Math.PI / 2; }
  }
  add(g.ac, TM.roof, 0, FLOOR + CH + 0.12, -1.6); add(g.ac, TM.roof, 0, FLOOR + CH + 0.12, 1.6);
  if (c < n - 1) add(g.gang, TM.dark, 0, FLOOR + CH * 0.45, -COACH_LEN / 2 - COACH_GAP / 2);
  return cg;
}
function makeCab(id) {          // driving cab: green-painted nose, dark windscreen, lights, destination display
  const g = trainGeoms(), cab = new THREE.Group();
  const add = (geo, m, x, y, z, rx = 0) => { const o = new THREE.Mesh(geo, m); o.position.set(x, y, z); o.rotation.x = rx; o.userData.train = id; cab.add(o); return o; };
  add(g.cab, TM.cab, 0, FLOOR + (CH - 0.25) / 2, 0.22);
  add(g.screen, TM.screen, 0, FLOOR + 2.0, 0.49, -0.18);
  const lights = [add(g.light, TM.off, -0.82, FLOOR + 0.75, 0.48), add(g.light, TM.off, 0.82, FLOOR + 0.75, 0.48)];
  const dest = add(g.dest, new THREE.MeshBasicMaterial({map: destTexture("")}), 0, FLOOR + 2.72, 0.48);
  return {cab, lights, dest};
}
function makeTrain(id, n) {
  const g = new THREE.Group(); g.userData.train = id;
  const coaches = [];
  for (let c = 0; c < n; c++) { const cg = makeCoach(id, c, n); g.add(cg); coaches.push(cg); }
  // a cab at each end (trains reverse at the terminals); front = coach 1 in the direction of travel
  const front = makeCab(id), rear = makeCab(id);
  coaches[0].add(front.cab); front.cab.position.z = COACH_LEN / 2;
  coaches[n - 1].add(rear.cab); rear.cab.position.z = -COACH_LEN / 2; rear.cab.rotation.y = Math.PI;
  scene.add(g);
  return {id, group: g, coaches, front, rear, dest: "", disp: null, srv: 0, vel: 0, polledAt: 0, dir: 0, data: null};
}
function setDest(T, text) {
  if (T.dest === text) return;
  T.dest = text;
  for (const cab of [T.front, T.rear]) { cab.dest.material.map.dispose(); cab.dest.material.map = destTexture(text); }
  T.front.lights.forEach(l => l.material = TM.head); T.rear.lights.forEach(l => l.material = TM.tail);
}
const tmpA = new THREE.Vector3();
function placeTrain(T) {
  if (T.disp == null) return;
  const dirSign = T.dir === 0 ? 1 : -1;
  const half = PITCH * T.coaches.length / 2;
  const sHead = sOfX(T.disp) + dirSign * half;
  T.coaches.forEach((cg, c) => {
    const s = sHead - dirSign * (c + 0.5) * PITCH;
    const {p, n} = frameAt(s);
    const q = p.addScaledVector(n, dirSign * TRACK_OFF);
    cg.position.set(q.x, q.y + 0.38, q.z);
    const ahead = frameAt(s + dirSign * 1.5).p.addScaledVector(n, dirSign * TRACK_OFF);
    tmpA.set(ahead.x, ahead.y + 0.38, ahead.z);
    cg.lookAt(tmpA);
  });
}
function trainMid(T) {
  const a = T.coaches[0].position, b = T.coaches[T.coaches.length - 1].position;
  return new THREE.Vector3((a.x + b.x) / 2, (a.y + b.y) / 2, (a.z + b.z) / 2);
}

// ---- labels (HTML: station name boards + one pill per train)
let stLabels = [];
function buildLabels() {
  const box = $("labels");
  stLabels = LAY.stations.map((st, i) => {
    const el = document.createElement("div"); el.className = "st-label" + (st.level === "underground" ? " ug" : "");
    el.innerHTML = esc(st.name) + (st.interchange ? `<span class="ic" style="background:${st.color}" title="${esc(st.interchange)}"></span>` : "");
    el.title = st.level === "underground" ? "Underground station" : "Elevated station";
    box.appendChild(el);
    const {p} = frameAt(ST_S[i]);
    const rank = (i === 0 || i === LAY.stations.length - 1) ? 0 : st.interchange ? 1 : 2;
    return {el, rank, pos: new THREE.Vector3(p.x, p.y + 9.2, p.z)};
  });
  if (LAY.beyond) for (const side of ["south", "north"]) {
    const b = LAY.beyond[side]; if (!b || b.shape.length < 2) continue;
    const el = document.createElement("div"); el.className = "st-label ghost";
    el.textContent = (side === "south" ? "Green Line to " : "Green Line to ") + b.to;
    box.appendChild(el);
    const pt = b.shape[Math.min(b.shape.length - 1, 14)];
    stLabels.push({el, rank: 3, pos: toV(pt[0], pt[1], DECK_Y + 3)});
  }
}
const proj = new THREE.Vector3();
function toScreen(v) {
  proj.copy(v).project(camera);
  if (proj.z > 1 || proj.z < -1) return null;
  return {x: (proj.x + 1) / 2 * host.clientWidth, y: (1 - proj.y) / 2 * host.clientHeight, d: camera.position.distanceTo(v)};
}
function setVis(el, on, x, y) {          // only touch the DOM when something changed (keeps fades smooth)
  const o = on ? "1" : "0";
  if (el.style.opacity !== o) el.style.opacity = o;
  if (on) { const l = x + "px", t = y + "px"; if (el.style.left !== l) el.style.left = l; if (el.style.top !== t) el.style.top = t; }
}
function updateLabels() {
  const placed = [];
  const overlaps = r => placed.some(o => r.x < o.x + o.w && r.x + r.w > o.x && r.y < o.y + o.h && r.y + r.h > o.y);
  const trains = [...TRAINS.values()].sort((a, b) => (b.id === follow) - (a.id === follow));
  for (const T of trains) {
    if (!T.pill) continue;
    T.pw = T.pw || T.pill.offsetWidth || 120;
    const sc = T.disp == null ? null : toScreen(trainMid(T).add(new THREE.Vector3(0, 5.2, 0)));
    if (!sc || sc.x < -50 || sc.x > host.clientWidth + 50 || sc.y < 10) { T.pill.style.pointerEvents = "none"; setVis(T.pill, false); continue; }
    const r = {x: sc.x - T.pw / 2, y: sc.y - 30, w: T.pw, h: 30};
    const show = T.id === follow || !overlaps(r);
    T.pill.style.pointerEvents = show ? "auto" : "none";
    setVis(T.pill, show, sc.x, sc.y);
    if (show) placed.push(r);
  }
  placed.length = 0;
  const order = stLabels.map(l => ({l, sc: toScreen(l.pos)})).filter(o => o.sc)
    .sort((a, b) => a.l.rank - b.l.rank || a.sc.d - b.sc.d);
  const shown = new Map();
  for (const {l, sc} of order) {
    if (sc.x < -60 || sc.x > host.clientWidth + 60 || sc.y < 20 || sc.y > host.clientHeight - 10) continue;
    l.w = l.w || l.el.offsetWidth || 100;
    for (const dy of [0, camMode === "whole" ? 58 : null]) {
      if (dy === null) break;
      const r = {x: sc.x - l.w / 2 - 4, y: sc.y + dy - 26, w: l.w + 8, h: 26};
      if (overlaps(r)) continue;
      placed.push(r); shown.set(l, [sc.x, sc.y + dy]);
      break;
    }
  }
  for (const l of stLabels) { const xy = shown.get(l); setVis(l.el, !!xy, xy && xy[0], xy && xy[1]); }
}

// ---- camera
let fly = null;
function flyTo(pos, target, dur = 1100) {
  fly = {fp: camera.position.clone(), ft: controls.target.clone(), tp: pos, tt: target, t0: performance.now(), dur};
}
function followView(T) {
  const m = trainMid(T), f = frameAt(sOfX(T.disp));
  const dirSign = T.dir === 0 ? 1 : -1;
  // beside and slightly behind the train, on the platform side, looking across at it
  const pos = m.clone().addScaledVector(f.tg, -dirSign * 20).addScaledVector(f.n, dirSign * 30);
  pos.y = m.y + 15;
  return {pos, target: m};
}
function wholeView() {
  // from the east, looking west: south on the left, north on the right (like the staff app's platform drawing).
  // Distance chosen so the whole line fits the screen width with a margin.
  const t = center.clone(); t.y = 0;
  const halfH = Math.atan(Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * camera.aspect);
  const D = (span * 0.56) / Math.tan(halfH), el = THREE.MathUtils.degToRad(38);
  return {pos: new THREE.Vector3(t.x, D * Math.sin(el), t.z + D * Math.cos(el)), target: t};
}
function setCity(show) { CITY.forEach(m => m.visible = show); if (mapGlow) mapGlow.visible = !show; $("legend").hidden = show || !LAY.real; }
function setFollow(id, fromClick) {
  follow = id; camMode = "follow"; setCity(true);
  const T = TRAINS.get(id);
  if (T && T.disp != null) { const v = followView(T); flyTo(v.pos, v.target); }
  $("camWhole").hidden = false; $("camFollow").hidden = true;
  $("faultTrain").textContent = id;
  resetBoard();
  if (fromClick) toast(`Following ${id}`);
  renderCards();
}
$("camWhole").onclick = () => { camMode = "whole"; setCity(false); const v = wholeView(); flyTo(v.pos, v.target, 1400); $("camWhole").hidden = true; $("camFollow").hidden = false; $("camFollow").textContent = `Follow ${follow}`; hideBoard(); };
$("camFollow").onclick = () => setFollow(follow);

const ray = new THREE.Raycaster(), mouse = new THREE.Vector2();
let downAt = null;
renderer.domElement.addEventListener("pointerdown", e => downAt = [e.clientX, e.clientY]);
renderer.domElement.addEventListener("pointerup", e => {
  if (!downAt || Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) > 5) return;
  const r = renderer.domElement.getBoundingClientRect();
  mouse.set((e.clientX - r.left) / r.width * 2 - 1, -(e.clientY - r.top) / r.height * 2 + 1);
  ray.setFromCamera(mouse, camera);
  const hit = ray.intersectObjects([...TRAINS.values()].map(T => T.group), true)[0];
  if (hit && hit.object.userData.train && hit.object.userData.train !== follow) setFollow(hit.object.userData.train, true);
});

// ---- animation loop
let lastF = performance.now();
function frame(now) {
  requestAnimationFrame(frame);
  const dt = Math.min(0.1, (now - lastF) / 1000); lastF = now;
  if (!LAY) return;
  const paused = !S || S.paused;
  for (const T of TRAINS.values()) {
    if (T.disp == null) continue;
    let pred = T.srv;
    if (!paused && T.vel) {
      pred = T.srv + T.vel * (now - T.polledAt) / 1000;
      const lim = T.dir === 0 ? Math.floor(T.srv + 1e-6) + 1 : Math.ceil(T.srv - 1e-6) - 1;
      pred = T.dir === 0 ? Math.min(pred, lim) : Math.max(pred, lim);
    }
    T.disp += (pred - T.disp) * (1 - Math.exp(-dt * 7));
    placeTrain(T);
  }
  if (fly) {
    const k = Math.min(1, (now - fly.t0) / fly.dur), e = k < .5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
    let tp = fly.tp, tt = fly.tt;
    if (camMode === "follow") { const T = TRAINS.get(follow); if (T && T.disp != null) { const v = followView(T); tp = v.pos; tt = v.target; } }
    camera.position.lerpVectors(fly.fp, tp, e); controls.target.lerpVectors(fly.ft, tt, e);
    if (k >= 1) fly = null;
  } else if (camMode === "follow") {
    const T = TRAINS.get(follow);
    if (T && T.disp != null) { const d = trainMid(T).sub(controls.target); camera.position.add(d); controls.target.add(d); }
  }
  controls.update();
  for (const m of PLAT_MATS) if (m && !m.color.equals(m.userData.want)) m.color.lerp(m.userData.want, Math.min(1, dt * 1.5));
  if (rainPts.visible) {
    const a = rainGeo.attributes.position, c = controls.target;
    const k = camMode === "whole" ? span / 160 : 1;
    rainPts.position.set(c.x, 0, c.z); rainPts.scale.set(k, 1, k);
    rainPts.material.size = camMode === "whole" ? 0.6 : 0.2; rainPts.material.opacity = camMode === "whole" ? 0.3 : 0.7;
    for (let i = 0; i < RAIN_N; i++) { let y = a.array[i * 3 + 1] - dt * 40; if (y < 0) y += 70; a.array[i * 3 + 1] = y; }
    a.needsUpdate = true;
  }
  // the sun's shadow box follows what you look at; in the whole-line view it covers the whole line
  const wide = camMode === "whole" ? span * 0.65 : 90;
  if (sun.shadow.camera.right !== wide) { const sc = sun.shadow.camera; sc.left = sc.bottom = -wide; sc.right = sc.top = wide; sc.far = wide * 4 + 200; sc.updateProjectionMatrix(); }
  sun.target.position.copy(controls.target); sun.position.copy(controls.target).add(SUN_OFF.clone().multiplyScalar(camMode === "whole" ? 3 : 1));
  renderer.render(scene, camera);
  updateLabels();
}

// ======================================================================= state -> scene + cards
function onState(prev) {
  for (const tr of S.trains) {
    let T = TRAINS.get(tr.id);
    if (!T) {
      T = makeTrain(tr.id, tr.coaches.length); TRAINS.set(tr.id, T);
      const el = document.createElement("div"); el.className = "tr-pill";
      el.onclick = () => setFollow(tr.id, true);
      $("labels").appendChild(el); T.pill = el;
    }
    const now = performance.now();
    if (T.disp == null || tr.direction !== T.dir || Math.abs(tr.x - T.disp) > 1.5) { T.disp = tr.x; T.vel = 0; }
    else if (tr.state === "running" && T.data && T.data.state === "running" && now > T.polledAt) {
      const v = (tr.x - T.srv) / ((now - T.polledAt) / 1000);
      T.vel = Number.isFinite(v) ? T.vel * 0.5 + v * 0.5 : 0;
    } else if (tr.state !== "running") T.vel = 0;
    T.srv = tr.x; T.dir = tr.direction; T.polledAt = now; T.data = tr;
    setDest(T, tr.heading);
    const late = tr.delay >= 1;
    T.pill.className = "tr-pill" + (tr.fault ? " fault" : late ? " late" : "") + (tr.id === follow ? " me" : "");
    const txt = `${tr.id} · ` + (tr.fault ? `⚠ ${faultName(tr.fault_kind)}` : tr.state === "boarding" ? "boarding" :
      tr.state === "turning" ? "turning round" : late ? `${tr.delay.toFixed(1)} min late` : "on time");
    if (T.pill.textContent !== txt) { T.pill.textContent = txt; T.pw = 0; }
  }
  setPeople(S.platforms);
  for (const d of S.demand || []) if (PLAT_MATS[d.id]) PLAT_MATS[d.id].userData.want = DEMAND_COL[d.level] || DEMAND_COL.low;
  rainPts.visible = S.rain > 0;
  rainGeo.setDrawRange(0, S.rain === 2 ? RAIN_N : RAIN_N * 0.45);
  const sky = S.rain ? SKY_RAIN : SKY;
  scene.background.lerp(sky, 1); scene.fog.color.copy(sky);
  if (!prev && camMode === "follow") { const T = TRAINS.get(follow); if (T) { const v = followView(T); camera.position.copy(v.pos); controls.target.copy(v.target); } $("loading").style.opacity = 0; setTimeout(() => $("loading").remove(), 500); }
  renderToolbar(); renderCards(); renderDrawer(); boardTick(prev);
}

function faultName(k) { return (META.fault_kinds[k || "generic"] || META.fault_kinds.generic).label; }
function faultIcon(k) { return (META.fault_kinds[k || "generic"] || META.fault_kinds.generic).icon; }

function renderToolbar() {
  const stopped = S.live ? S.line_held : S.paused;
  $("play").textContent = stopped ? "▶" : "⏸";
  $("play").classList.toggle("warn", stopped || !!S.pending);
  $("play").title = S.live ? (stopped ? "Let the trains go" : "Hold the trains (the clock keeps running)") : stopped ? "Play" : "Pause";
  if (document.activeElement !== $("speed")) $("speed").value = S.speed;
  $("rain").textContent = ["🌧 Rain: off", "🌧 Rain", "⛈ Heavy rain"][S.rain];
  $("rain").classList.toggle("on", S.rain > 0);
  $("fest").textContent = S.festival ? `🎉 ${S.event_name || "Festival"}: on` : "🎉 Festival: off";
  $("fest").classList.toggle("on", !!S.festival);
  const anyFault = S.trains.some(t => t.fault);
  $("faultBtn").classList.toggle("bad", anyFault);
  const me = S.trains.find(t => t.id === follow);
  $("faultClear").hidden = !(me && me.fault);
  $("clock").textContent = S.clock;
  let sub;
  if (S.live) {
    sub = S.line_held ? "live IST · trains held, delay counting"
      : S.pending ? `live IST · ${S.pending.train} waiting at ${S.pending.station}, delay counting`
      : S.waiting_resume ? `live IST · ${S.waiting_resume} held, delay counting`
      : S.behind > 0.3 ? `live IST · ${S.behind.toFixed(1)} min behind, catching up` : "live IST";
  } else sub = S.pending ? "waiting for boarding" : S.paused ? "paused" : S.speed;
  $("clockSub").textContent = sub + ` · ${S.day} · train every ${Math.round(S.headway)} min`;
}

let sent = null;   // {until, title, text}
function renderCards() {
  if (!S) return;
  const tr = S.trains.find(t => t.id === follow) || S.trains[0];
  if (!tr) return;
  // card 1: followed train
  $("c1").classList.toggle("fault", tr.fault);
  const where = tr.state === "running" && tr.next ? `${esc(tr.station)} → ${esc(tr.next)}` :
    tr.state === "turning" ? `Turning round at ${esc(tr.station)}` : `At ${esc(tr.station)}`;
  $("c1").querySelector(".lbl").textContent = `FOLLOWING ${tr.id} · towards ${tr.heading}`.toUpperCase();
  $("c1Where").innerHTML = where;
  $("c1Delay").innerHTML = tr.fault ? `<span class="red">${faultIcon(tr.fault_kind)} ${esc(faultName(tr.fault_kind))}: stopped${tr.fault_left != null ? ` · ${Math.ceil(tr.fault_left)} min left` : ""}</span>` :
    tr.delay >= 1 ? `<span class="amber">${tr.delay.toFixed(1)} min late now</span>` : `<span class="green">On time now</span>`;
  // card 2: ML forecast
  $("c2End").textContent = tr.end_station ? `· AT ${tr.end_station.toUpperCase()}` : "";
  if (tr.predicted_end == null) { $("c2Pred").textContent = "–"; $("c2Why").textContent = tr.state === "turning" ? "New forecast when the next trip starts" : "Forecast after the next departure"; }
  else {
    const p = Math.max(0, tr.predicted_end);
    $("c2Pred").innerHTML = p < 0.5 ? `<span class="green">On time</span>` : `<span class="${p >= 3 ? "amber" : ""}">+${p.toFixed(1)} min</span> <small style="font-size:16px;font-weight:400" class="muted">at trip end</small>`;
    const w = (tr.why || []).slice(0, 2);
    $("c2Why").innerHTML = w.length ? w.map(x => `${x.icon} ${esc(x.text)} <b>+${x.minutes.toFixed(1)}</b>`).join(" · ") : "No cause adds more than 0.2 min";
  }
  // card 3: the line / sent to app
  const c3 = $("c3");
  if (sent && performance.now() < sent.until) {
    c3.classList.add("sent");
    $("c3Lbl").textContent = "SENT TO APP ✓";
    $("c3Main").innerHTML = esc(sent.title);
    $("c3Sub").innerHTML = sent.text;
  } else {
    c3.classList.remove("sent");
    $("c3Lbl").textContent = "THE LINE";
    const L = lineStatus;
    if (L) {
      $("c3Main").innerHTML = `<span class="${L.level === "good" ? "green" : L.level === "disrupted" ? "red" : "amber"}">${esc(L.text)}</span>`;
      const late = L.trains.filter(t => t.delay >= 1).length;
      $("c3Sub").textContent = `${L.trains.length} trains · ${late ? late + " late" : "all on time"}` + (L.conditions.length ? " · " + L.conditions.map(c => c.text).join(", ") : "");
    }
  }
}

// line status as the app sees it (same endpoint the app reads)
let lineStatus = null;
async function pollLine() { try { lineStatus = await api("/api/app/status"); renderCards(); } catch (e) {} }

// after a change: show what the APP now shows (read back from the app's own endpoints)
async function confirmSent(what) {
  sent = {until: performance.now() + 7000, title: what, text: "updating…"};
  renderCards();
  await new Promise(r => setTimeout(r, 600));
  try {
    const st = await api("/api/app/status"); lineStatus = st;
    const t = st.trains.find(x => x.train === follow) || st.trains[0];
    const why = (t.why || []).slice(0, 2).map(w => `${w.icon} ${esc(w.text)} +${w.minutes.toFixed(1)}`).join(" · ");
    sent.text = `App shows ${t.train}: ${t.cause.icon} ${esc(t.cause.text)}` + (t.predicted_end != null ? ` · +${Math.max(0, t.predicted_end).toFixed(1)} min at ${esc(t.end_station)}` : "") + (why ? `<br>${why}` : "");
    sent.until = performance.now() + 6000;
  } catch (e) { sent.text = "Sent"; }
  renderCards();
}

async function act(path, body, what) {
  try { await api(path, body); await poll(); if (what) confirmSent(what); }
  catch (e) { toast(e.message); }
}

// ======================================================================= toolbar
$("play").onclick = () => {
  if (S.live) {
    // real clock: ⏸ stops the trains, not time; the minutes they stand still are delay
    if (!S.line_held && B.result && S.waiting_resume) return resumeAfterBoard();
    return act("/api/sim/speed", {paused: !S.line_held}, S.line_held ? "Trains moving again" : "Trains held: the clock keeps running, so they're getting late");
  }
  if (S.pending) return toast(`${S.pending.train} is waiting at ${S.pending.station}: press Board first`);
  if (B.result) return resumeAfterBoard();
  act("/api/sim/speed", {paused: !S.paused});
};
$("speed").onchange = e => {
  if (e.target.value === "live") { resetBoard(); act("/api/sim/speed", {speed: "live"}, "Live: running on the real IST clock"); }
  else act("/api/sim/speed", {speed: e.target.value});
};
$("rain").onclick = () => { const r = (S.rain + 1) % 3; act("/api/sim/conditions", {rain: r}, ["Rain stopped", "Rain started", "Heavy rain"][r]); };
$("fest").onclick = () => act("/api/sim/conditions", {festival: !S.festival, event_name: S.event_name || "Festival"}, S.festival ? "Festival off" : `${S.event_name || "Festival"} crowds on`);
$("restart").onclick = $("restart2").onclick = () => {
  resetBoard();
  if ($("startHour").value === "live" || (S.live && $("startHour").value === "")) return act("/api/sim/speed", {speed: "live"}, "Restarted at the present IST time");
  const h = +$("startHour").value || S.start_hour;
  act("/api/sim/reset", {start_hour: h}, `Restarted at ${String(h).padStart(2, "0")}:00`);
};
$("faultBtn").onclick = e => { e.stopPropagation(); $("faultMenu").hidden = !$("faultMenu").hidden; };
document.addEventListener("click", e => { if (!e.target.closest(".pop-wrap")) $("faultMenu").hidden = true; });
$("faultDur").onclick = e => { const b = e.target.closest("button"); if (!b) return; UI.faultMin = b.dataset.min === "typical" ? "typical" : b.dataset.min ? +b.dataset.min : null; [...$("faultDur").children].forEach(x => x.classList.toggle("on", x === b)); };
$("faultGo").onclick = () => {
  $("faultMenu").hidden = true;
  const body = {train: follow, kind: UI.faultKind};
  if (UI.faultMin === "typical") body.typical = true; else if (UI.faultMin) body.minutes = UI.faultMin;
  act("/api/sim/hold", body, `${faultName(UI.faultKind)} on ${follow}` + (UI.faultMin === "typical" ? "" : UI.faultMin ? ` (${UI.faultMin} min)` : ""));
};
$("faultClear").onclick = () => { $("faultMenu").hidden = true; act("/api/sim/hold", {train: follow, resume: true}, `${follow} fault cleared`); };

// ======================================================================= drawer
$("moreBtn").onclick = () => { $("drawer").classList.add("open"); $("drawer").setAttribute("aria-hidden", "false"); loadOfflineAcc(); };
$("drawerClose").onclick = () => { $("drawer").classList.remove("open"); $("drawer").setAttribute("aria-hidden", "true"); };
function segOn(id, val, attr) { [...$(id).querySelectorAll("button")].forEach(b => b.classList.toggle("on", String(b.dataset[attr]) === String(val))); }
$("boardMode").onclick = e => {
  const b = e.target.closest("button"); if (!b) return;
  UI.mode = b.dataset.mode; localStorage.setItem("np.boardMode2", UI.mode); resetBoard(); renderDrawer();
};
$("boardOn").onchange = e => { UI.boardOn = e.target.checked; localStorage.setItem("np.boardOn", UI.boardOn ? "1" : "0"); resetBoard(); };
$("every").onchange = e => act("/api/sim/manual", {every: e.target.checked}, e.target.checked ? "Every train pauses at every stop" : "Trains run without pausing");
$("daySeg").onclick = e => { const b = e.target.closest("button"); if (b) act("/api/sim/conditions", {day: b.dataset.day}, `${b.textContent}: real ridership + timetable`); };
$("surge").onclick = e => { const b = e.target.closest("button"); if (b) act("/api/sim/conditions", {surge: +b.dataset.v}, `Crowd level ${b.textContent}`); };
document.querySelectorAll("[data-pax]").forEach(b => b.onclick = () =>
  act("/api/sim/passengers", {station: +$("paxSt").value, direction: +$("paxDir").value, count: +b.dataset.pax},
      `+${b.dataset.pax} people at ${LAY.stations[+$("paxSt").value].name}`));
function renderDrawer() {
  segOn("boardMode", UI.mode, "mode");
  $("boardModeHint").textContent = UI.mode === "run" ? "Your numbers go in when the doors close. The simulation never pauses."
    : "The followed train stops at every station and waits for you: set the numbers, press Board, then Resume.";
  $("boardOn").checked = UI.boardOn;
  $("every").checked = !!S.manual_every;
  segOn("surge", S.surge, "v");
  segOn("daySeg", S.day, "day");
  const evBox = $("events");
  if (!evBox.dataset.built) {
    evBox.dataset.built = 1;
    evBox.innerHTML = S.events.map(e => `<button class="evb" data-ev="${e.key}"><span>${e.icon} <b>${esc(e.name)}</b></span><small>${esc(e.station)} · ${String(e.hours[0]).padStart(2, "0")}:00–${String(e.hours[1]).padStart(2, "0")}:00</small></button>`).join("");
    evBox.onclick = ev => {
      const b = ev.target.closest("[data-ev]"); if (!b) return;
      const on = S.event === b.dataset.ev, e = S.events.find(x => x.key === b.dataset.ev);
      act("/api/sim/conditions", {event: on ? "" : e.key}, on ? `${e.name} over` : `${e.name} at ${e.station}`);
    };
  }
  [...evBox.children].forEach(b => b.classList.toggle("on", b.dataset.ev === S.event));
  const ld = $("lineDelays");
  if (!ld.dataset.built) {
    ld.dataset.built = 1;
    ld.innerHTML = S.stations.filter(s => s.interchange).map(s => `<div class="ld"><span><span class="sw" style="background:${s.color}"></span>${esc(s.interchange)} at ${esc(s.name)}</span>
      <div class="seg" data-ld="${s.id}">${[0, 5, 10, 15].map(v => `<button data-v="${v}">${v ? "+" + v : "On time"}</button>`).join("")}</div></div>`).join("");
    ld.querySelectorAll("[data-ld]").forEach(g => g.onclick = e => {
      const b = e.target.closest("button"); if (!b) return;
      const st = S.stations[+g.dataset.ld];
      act("/api/sim/conditions", {line_delay: {[g.dataset.ld]: +b.dataset.v}}, `${st.interchange} at ${st.name}: ` + (+b.dataset.v ? `+${b.dataset.v} min` : "on time"));
    });
  }
  ld.querySelectorAll("[data-ld]").forEach(g => [...g.children].forEach(b => b.classList.toggle("on", +b.dataset.v === Math.round(S.line_delay[g.dataset.ld] || 0))));
  if (!$("startHour").options.length) {
    $("startHour").add(new Option("Now (live IST)", "live"));
    for (let h = 5; h <= 22; h++) $("startHour").add(new Option(`${String(h).padStart(2, "0")}:00`, h));
    LAY.stations.forEach(s => $("paxSt").add(new Option(s.name, s.id)));
    $("startHour").value = S.live ? "live" : S.start_hour;
  }
  if (!$("drawer").classList.contains("open")) return;
  const A = S.accuracy || {};
  $("acc").innerHTML = (A.n ? `<div><span>Live: forecasts checked</span><b>${A.n}</b></div>
    <div><span>Live error, model</span><b>${A.model_mae} min</b></div><div><span>Live error, "stays as late as now"</span><b>${A.baseline_mae} min</b></div>
    <div><span>Model within 1 min</span><b>${A.model_within_1}%</b></div>` : `<div class="muted">Live check starts once trains reach the stations they were forecast for.</div>`) + (offAcc || "");
  $("log").innerHTML = S.log.map(l => `<li class="${l.kind === "fault" ? "fault" : ""}"><time>${esc(l.at)}</time><span>${esc(l.text)}</span></li>`).join("");
}
let offAcc = "";
async function loadOfflineAcc() {
  if (offAcc) return;
  try {
    const a = await api("/api/model/accuracy"), ev = a.offline.evaluation || {}, oc = a.offline.occupancy_eval || {};
    const rows = [];
    const pick = (o, path) => path.split(".").reduce((x, k) => x && x[k], o);
    const t = pick(ev, "locked_test");
    if (t && t.model_mae != null) rows.push(`<div><span>Locked test set: model / baseline</span><b>${(+t.model_mae).toFixed(2)} / ${(+t.baseline_mae).toFixed(2)} min</b></div>`);
    const u = pick(ev, "unseen_combination");
    if (u && u.model_mae != null) rows.push(`<div><span>Unseen combination: model / baseline</span><b>${(+u.model_mae).toFixed(2)} / ${(+u.baseline_mae).toFixed(2)} min</b></div>`);
    const cc = pick(oc, "crowded_coaches_only");
    if (cc) rows.push(`<div><span>Crowded coach count error: model / raw sensor</span><b>${(+cc.model_mae_people).toFixed(1)} / ${(+cc.raw_sensor_mae_people).toFixed(1)} people</b></div>`);
    try {
      const dm = await api("/api/app/demand");
      rows.push(`<div><span>Next-hour demand error (real ridership, Sep 15-30): model / same hour last week</span><b>${dm.model.test_error_pct}% / ${dm.model.baseline_same_hour_last_week_pct}%</b></div>`);
    } catch (e) {}
    offAcc = rows.length ? `<div class="muted" style="margin-top:8px">Offline (results/):</div>` + rows.join("") : "";
    renderDrawer();
  } catch (e) {}
}

// ======================================================================= coach boarding panel
const B = {key: null, board: [], alight: [], load: [], touched: false, dismissed: null, shownKey: null, sendT: null,
           asked: null, lastMoveSeen: {}, submitting: false, result: null};
function resetBoard() { B.key = null; B.touched = false; B.result = null; hideBoard(); }
function hideBoard() { const el = $("board"); if (!el.hidden) { el.classList.add("hide"); setTimeout(() => { if (el.classList.contains("hide")) el.hidden = true; }, 360); } }
function showBoard() { const el = $("board"); el.hidden = false; requestAnimationFrame(() => el.classList.remove("hide")); }

function boardTick(prev) {
  const tr = S.trains.find(t => t.id === follow);
  // a door closing on the followed train after the panel was up -> the 3-step strip
  for (const t of S.trains) {
    const lm = t.last_move, seen = B.lastMoveSeen[t.id];
    if (lm && seen !== undefined && lm.t > seen && t.id === follow && B.shownKey && B.shownKey.split("|")[2] == lm.station_id) {
      B.shownKey = null; hideBoard(); showStrip(lm, t);
    }
    if (lm) B.lastMoveSeen[t.id] = lm.t;
  }
  // "stop at every station": ask the followed train to wait at its next stop (in any camera view)
  if (UI.mode === "wait" && tr && UI.boardOn && !S.pending && tr.state === "running" && !tr.board_next && !tr.fault && tr.plan) {
    const k = `${tr.id}|${tr.trip}|${tr.plan.station_id}`;
    if (B.asked !== k) { B.asked = k; api("/api/sim/manual", {next_train: tr.id}).catch(() => {}); }
  }
  // after Board the simulation stays paused on the result until you press Resume (or ▶)
  if (B.result) {
    const still = S.live ? S.waiting_resume === B.result.train : S.paused;
    if (!still && !B.submitting) { B.result = null; return hideBoard(); }
    if (S.live) renderBoard();          // keep the "minutes late" line ticking
    return;
  }
  if ((!UI.boardOn || camMode !== "follow") && !S.pending) return hideBoard();
  // which train/stop gets the panel: a train waiting for boarding always does (the sim is paused)
  let t = tr, plan = tr && tr.plan;
  if (S.pending) { t = S.trains.find(x => x.id === S.pending.train); plan = t && t.plan; }
  const open = plan && (plan.phase === "waiting" || (UI.mode === "run" && (plan.phase === "doors_open" || (plan.phase === "approaching" && plan.progress >= 0.4))));
  if (!open) { if (B.key && !B.submitting) { B.key = null; } return hideBoard(); }
  const key = `${t.id}|${t.trip}|${plan.station_id}`;
  if (B.dismissed === key && plan.phase !== "waiting") return hideBoard();
  if (key !== B.key) {
    B.key = key; B.touched = false; B.board = [...plan.board]; B.alight = [...plan.alight];
    B.suggest = {board: [...plan.board], alight: [...plan.alight]};
  }
  if (!B.touched) { B.board = [...plan.board]; B.alight = [...plan.alight]; B.suggest = {board: [...plan.board], alight: [...plan.alight]}; }
  B.load = plan.load; B.plan = plan; B.train = t.id;
  B.shownKey = key;
  renderBoard();
  showBoard();
}

// what actually happens at the doors: the same limits the server applies (live_sim._clip_moves)
function coachAfter(c) {
  const cap = LAY.cap, load = B.load[c] || 0;
  const off = Math.min(load, Math.max(0, B.alight[c] || 0));
  const want = Math.max(0, B.board[c] || 0), on = Math.min(want, Math.max(0, cap - (load - off)));
  return {off, on, want, after: load - off + on};
}
function renderBoard() {
  const p = B.plan, cap = LAY.cap, n = B.board.length, R = B.result;
  $("board").classList.toggle("done", !!R);
  $("bRes").hidden = !R;
  if (R) {
    $("bTitle").textContent = `${R.train} at ${R.station}`;
    const rt = S.trains.find(x => x.id === R.train);
    $("bSub").textContent = S.live ? `· doors closed · clock running${rt && rt.delay >= 0.5 ? `: ${rt.delay.toFixed(1)} min late` : ""}` : "· doors closed · simulation paused";
    $("bDone").textContent = "▶ Resume";
    $("bRes").innerHTML = `<span class="ok">Sent to app ✓</span> App → Coaches → On board now: ` +
      R.model.map((m, c) => `C${c + 1} <b>${m.pct}%</b>`).join(" · ") +
      (R.next_station && R.next_pct ? `<br>Forecast in the app for ${esc(R.next_station)} (after people get off there): ` +
        R.next_pct.map((v, c) => `C${c + 1} ${v}%`).join(" · ") : "");
    [...$("bRows").children].forEach((r, c) => {
      const truePct = Math.round(R.true[c] / cap * 100), app = R.model[c].pct;
      const fill = r.querySelector(".fill"); fill.className = "fill" + (truePct >= 60 ? " high" : truePct >= 30 ? " med" : "");
      fill.querySelector("i").style.width = Math.min(100, truePct) + "%";
      r.querySelector(".pct").innerHTML = `${R.true[c]} on board · ${truePct}% → app <b>${app}%</b>`;
    });
    return;
  }
  $("bTitle").textContent = `${B.train} ${p.phase === "approaching" ? "arriving at" : "at"} ${p.station}`;
  const lt = S.trains.find(x => x.id === B.train);
  $("bSub").textContent = p.phase === "waiting" ? `· stopped · ${B.touched ? "your numbers" : "suggested numbers"} · press Board when ready` +
      (S.live ? ` · clock running${lt && lt.delay >= 0.5 ? `: ${lt.delay.toFixed(1)} min late` : ""}` : "")
    : p.phase === "doors_open" ? `· doors open${p.custom || B.touched ? " · your numbers" : " · suggested numbers"}` : `· set people for this stop${B.touched ? " · your numbers" : ""}`;
  $("bDone").textContent = p.phase === "waiting" ? "Board & close doors" : "Done";
  const rows = $("bRows");
  if (rows.children.length !== n) {
    rows.innerHTML = Array.from({length: n}, (_, c) => `<div class="brow" data-c="${c}">
      <div class="cn">Coach ${c + 1}${c + 1 === LAY.women_coach ? "<small>♀ women only</small>" : ""}<small class="hd" hidden>⏱ holds the doors</small></div>
      <div class="num"><span class="k">On</span><button data-d="-10" data-f="board" aria-label="fewer on">−</button><input data-f="board" inputmode="numeric"><button data-d="10" data-f="board" aria-label="more on">+</button></div>
      <div class="num"><span class="k">Off</span><button data-d="-10" data-f="alight" aria-label="fewer off">−</button><input data-f="alight" inputmode="numeric"><button data-d="10" data-f="alight" aria-label="more off">+</button></div>
      <div><div class="fill"><i></i></div><div class="pct"></div></div></div>`).join("");
  }
  [...rows.children].forEach((r, c) => {
    for (const f of ["board", "alight"]) { const inp = r.querySelector(`input[data-f="${f}"]`); if (document.activeElement !== inp) inp.value = B[f][c]; }
    const m = coachAfter(c), pct = Math.round(m.after / cap * 100);
    const fill = r.querySelector(".fill"); fill.className = "fill" + (pct >= 60 ? " high" : pct >= 30 ? " med" : "");
    fill.querySelector("i").style.width = Math.min(100, pct) + "%";
    r.querySelector(".pct").innerHTML = `${m.after} on board · ${pct}%` + (m.on < m.want ? `<br><span class="cut">full: only ${m.on} of ${m.want} fit</span>` : "");
    r.classList.toggle("holds", B.plan.door_coach === c + 1);
    const hd = r.querySelector(".hd"); if (hd) hd.hidden = B.plan.door_coach !== c + 1;
  });
}
function touched() {
  B.touched = true; renderBoard();
  if (B.plan && B.plan.phase !== "waiting") { clearTimeout(B.sendT); B.sendT = setTimeout(sendPlan, 250); }
}
async function sendPlan() {
  const want = B.plan && B.plan.station;
  try {
    const r = await api("/api/sim/plan", {train: B.train, board: B.board, alight: B.alight});
    if (want && r.station !== want) toast(`The doors had already closed at ${want}: your numbers go in at ${r.station}`);
  } catch (e) { toast(e.message); }
}
$("bRows").addEventListener("click", e => {
  const b = e.target.closest("button[data-d]"); if (!b) return;
  const c = +b.closest(".brow").dataset.c, f = b.dataset.f;
  B[f][c] = Math.max(0, B[f][c] + +b.dataset.d); touched();
});
$("bRows").addEventListener("input", e => {
  const inp = e.target.closest("input"); if (!inp) return;
  const c = +inp.closest(".brow").dataset.c, v = parseInt(inp.value.replace(/\D/g, ""), 10);
  B[inp.dataset.f][c] = Number.isFinite(v) ? v : 0; touched();
});
document.querySelectorAll("[data-preset]").forEach(b => b.onclick = () => {
  const cap = LAY.cap, pr = b.dataset.preset;
  if (pr === "suggested") { B.board = [...B.suggest.board]; B.alight = [...B.suggest.alight]; }
  else {
    const fillTo = pr === "rush" ? 0.85 : 1.0;
    B.board = B.load.map((l, c) => Math.max(0, Math.round(cap * fillTo * (c + 1 === LAY.women_coach ? 0.8 : 1) - (l - B.alight[c]))));
    if (pr === "festival") B.alight = B.alight.map(a => Math.round(a * 1.3));
  }
  touched();
});
$("bDone").onclick = async () => {
  if (B.result) return resumeAfterBoard();
  if (B.plan && B.plan.phase === "waiting") return submitWait();
  if (B.touched) { clearTimeout(B.sendT); await sendPlan(); toast(`${B.train} at ${B.plan.station}: your numbers go in when the doors close`); }
  B.dismissed = B.key; hideBoard();
};
async function submitWait() {
  if (B.submitting) return;
  B.submitting = true;
  try {
    const r = await api("/api/sim/board", {board: B.board, alight: B.alight});
    B.dismissed = B.key; B.shownKey = null;
    B.result = r;                     // stay paused and show what the app received until you press Resume
    renderBoard(); showBoard();
    await poll();
  } catch (e) { toast(e.message); }
  B.submitting = false;
}
async function resumeAfterBoard() {
  B.result = null; hideBoard();
  try { await api("/api/sim/resume", {}); } catch (e) { toast(e.message); }
  poll();
}

let stripT = [];
function showStrip(lm, t) {
  stripT.forEach(clearTimeout); stripT = [];
  const el = $("strip");
  const model = lm.model || (t && t.coaches.map(c => c.estimated));
  $("s1v").textContent = lm.sensor.join(" · ");
  $("s2v").textContent = model && model[0] != null ? model.join(" · ") : "…";
  $("s3v").textContent = lm.app_pct ? `App: ${lm.app_pct.map((v, c) => `C${c + 1} ${v}%`).join(" · ")}` : `Coaches page + trip planner (${lm.station})`;
  ["s1", "s2", "s3"].forEach(s => $(s).classList.remove("on"));
  el.hidden = false; el.classList.remove("hide");
  stripT.push(setTimeout(() => $("s1").classList.add("on"), 50));
  stripT.push(setTimeout(() => { $("s2").classList.add("on"); if (!(model && model[0] != null)) { const tt = S.trains.find(x => x.id === (t && t.id)); if (tt) $("s2v").textContent = tt.coaches.map(c => c.estimated ?? "–").join(" · "); } }, 800));
  stripT.push(setTimeout(() => $("s3").classList.add("on"), 1600));
  stripT.push(setTimeout(() => el.classList.add("hide"), 3600));
  stripT.push(setTimeout(() => { el.hidden = true; }, 4000));
}

// ======================================================================= polling
let polling = false;
async function poll() {
  if (polling) return; polling = true;
  try { const prev = S; S = await api("/api/sim/state"); onState(prev); }
  catch (e) { $("clockSub").textContent = "can't reach the server"; }
  finally { polling = false; }
}

async function boot() {
  try { [LAY, META] = await Promise.all([api("/api/sim/layout"), api("/api/meta")]); }
  catch (e) { $("loading").textContent = "Can't reach the NammaPrayana server. Is python run.py running?"; return; }
  $("faultKinds").innerHTML = Object.entries(META.fault_kinds).filter(([k]) => !["generic", "hold", "boarding"].includes(k))
    .map(([k, v]) => `<button data-k="${k}" class="${k === UI.faultKind ? "on" : ""}">${v.icon} ${esc(v.label.replace(/^Train |^Passenger /, "").replace(/^./, c => c.toUpperCase()))}</button>`).join("");
  $("faultKinds").onclick = e => { const b = e.target.closest("button"); if (!b) return; UI.faultKind = b.dataset.k; [...$("faultKinds").children].forEach(x => x.classList.toggle("on", x === b)); };
  resize();
  buildScene();
  await poll();
  pollLine();
  setInterval(poll, 500);
  setInterval(pollLine, 3000);
  setInterval(() => { if (sent && performance.now() > sent.until) { sent = null; renderCards(); } }, 1000);
  requestAnimationFrame(frame);
}
boot();
