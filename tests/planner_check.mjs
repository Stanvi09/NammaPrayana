// Optional check of the on-phone trip planner (needs Node.js):  node tests/planner_check.mjs
import fs from "fs";
const root = new URL("..", import.meta.url).pathname.replace(/\/$/, "").replace(/^\/([A-Za-z]:)/, "$1");
const N = await import(new URL("../web/app/network.js", import.meta.url));
const data = JSON.parse(fs.readFileSync(root + "/data/network.json", "utf8"));
await N.loadNetwork(async () => ({ok: true, json: async () => data}));
const d = new Date(2026, 10, 26);   // Thu 26 Nov 2026
const hm = m => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(Math.floor(m % 60)).padStart(2, "0")}`;
const show = (label, r) => {
  if (r.error) return console.log(label, "->", r.error, r.first && hm(r.first));
  const b = r.best;
  console.log(label, "| leave", hm(b.leave), "board", hm(b.board), "arrive", hm(b.arrive), "| ride", Math.round(b.ride), "min,", b.changes, "changes, ₹" + b.fare, "card ₹" + b.card, "| crowd", b.crowd?.level, "| late:", r.late);
  b.legs.forEach(l => console.log("     ", l.line, "→", l.headsign, ":", N.station(l.from).name, hm(l.dep), "→", N.station(l.to).name, hm(l.arr), `(${l.stops} stops)`));
  console.log("      next:", r.next.map(x => hm(x.board)).join(", "), "| earlier:", r.earlier && hm(r.earlier.board));
};
const t0 = performance.now();
show("Jayanagar→Majestic by 18:00", N.planTrip(d, 16 * 60 + 50, {from: "JYN", to: "KGWA", mode: "arrive", time: 18 * 60, walk: 10}));
show("Whitefield→Electronic City leave 09:00", N.planTrip(d, 8 * 60, {from: "WHTM", to: "ETCT", mode: "depart", time: 9 * 60, walk: 5}));
show("Banashankari→Indiranagar by 09:30", N.planTrip(d, 8 * 60, {from: "BSNK", to: "IDN", mode: "arrive", time: 9 * 60 + 30, walk: 0}));
show("Madavara→Silk Institute leave 23:30", N.planTrip(d, 23 * 60 + 30, {from: "BIET", to: "APTS", mode: "depart", time: 23 * 60 + 30, walk: 0}));
show("Majestic→Majestic", N.planTrip(d, 600, {from: "KGWA", to: "KGWA", mode: "depart", time: 600, walk: 0}));
console.log("ms:", Math.round(performance.now() - t0), "| sunday services:", [...N.servicesOn(new Date(2026, 10, 29))], "| Green every", N.lineService(d, "GREEN", 9 * 60).every, "min at 9:00, first", hm(N.lineService(d, "GREEN", 540).first));
