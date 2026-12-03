// NammaPrayana web app: passenger app + metro staff portal.
// Live train data comes from the NammaPrayana server (/api/*), which reads ONLY the data feed (fed by the
// simulation today, by BMRCL systems later). People data (logins, complaints, announcements) is in Firebase.
import { createStore } from "./store.js";
import { FESTIVALS } from "./festivals.js";
import { icon, iconFor, LOGO } from "./icons.js";
import { t, lang, setLang, KN_STATIONS, knCause, knFault } from "./i18n.js";
import * as NW from "./network.js";

// ============================================================ helpers
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const api = async (path, body) => {
  const r = await fetch(path, body ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {});
  if (!r.ok) { let m = r.status; try { m = (await r.json()).detail; } catch (e) {} throw new Error(typeof m === "string" ? m : JSON.stringify(m)); }
  return r.json();
};
const LS = {
  get(k, d) { try { const v = localStorage.getItem("np_" + k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem("np_" + k, JSON.stringify(v)); } catch (e) {} },
};
const toMin = s => { const [h, m] = String(s).split(":").map(Number); return h * 60 + m; };
const hhmm = m => { m = ((Math.round(m) % 1440) + 1440) % 1440; return String(Math.floor(m / 60)).padStart(2, "0") + ":" + String(m % 60).padStart(2, "0"); };
const ymd = d => d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
const locale = () => lang() === "kn" ? "kn-IN" : "en-IN";
const ago = ms => { const s = (Date.now() - ms) / 1000; return s < 60 ? t("just now") : s < 3600 ? t("{n} min ago", {n: Math.round(s / 60)}) : s < 86400 ? t("{n} h ago", {n: Math.round(s / 3600)}) : new Date(ms).toLocaleDateString(locale(), {day: "numeric", month: "short"}); };
function toast(msg) { const el = $("toast"); el.textContent = msg; el.classList.add("on"); clearTimeout(toast.t); toast.t = setTimeout(() => el.classList.remove("on"), 2800); }
const skel = (w, h = 14, extra = "") => `<span class="skel" style="width:${w};height:${h}px;${extra}"></span>`;
const skelCard = (lines = 3) => `<div class="card">${skel("45%", 16, "margin-bottom:12px")}${Array.from({length: lines}, (_, i) => skel(i % 2 ? "70%" : "90%", 12, "margin-top:8px")).join("")}</div>`;
const empty = (ic, title, text, action = "") => `<div class="empty"><div class="ill"><span class="blob"></span>${icon(ic)}<span class="dots"><i></i><i></i><i></i></span></div><b>${esc(title)}</b>${text ? `<div class="small">${esc(text)}</div>` : ""}${action}</div>`;
const agoTag = () => `<span class="live ago">${t("Connecting…")}</span>`;

// theme: system / light / dark
const MQ = matchMedia("(prefers-color-scheme: dark)");
function applyTheme() {
  const th = LS.get("theme", "system"), dark = th === "dark" || (th === "system" && MQ.matches);
  document.documentElement.classList.toggle("dark", dark);
  $("themeColor")?.setAttribute("content", dark ? "#0d1311" : "#f4f6f5");
}
MQ.addEventListener?.("change", applyTheme);

// ============================================================ constants
const CATS = {
  accident: {icon: "medical", label: "Accident / injury", urgent: true},
  equipment: {icon: "wrench", label: "Broken equipment"},
  card: {icon: "card", label: "Card lost / card issue"},
  lost: {icon: "bag", label: "Lost item"},
  safety: {icon: "shield", label: "Safety / harassment", urgent: true},
  clean: {icon: "broom", label: "Cleanliness"},
  other: {icon: "message", label: "Other"},
};
const WHERE = ["Platform", "Inside the train", "Concourse / ticket gates", "Entrance / stairs", "Lift", "Escalator", "Parking"];
const BROKEN = ["Lift", "Escalator", "Ticket gate", "Ticket / recharge machine", "Toilet", "Lights / fans", "Display board", "Other"];
const STATUS_TXT = {open: "Open", in_progress: "In progress", resolved: "Resolved"};
const DESIGNATIONS = ["Station Controller", "Customer Care", "Maintenance", "Security", "Train Operator", "Housekeeping"];
const EQ_ICON = {lift: "lift", escalator: "escalator", transfer: "transfer"};

// ============================================================ state
const S = {
  store: null, meta: null, user: null, profile: null, view: null, status: null, statusAt: 0,
  timers: [], unsubs: [], tick: null, ticker: null, bg: null,
  lg: {role: location.hash === "#staff" ? "employee" : "customer", step: "phone", phone: "", err: "", busy: false},
  plan: Object.assign({origin: 2, dest: 8, by: null, walk: 10, stepfree: false, avoid: true}, LS.get("plan", {})),
  // the trip on Home, over the whole network: station ids ("JYN"), mode now / depart / arrive
  trip: Object.assign({from: "JYN", to: "KGWA", mode: "arrive", by: null}, LS.get("trip", {})),
  planned: false, editing: false, planRes: null, planErr: null, homeInit: false, path: null, netRes: null,
  cal: null, cf: {step: 0}, staffStation: null, coachDir: 0, cFilter: {scope: "mine", status: "open"},
  complaints: [], announcements: [], openTrain: null, fresh: new Set(),
};
const stName = i => lang() === "kn" && KN_STATIONS[i] ? KN_STATIONS[i] : (S.meta.stations[i]?.name ?? "");
const stAlt = i => lang() === "kn" ? S.meta.stations[i]?.name : KN_STATIONS[i];
const stByName = name => { const i = S.meta.stations.findIndex(s => s.name === name); return i >= 0 ? stName(i) : shortName(name); };
const lineName = l => t(l || "");
const stationOpts = (sel, blank) => (blank ? `<option value="">${esc(blank)}</option>` : "") +
  S.meta.stations.map(s => `<option value="${s.id}" ${String(s.id) === String(sel) ? "selected" : ""}>${esc(stName(s.id))}${s.interchange ? "  · " + esc(lineName(s.interchange)) : ""}</option>`).join("");
// ---- whole-network station names. Long official names get a short form for the screen:
// "Nadaprabhu Kempegowda Station, Majestic" -> "Majestic"
// names riders actually use for the longest official ones (the full name stays in the picker and search)
const ALIAS = {"Rashtreeya Vidyalaya Road": "RV Road", "Krishna Rajendra Market": "KR Market",
  "Delta Electronics Bommasandra": "Bommasandra", "Infosys Foundation Konappana Agrahara": "Konappana Agrahara",
  "Krantivira Sangolli Rayanna Railway Station": "KSR Railway Station", "Pantharapalya - Nayandahalli": "Nayandahalli",
  "Mantri Square Sampige Road": "Sampige Road", "Mahakavi Kuvempu Road": "Kuvempu Road", "Jaya Prakash Nagar": "JP Nagar", "Sri Balagangadharanatha Swamiji Station, Hosahalli": "Hosahalli"};
const shortName = n => { n = String(n || ""); if (ALIAS[n]) return ALIAS[n]; const i = n.lastIndexOf(","); return (i > 0 ? n.slice(i + 1).trim() : n).replace(/ Station$/, ""); };
const nName = id => { const s = NW.station(id); if (!s) return ""; return lang() === "kn" && s.kn ? s.kn : shortName(s.name); };
const corrOf = id => NW.station(id)?.corridor ?? null;                   // Green Line demo index, or null
const netIdOf = v => v == null || v === "" ? null : (typeof v === "number" || /^\d+$/.test(String(v))) ? NW.stationByCorridor(+v)?.id ?? null : String(v);
const anyName = v => typeof v === "number" || /^\d+$/.test(String(v ?? "")) ? stName(+v) : nName(v);
const lineChip = id => { const L = NW.lineOf(id); return L ? `<span class="lchip" style="background:${L.color};color:${L.text}">${esc(t(L.name))}</span>` : ""; };
const lineDots = id => (NW.station(id)?.lines || []).map(l => `<i class="ldot" style="background:${NW.lineOf(l).color}"></i>`).join("");
const netOpts = (sel, blank) => (blank ? `<option value="">${esc(blank)}</option>` : "") +
  [...NW.net().stations].sort((a, b) => shortName(a.name).localeCompare(shortName(b.name)))
    .map(s => `<option value="${s.id}" ${s.id === sel ? "selected" : ""}>${esc(nName(s.id))}</option>`).join("");
// real time of day on this phone (the network planner always uses the real clock)
const nowReal = () => { const d = new Date(); return d.getHours() * 60 + d.getMinutes() + d.getSeconds() / 60; };
// the metro's day runs past midnight: 00:20 is minute 24:20 of yesterday's service day
const svc = () => NW.serviceNow();
const svcMin = hm => NW.serviceMinute(toMin(hm));
// saved trips: new form {from, to, by, mode}; older Green Line trips {origin, dest} are converted
const normTrip = x => !x ? null : x.from ? x : x.origin != null ? {from: netIdOf(x.origin), to: netIdOf(x.dest), by: x.by, mode: "arrive", label: x.label} : null;
const isStaff = () => S.profile?.role === "employee";
// a staff member's station as it may be saved on reports: the network id, and the old Green Line number
const myStations = () => { const id = netIdOf(S.profile?.station) || S.staffNet; const c = corrOf(id);
  return [id, ...(c != null ? [c, String(c)] : [])].filter(x => x != null); };
// without Firebase (sign-in not set up yet) reports go to BMRCL's own helpline instead
const canSignIn = () => S.store?.mode !== "off";
// No account needed to use the app. Without signing in, "you" are a guest whose saved trips and
// settings stay on this phone. Signing in is only needed to report problems.
const isGuest = () => !S.user;
const guestProfile = () => ({role: "customer", guest: true, name: "", savedTrips: LS.get("trips", []),
  station: LS.get("homeSt", null), womenTips: LS.get("womenTips", false)});
const womenTips = () => S.profile?.womenTips ?? (S.profile?.gender === "Female");
async function saveMine(patch) {
  if (!S.user) {
    if ("savedTrips" in patch) LS.set("trips", patch.savedTrips);
    if ("station" in patch) LS.set("homeSt", patch.station);
    if ("womenTips" in patch) LS.set("womenTips", patch.womenTips);
    return (S.profile = {...S.profile, ...patch});
  }
  return (S.profile = await S.store.saveProfile(S.user.uid, patch));
}
const nowMin = () => S.meta?.mode === "live" && !S.status?.trains?.length ? Math.floor(nowReal()) : S.status ? toMin(S.status.now) : (S.meta ? S.meta.now_min : 480);
const clockText = () => S.meta?.mode === "live" && !S.status?.trains?.length ? hhmm(Math.floor(nowReal())) : S.status ? S.status.now : "";
const towards = dir => t("towards {s}", {s: stName(dir === 0 ? S.meta.stations.length - 1 : 0)});

// ============================================================ event delegation
const ACT = {}, CHG = {}, INP = {};
document.addEventListener("click", e => { const el = e.target.closest("[data-act]"); if (el && ACT[el.dataset.act]) { e.preventDefault(); ACT[el.dataset.act](el, e); } });
document.addEventListener("change", e => { const el = e.target.closest("[data-chg]"); if (el && CHG[el.dataset.chg]) CHG[el.dataset.chg](el, e); });
document.addEventListener("input", e => { const el = e.target.closest("[data-inp]"); if (el && INP[el.dataset.inp]) INP[el.dataset.inp](el, e); });
window.addEventListener("hashchange", () => {
  if (location.hash === "#staff") { if (S.meta?.staff && isGuest()) ACT.signIn({dataset: {r: "employee"}}); return; }
  if (S.profile && S.view !== location.hash.slice(1)) go(location.hash.slice(1));
});

// ============================================================ boot + auth routing
async function boot() {
  applyTheme();
  setLang("en");
  $("root").innerHTML = `<div class="login"><div class="inner center"><div style="display:inline-block">${LOGO(56)}</div><p class="muted">${skel("120px", 12)}</p></div></div>`;
  try { S.meta = await api("/api/meta"); }
  catch (e) { $("root").innerHTML = `<div class="login"><div class="inner"><div class="err">${t("Can't reach the NammaPrayana server. Is python run.py running?")}</div></div></div>`; return; }
  setupOffline();
  if (!sessionStorage.getItem("np_seen")) { sessionStorage.setItem("np_seen", "1"); LS.set("visits", LS.get("visits", 0) + 1); }
  window.addEventListener("beforeinstallprompt", e => { e.preventDefault(); S.installEvt = e; if ($("hInstall")) $("hInstall").innerHTML = installCard(); });
  window.addEventListener("appinstalled", () => { LS.set("installed", true); $("hInstall")?.replaceChildren(); });
  try { await NW.loadNetwork(); S.netReady = true; } catch (e) { S.netReady = false; console.warn("network timetable unavailable", e); }
  S.store = await createStore(S.meta);
  if (!S.meta.staff) S.lg.role = "customer";        // staff tools are off on the public app
  setInterval(updateAgo, 1000);
  initPullToRefresh();
  document.addEventListener("pointerdown", unlockAudio, {once: true});
  if (location.hash === "#staff" && S.meta.staff) S.lg.want = true;      // staff link opens the sign-in
  // a shared trip link: /app#go=JYN-KGWA opens Home planned for that trip
  const go = location.hash.match(/^#go=([A-Z0-9]+)-([A-Z0-9]+)/);
  if (go && S.netReady && NW.station(go[1]) && NW.station(go[2])) {
    Object.assign(S.trip, {from: go[1], to: go[2], mode: "now"}); S.planned = true; S.homeInit = true; S.fromLink = true;
    history.replaceState(null, "", "#home");
  }
  S.store.onAuth(async u => {
    S.user = u;
    if (!u) { S.profile = guestProfile(); return S.lg.want ? renderLogin() : renderApp(); }
    S.lg.want = false;
    try { S.profile = await S.store.getProfile(u.uid); } catch (e) { S.profile = null; S.lg.err = e.message; }
    if (!S.profile) return renderDetails();
    await adoptGuestTrips();
    if (S.profile.role === "employee" && !S.meta.staff) return renderStaffOff();
    if (S.profile.role === "employee" && !S.profile.approved) return renderPending();
    renderApp();
  });
}
// ---------------------------------------------------------- offline (see sw.js)
function setupOffline() {
  if ("serviceWorker" in navigator) {
    if (S.meta.dev) {      // dev mode: no offline copies, so every refresh shows your latest edit
      navigator.serviceWorker.getRegistrations().then(rs => rs.forEach(r => r.unregister())).catch(() => {});
    } else {
      navigator.serviceWorker.register("/sw.js").catch(e => console.warn("offline support unavailable", e));
    }
  }
  const show = () => {
    let b = $("offline");
    document.body.classList.toggle("is-offline", !navigator.onLine);
    if (navigator.onLine) { b?.remove(); return; }
    if (!b) { b = document.createElement("div"); b.id = "offline"; b.className = "offline"; b.setAttribute("role", "status"); document.body.appendChild(b); }
    b.innerHTML = `${icon("signal", "sm")}<span>${t("You're offline. Showing the saved timetable; live updates return when you're back online.")}</span>`;
  };
  window.addEventListener("online", () => { show(); toast(t("Back online")); poll(); });
  window.addEventListener("offline", show);
  show();
}

function rerender() {
  if (!S.user) { S.profile = S.profile || guestProfile(); return S.lg.want ? renderLogin() : renderApp(); }
  if (!S.profile) return renderDetails();
  if (S.profile.role === "employee" && !S.meta.staff) return renderStaffOff();
  if (S.profile.role === "employee" && !S.profile.approved) return renderPending();
  renderApp();
}

// ============================================================ login
// trips saved before signing in move into the account (once)
async function adoptGuestTrips() {
  const mine = LS.get("trips", []);
  if (!mine.length || S.profile?.role !== "customer" || (S.profile.savedTrips || []).length) return;
  try { S.profile = await S.store.saveProfile(S.user.uid, {savedTrips: mine.slice(0, 5)}); LS.set("trips", []); } catch (e) {}
}
ACT.signIn = el => { if (!canSignIn()) return toast(t("Accounts open soon. Trips work without one."));
  S.lg.want = true; S.lg.role = el?.dataset?.r === "employee" && S.meta.staff ? "employee" : "customer";
  S.lg.back = S.view; S.lg.err = ""; renderLogin(); };
ACT.skipLogin = () => { S.lg.want = false; S.lg.err = ""; S.profile = guestProfile(); if (location.hash === "#staff") history.replaceState(null, "", "#home"); renderApp(); };

function renderLogin() {
  cleanup(); stopStaffFeed();
  document.body.className = "";
  const L = S.lg, staff = L.role === "employee";
  $("root").innerHTML = `<div class="login"><div class="inner">
    ${LOGO(56)}
    <h1>${staff ? t("Staff sign-in") : t("Sign in")}</h1><div class="kn">${staff ? t("Station tools & complaints") : t("To report problems and follow staff replies. Everything else works without an account.")}</div>
    <div class="card">
      ${S.store.mode === "demo" ? `<div class="demo">${t("Demo mode: Firebase isn't connected yet. Any phone number works and the code is 123456.")}</div>` : ""}
      ${S.store.error ? `<div class="err">${S.store.mode === "off" ? esc(t(S.store.error)) : "Firebase error: " + esc(S.store.error)}</div>` : ""}
      ${S.meta.staff ? `<div class="rolecards">
        <button data-act="role" data-r="customer" class="${!staff ? "on" : ""}">${icon("users", "lg")}<b>${t("Passenger")}</b><span>${t("Plan trips, delays, report issues")}</span></button>
        <button data-act="role" data-r="employee" class="st ${staff ? "on" : ""}">${icon("station", "lg")}<b>${t("Metro staff")}</b><span>${t("Station tools & complaints")}</span></button>
      </div>` : ""}
      ${L.err ? `<div class="err">${esc(L.err)}</div>` : ""}
      ${L.step === "phone" ? `
        <label class="f">${t("Mobile number")}</label>
        <div class="phone field"><span>+91</span><input type="tel" id="lgPhone" inputmode="numeric" maxlength="10" placeholder="98765 43210" value="${esc(L.phone)}"></div>
        <button class="btn full" id="sendBtn" data-act="sendOtp" ${L.busy ? "disabled" : ""}>${L.busy ? t("Sending…") : t("Send OTP")}</button>
        <p class="note center" style="margin:10px 0 0">${t("We'll text you a 6-digit code to sign in.")}</p>` : `
        <label class="f">${t("Enter the 6-digit code sent to {p}", {p: "+91 " + esc(L.phone)})}</label>
        <div class="field"><input type="text" id="lgCode" class="otp" inputmode="numeric" maxlength="6" autocomplete="one-time-code" placeholder="••••••"></div>
        <button class="btn full" data-act="verifyOtp" ${L.busy ? "disabled" : ""}>${L.busy ? t("Checking…") : t("Verify & continue")}</button>
        <p class="center small" style="margin:12px 0 0"><a href="#" data-act="changePhone">${t("Change number")}</a></p>`}
    </div>
    <p class="center" style="margin-top:16px"><button class="linkbtn" data-act="skipLogin">${icon("chevL", "sm")} ${t("Back to the app")}</button></p>
  </div></div>`;
  const f = $(L.step === "phone" ? "lgPhone" : "lgCode");
  if (f) { f.focus(); f.addEventListener("keydown", e => { if (e.key === "Enter") ACT[L.step === "phone" ? "sendOtp" : "verifyOtp"](); }); }
}
ACT.role = el => { S.lg.role = S.meta.staff ? el.dataset.r : "customer"; S.lg.err = ""; const p = $("lgPhone"); if (p) S.lg.phone = p.value; renderLogin(); };
ACT.changePhone = () => { S.lg.step = "phone"; S.lg.err = ""; renderLogin(); };
ACT.sendOtp = async () => {
  const num = ($("lgPhone").value || "").replace(/\D/g, "");
  S.lg.phone = num;
  if (!/^[6-9]\d{9}$/.test(num)) { S.lg.err = t("Enter a valid 10-digit Indian mobile number."); return renderLogin(); }
  S.lg.busy = true; S.lg.err = ""; renderLogin();
  try { S.lg.conf = await S.store.sendOtp("+91" + num, "sendBtn"); S.lg.step = "code"; }
  catch (e) { S.lg.err = t("Couldn't send the code:") + " " + (e.code || e.message); }
  S.lg.busy = false; renderLogin();
};
ACT.verifyOtp = async () => {
  const code = ($("lgCode").value || "").trim();
  if (!/^\d{6}$/.test(code)) { S.lg.err = t("Enter the 6-digit code."); return renderLogin(); }
  S.lg.busy = true; S.lg.err = ""; renderLogin();
  try { await S.lg.conf.confirm(code); S.lg.step = "phone"; S.lg.busy = false; }       // onAuth takes it from here
  catch (e) { S.lg.busy = false; S.lg.err = e.code === "auth/invalid-verification-code" ? t("Wrong code. Try again.") : (e.message || t("Wrong code. Try again.")); renderLogin(); }
};

// ---------------------------------------------------------- first-time details
function renderDetails() {
  cleanup();
  const staff = S.lg.role === "employee";
  document.body.className = staff ? "staff" : "";
  const D = S.details = S.details || {gender: "", age: ""};
  $("root").innerHTML = `<div class="login"><div class="inner">
    ${LOGO(48)}
    <h1>${staff ? t("Staff details") : t("Almost done")}</h1>
    <div class="kn">${staff ? t("So passengers' reports reach the right station") : t("Signed in as")} · +91 ${esc((S.user.phone || "").replace("+91", ""))}</div>
    <div class="card">
      ${S.lg.err ? `<div class="err">${esc(S.lg.err)}</div>` : ""}
      <div class="field"><label class="f">${staff ? t("Full name") + " *" : t("What should we call you? (optional)")}</label><input type="text" id="dName" autocomplete="given-name" value="${esc(D.name || "")}"></div>
      ${staff ? `
        <div class="field"><label class="f">${t("Employee ID")} *</label><input type="text" id="dEmp" value="${esc(D.empId || "")}" placeholder="BMRCL-12345"></div>
        <div class="field"><label class="f">${t("Designation")} *</label><select id="dDesig"><option value="">${t("Choose…")}</option>${DESIGNATIONS.map(d => `<option value="${d}" ${D.designation === d ? "selected" : ""}>${t(d)}</option>`).join("")}</select></div>
        <div class="field"><label class="f">${t("Station of reporting")} *</label><select id="dSt">${netOpts(netIdOf(D.station) ?? "", t("Choose…"))}</select></div>
        <div class="field"><label class="f">${t("Shift")}</label><select id="dShift">${["General", "Morning (05:00–13:00)", "Evening (13:00–21:00)", "Night (21:00–05:00)"].map(s => `<option value="${s}" ${D.shift === s ? "selected" : ""}>${t(s)}</option>`).join("")}</select></div>` : `
        <div class="field"><label class="f">${t("Station you use most (optional)")}</label><select id="dSt">${netOpts(netIdOf(D.station ?? S.profile?.station) ?? "", t("None"))}</select></div>`}
      <label class="toggle" style="align-items:flex-start"><input type="checkbox" id="dOk" style="width:20px;height:20px;margin-top:2px" ${D.ok ? "checked" : ""}>
        <span class="t small">${staff ? t("I agree that NammaPrayana stores these details to run the app and show my name on complaints I handle.") : t("I agree that NammaPrayana stores these details to run the app.")}</span></label>
      <button class="btn full" data-act="saveDetails" style="margin-top:8px">${staff ? t("Submit for approval") : t("Start using NammaPrayana")}</button>
      <p class="center small" style="margin:12px 0 0"><a href="#" data-act="signOut">${t("Use a different number")}</a></p>
    </div></div></div>`;
}
const keepDetails = () => { const D = S.details; if (!D) return; D.name = $("dName")?.value; D.empId = $("dEmp")?.value; D.designation = $("dDesig")?.value; D.station = $("dSt")?.value; D.shift = $("dShift")?.value; D.ok = $("dOk")?.checked; };
ACT.saveDetails = async () => {
  keepDetails();
  const D = S.details, staff = S.lg.role === "employee";
  const miss = staff && !D.name?.trim() ? t("your name") : staff && !D.empId?.trim() ? t("your employee ID") :
    staff && !D.designation ? t("your designation") : staff && D.station === "" ? t("your station of reporting") : !D.ok ? t("your consent") : null;
  if (miss) { S.lg.err = t("Please add {x}.", {x: miss}); return renderDetails(); }
  const st = D.station === "" || D.station == null ? null : netIdOf(D.station);
  const g = guestProfile();
  const data = {role: staff ? "employee" : "customer", phone: S.user.phone, name: (D.name || "").trim(),
    station: st, stationName: st == null ? "" : NW.station(st)?.name || "", consentAt: Date.now(),
    ...(staff ? {employeeId: D.empId.trim(), designation: D.designation, shift: D.shift}
      : {womenTips: !!g.womenTips, savedTrips: (g.savedTrips || []).slice(0, 5)})};
  try {
    S.profile = await S.store.saveProfile(S.user.uid, data);
    S.lg.err = "";
    if (st != null && !staff) S.trip.from = st;
    if (!staff) LS.set("trips", []);
    if (S.profile.role === "employee" && !S.profile.approved) return renderPending();
    renderApp();
    if (!staff) { toast(t("Signed in")); if (S.lg.back && VIEWS[S.lg.back]) go(S.lg.back); }
  } catch (e) { S.lg.err = t("Couldn't save:") + " " + e.message; renderDetails(); }
};

// A staff account signing in where staff tools are switched off (the public app).
function renderStaffOff() {
  cleanup();
  $("root").innerHTML = `<div class="login"><div class="inner">${LOGO(48)}<h1>${t("Staff tools aren't available here")}</h1>
    <div class="kn">${t("This is the passenger app. Station staff tools open with the BMRCL pilot.")}</div>
    <div class="card"><p class="center small" style="margin:0"><a href="#" data-act="signOut">${t("Sign out")}</a></p></div></div></div>`;
}

function renderPending() {
  cleanup();
  document.body.className = "staff";
  $("root").innerHTML = `<div class="login"><div class="inner">${LOGO(48)}<h1>${t("Waiting for approval")}</h1>
    <div class="kn">${t("Staff accounts are checked before they can see passengers' reports.")}</div>
    <div class="card"><p style="margin-top:0"><b>${esc(S.profile.name)}</b> · ${esc(t(S.profile.designation))} · ${esc(stByName(S.profile.stationName))}<br><span class="muted small">${t("Employee ID")} ${esc(S.profile.employeeId)}</span></p>
    <p class="note">${t("An administrator approves you in the Firebase console (users → your entry → set approved to true). Then tap below.")}</p>
    <button class="btn full" data-act="recheck">${t("Check again")}</button>
    <p class="center small"><a href="#" data-act="signOut">${t("Sign out")}</a></p></div></div></div>`;
}
ACT.recheck = async () => { S.profile = await S.store.getProfile(S.user.uid); S.profile?.approved ? renderApp() : toast(t("Not approved yet")); };
ACT.signOut = async () => { cleanup(); stopStaffFeed(); S.details = null; S.homeInit = false; S.planned = false; S.planRes = null; S.lg.want = false; S.lg.role = "customer";
  history.replaceState(null, "", "#home"); await S.store.signOut(); toast(t("Signed out")); };

// ---------------------------------------------------------- welcome tour (first sign-up, passengers)
const WELCOME = [
  {ic: "clock", h: "Know when to leave", p: "Tell us where you're going and when you need to be there. We'll tell you when to leave, which train to take and where to change lines.",
    demo: () => `<div class="small muted">${t("Leave in")}</div><div style="font-size:28px;font-weight:700">${t("{n} min", {n: 12})}</div><div class="small">${S.netReady ? esc(nName("JYN")) + " → " + esc(nName("KGWA")) : ""}</div>`},
  {ic: "train", h: "Every line, every station", p: "Green, Purple and Yellow Line timetables, fares, and how busy each station usually is. It works offline too, even underground.",
    demo: () => `<div class="row wrap" style="justify-content:center;gap:6px">${S.netReady ? NW.net().lines.map(l => lineChip(l.id)).join("") : ""}</div>`},
  {ic: "help", h: "Help when you need it", p: "Report a problem at any station in three quick steps and follow the staff's replies. The red SOS button at the top is always one tap away.",
    demo: () => `<div class="row"><span class="sos" style="display:inline-grid;place-items:center">SOS</span><span class="small muted">${t("Call 112, the BMRCL helpline or WhatsApp")}</span></div>`},
];
function showWelcome(i = 0) {
  let w = $("welcome");
  if (!w) { w = document.createElement("div"); w.id = "welcome"; w.className = "welcome"; document.body.appendChild(w); }
  const s = WELCOME[i], last = i === WELCOME.length - 1;
  w.innerHTML = `<button class="linkbtn skip" data-act="welcomeEnd">${t("Skip")}</button>
    <div class="slide" key="${i}"><div class="art">${icon(s.ic)}</div><h1>${t(s.h)}</h1><p>${t(s.p)}</p><div class="demo-line">${s.demo()}</div></div>
    <div class="dots">${WELCOME.map((_, j) => `<i class="${j === i ? "on" : ""}"></i>`).join("")}</div>
    <button class="btn full" data-act="${last ? "welcomeEnd" : "welcomeNext"}" data-v="${i + 1}">${last ? t("Get started") : t("Next")}</button>`;
}
ACT.welcomeNext = el => showWelcome(+el.dataset.v);
ACT.welcomeEnd = () => { $("welcome")?.remove(); LS.set("welcomed", true); };

// ============================================================ app shell + routing
const CUSTOMER_TABS = [["home", "Home"], ["delays", "Trains"], ["calendar", "Calendar"], ["help", "Help"], ["profile", "Me"]];
const STAFF_TABS = [["sdelays", "Delays"], ["coaches", "Coaches"], ["complaints", "Complaints"], ["station", "Station"], ["summary", "Summary"]];
const VIEWS = {};

function renderApp() {
  const staff = isStaff();
  document.body.className = staff ? "staff" : "";
  if (staff) {
    S.staffNet = S.staffNet ?? netIdOf(S.profile.station) ?? "KGWA";
    S.staffStation = S.staffStation ?? corrOf(S.staffNet) ?? 8;
  }
  const tabs = staff ? STAFF_TABS : CUSTOMER_TABS;
  $("root").innerHTML = `<div id="shell">
    <header class="top">
      ${LOGO(34)}
      <div class="brand"><b>NammaPrayana${staff ? `<span class="staff-tag">${t("Staff")}</span>` : ""}</b><small>${staff ? `${esc(stByName(S.profile.stationName))} · ${esc(t(S.profile.designation))}` : t("Namma Metro · all lines")}</small></div>
      <div class="netclock"><b class="tnum" id="netClock">${S.status || S.meta.mode === "live" ? clockText() : skel("44px", 16, "display:inline-block")}</b><small id="netClockLbl">${S.meta.mode === "sim" && !(S.status && S.status.live) ? t("SIM TIME") : t("IST · LIVE")}</small></div>
      ${staff ? `<button class="avatar" data-act="go" data-v="profile" title="${t("My profile")}">${esc(initials(S.profile.name))}</button>` : `<button class="sos" data-act="sos" title="${t("Emergency help")}">SOS</button>`}
    </header>
    <nav class="tabs">${tabs.map(([k, l]) => `<button data-act="go" data-v="${k}" id="tab-${k}">${icon(k === "sdelays" ? "delays" : k)}<span>${t(l)}</span>${k === "complaints" ? `<span class="badge" id="cBadge" hidden></span>` : ""}</button>`).join("")}</nav>
    <main id="view"></main>
  </div><div class="ptr" id="ptr">${icon("refresh")}</div>`;
  const want = location.hash.slice(1);
  go(tabs.some(x => x[0] === want) || want === "profile" ? want : tabs[0][0]);
  startTicker();
  if (!staff && !LS.get("welcomed", false) && !$("welcome")) showWelcome();
  if (staff) startStaffFeed();
}
const initials = n => (n || "?").split(/\s+/).map(w => w[0]).slice(0, 2).join("").toUpperCase();
ACT.go = el => go(el.dataset.v);

function cleanup() {
  S.timers.forEach(clearInterval); S.timers = [];
  S.unsubs.forEach(u => { try { u(); } catch (e) {} }); S.unsubs = [];
  S.tick = null;
  document.querySelectorAll(".sheet").forEach(s => s.remove());
}
function go(v) {
  if (!VIEWS[v]) return;
  S.unsubs.forEach(u => { try { u(); } catch (e) {} }); S.unsubs = [];
  S.timers.forEach(clearInterval); S.timers = [];
  S.tick = null; S.view = v; S.openTrain = null;
  document.querySelectorAll(".sheet").forEach(s => s.remove());
  if (location.hash.slice(1) !== v) history.replaceState(null, "", "#" + v);
  document.querySelectorAll("nav.tabs button").forEach(b => b.classList.toggle("on", b.dataset.v === v));
  window.scrollTo(0, 0);
  VIEWS[v]();
  updateAgo();
}
async function poll() {
  try {
    S.status = await api("/api/app/status");
    S.statusAt = Date.now();
    const c = $("netClock"); if (c) c.textContent = clockText();
    const cl = $("netClockLbl"); if (cl) cl.textContent = S.meta.mode === "sim" && !S.status.live ? t("SIM TIME") : t("IST · LIVE");
    if (S.tick) await S.tick();
  } catch (e) { console.warn(e); }
  updateAgo();
}
function startTicker() {
  if (S.ticker) return;
  poll();
  // check a cheap change counter every second; reload the status when it moves (or every 3 s anyway)
  S.ticker = setInterval(async () => {
    let changed = false;
    try { const v = await api("/api/app/version"); const k = v.version + ":" + v.alerts; changed = k !== S.verKey; S.verKey = k; } catch (e) {}
    if (changed || !S.statusAt || Date.now() - S.statusAt >= 2900) poll();
  }, 700);
}
function updateAgo() {
  document.querySelectorAll(".ago").forEach(el => {
    if (!S.statusAt) { el.textContent = t("Connecting…"); return; }
    const s = Math.max(0, Math.round((Date.now() - S.statusAt) / 1000));
    el.textContent = s < 2 ? t("Updated just now") : s < 60 ? t("Updated {n} s ago", {n: s}) : t("Updated {n} min ago", {n: Math.round(s / 60)});
    el.classList.toggle("stale", s > 15);
  });
}

// ---------------------------------------------------------- pull to refresh
function initPullToRefresh() {
  let y0 = null, dy = 0, busy = false;
  const ptr = () => $("ptr");
  document.addEventListener("touchstart", e => {
    if (busy || window.scrollY > 0 || e.target.closest(".sheet,.welcome,.login") || !$("view")) { y0 = null; return; }
    y0 = e.touches[0].clientY; dy = 0;
  }, {passive: true});
  document.addEventListener("touchmove", e => {
    if (y0 == null) return;
    dy = e.touches[0].clientY - y0;
    const p = ptr(); if (!p) return;
    if (dy > 0 && window.scrollY <= 0) {
      p.classList.add("pulling");
      const d = Math.min(dy * .5, 90);
      p.style.transform = `translate(-50%, ${d - 60}px) rotate(${dy * 1.5}deg)`;
    }
  }, {passive: true});
  document.addEventListener("touchend", async () => {
    const p = ptr(); if (y0 == null || !p) return;
    y0 = null; p.classList.remove("pulling");
    if (dy > 110) {
      busy = true; p.classList.add("spin"); p.style.transform = "translate(-50%, 10px)";
      await refreshNow();
      p.classList.remove("spin"); busy = false;
    }
    p.style.transform = "";
  });
}
async function refreshNow() {
  const tasks = [poll()];
  if (S.view === "home" && S.planned) tasks.push(runPlan(true));
  if (S.view === "station") tasks.push(loadEq());
  await Promise.all(tasks);
  if (navigator.vibrate) navigator.vibrate(15);
}

// ---------------------------------------------------------- bottom sheets
function openSheet(html, cls = "") {
  document.querySelectorAll(".sheet").forEach(s => s.remove());
  const m = document.createElement("div");
  m.className = "sheet " + cls;
  m.innerHTML = `<div class="in" role="dialog"><div class="grab"></div>${html}</div>`;
  m.addEventListener("click", e => { if (e.target === m) { m.remove(); S.openTrain = null; } });
  document.body.appendChild(m);
  return m;
}
const sheetHead = title => `<div class="hd"><h3>${title}</h3><button class="iconbtn" data-act="closeSheet" aria-label="${t("Close")}">${icon("x")}</button></div>`;
ACT.closeSheet = el => { el.closest(".sheet").remove(); S.openTrain = null; };
function askText(title, placeholder, okLabel) {
  return new Promise(res => {
    const m = openSheet(`${sheetHead(esc(title))}<div class="field"><input type="text" id="askIn" placeholder="${esc(placeholder)}"></div>
      <button class="btn full" id="askOk">${esc(okLabel)}</button>`);
    const inp = m.querySelector("#askIn"); setTimeout(() => inp.focus(), 50);
    const done = v => { m.remove(); res(v); };
    m.querySelector("#askOk").onclick = () => done(inp.value);
    inp.onkeydown = e => { if (e.key === "Enter") done(inp.value); };
    m.addEventListener("click", e => { if (e.target === m || e.target.closest("[data-act=closeSheet]")) res(null); });
  });
}

// ---------------------------------------------------------- station picker: the Green Line as a diagram
function pickStation(title, current, other, otherLabel, cb) {
  S.pickCb = cb;
  const n = S.meta.stations.length;
  const recent = LS.get("recentSt", []).filter(i => i >= 0 && i < n);
  const rows = [];
  for (let i = n - 1; i >= 0; i--) {
    const s = S.meta.stations[i], c = S.meta.connections[i];
    const q = (s.name + " " + (KN_STATIONS[i] || "")).toLowerCase();
    rows.push(`<button data-act="stPick" data-v="${i}" data-q="${esc(q)}" class="${s.interchange ? "ix" : ""} ${i === +current ? "on" : ""}">
      <span class="rail"><i></i></span>
      <span class="nm"><b>${esc(stName(i))}</b><small>${esc(stAlt(i) || "")}</small></span>
      ${i === +other ? `<span class="other">${esc(otherLabel)}</span>` : ""}
      ${s.interchange ? `<span class="tag" style="background:${c?.color || "#555"}">${icon("transfer", "sm")} ${esc(lineName(s.interchange).replace(/ Line| ಮಾರ್ಗ/, ""))}</span>` : ""}
    </button>`);
  }
  openSheet(`${sheetHead(esc(title))}
    <div class="search">${icon("search")}<input type="search" id="stQ" data-inp="stSearch" placeholder="${t("Search stations")}" autocomplete="off"></div>
    ${recent.length ? `<div id="stRecent"><label class="f">${t("Recent")}</label><div class="recent">${recent.map(i => `<button class="chip pick ${i === +current ? "on" : ""}" data-act="stPick" data-v="${i}">${icon("clock", "sm")}${esc(stName(i))}</button>`).join("")}</div></div>` : ""}
    <div class="small muted" style="margin:0 0 4px 46px">${icon("up", "sm")} ${esc(stName(n - 1))}</div>
    <div class="linepick" id="stList">${rows.join("")}</div>
    <div class="small muted" style="margin:4px 0 0 46px">${icon("down", "sm")} ${esc(stName(0))}</div>`);
}
INP.stSearch = el => {
  const q = el.value.trim().toLowerCase();
  document.querySelectorAll("#stList button").forEach(b => b.classList.toggle("hide", !!q && !b.dataset.q.includes(q)));
  const r = $("stRecent"); if (r) r.hidden = !!q;
};
ACT.stPick = el => {
  const i = +el.dataset.v;
  LS.set("recentSt", [i, ...LS.get("recentSt", []).filter(x => x !== i)].slice(0, 4));
  el.closest(".sheet").remove();
  S.pickCb && S.pickCb(i);
};

// ---------------------------------------------------------- station picker: every line, searchable
// "All" lists every station once, A to Z, with its line colours. A line chip shows that line in route
// order, so interchanges appear once within each line. Searching always looks across all stations.
function pickNet(title, current, other, otherLabel, cb) {
  S.pickCb = cb; S.pick = {line: S.pick?.line || "all", current, other, otherLabel};
  const recent = LS.get("recentNet", []).filter(id => NW.station(id));
  openSheet(`${sheetHead(esc(title))}
    <div class="search">${icon("search")}<input type="search" id="stQ" data-inp="netSearch" placeholder="${t("Search all stations")}" autocomplete="off"></div>
    <div class="chips linechips" id="pickLines">${pickLineChips()}</div>
    ${recent.length ? `<div id="stRecent"><label class="f">${t("Recent")}</label><div class="recent">${recent.map(id => `<button class="chip pick ${id === current ? "on" : ""}" data-act="netPick" data-v="${id}">${icon("clock", "sm")}${esc(nName(id))}</button>`).join("")}</div></div>` : ""}
    <div id="netList">${pickRows()}</div><div id="netNone" class="small muted center" hidden style="padding:18px">${t("No station matches that name")}</div>`);
}
function pickLineChips() {
  const on = S.pick.line;
  return [`<button class="chip pick ${on === "all" ? "on" : ""}" data-act="pickLine" data-v="all">${t("All A–Z")}</button>`,
    ...NW.net().lines.map(L => `<button class="chip pick ${on === L.id ? "on" : ""}" data-act="pickLine" data-v="${L.id}"><i class="ldot" style="background:${L.color};margin:0 2px 0 0"></i>${esc(t(L.name).replace(/ Line$/, ""))}</button>`)].join("");
}
function pickRow(id, railColor) {
  const P = S.pick, st = NW.station(id), q = `${st.name} ${st.kn || ""}`.toLowerCase();
  const sub = st.name !== nName(id) ? st.name : st.kn || "";
  return `<button data-act="netPick" data-v="${id}" data-q="${esc(q)}" class="nrow ${id === P.current ? "on" : ""}">
    <span class="lrail" style="background:${railColor || "transparent"}"></span>
    <span class="nm"><b>${esc(nName(id))}</b>${sub ? `<small>${esc(sub)}</small>` : ""}</span>
    ${id === P.other ? `<span class="other">${esc(P.otherLabel)}</span>` : ""}
    <span class="xl">${st.lines.length > 1 ? icon("transfer", "sm") : ""}${st.lines.map(x => `<i class="ldot" style="background:${NW.lineOf(x).color}"></i>`).join("")}</span>
  </button>`;
}
function pickRows() {
  const line = S.pick.line;
  if (line === "all") {
    return [...NW.net().stations].sort((a, b) => nName(a.id).localeCompare(nName(b.id))).map(st => pickRow(st.id, "")).join("");
  }
  const L = NW.lineOf(line), pat = L.patterns.reduce((a, q) => q.stops.length > a.stops.length ? q : a);
  return `<div class="small muted" style="margin:2px 0 6px 2px">${esc(shortName(NW.station(pat.stops[0]).name))} → ${esc(shortName(NW.station(pat.stops[pat.stops.length - 1]).name))}</div>`
    + pat.stops.map(id => pickRow(id, L.color)).join("");
}
ACT.pickLine = el => {
  S.pick.line = el.dataset.v;
  $("pickLines").innerHTML = pickLineChips();
  const q = $("stQ"); if (q) q.value = "";
  $("netList").innerHTML = pickRows(); INP.netSearch($("stQ"));
};
INP.netSearch = el => {
  const q = (el?.value || "").trim().toLowerCase();
  if (q && S.pick.line !== "all") { S.pick.line = "all"; $("pickLines").innerHTML = pickLineChips(); $("netList").innerHTML = pickRows(); }
  let any = false;
  document.querySelectorAll("#netList button.nrow").forEach(b => { const hit = !q || b.dataset.q.includes(q); b.classList.toggle("hide", !hit); any = any || hit; });
  const r = $("stRecent"); if (r) r.hidden = !!q;
  const n = $("netNone"); if (n) n.hidden = any;
};
ACT.netPick = el => {
  const id = el.dataset.v;
  LS.set("recentNet", [id, ...LS.get("recentNet", []).filter(x => x !== id)].slice(0, 5));
  el.closest(".sheet").remove();
  S.pickCb && S.pickCb(id);
};

// ---------------------------------------------------------- time picker (24-hour, like the rest of the app)
function pickTime(cur, cb, title) {
  const m = toMin(cur || hhmm(nowReal() + 40));
  S.tp = {h: Math.floor(m / 60) % 24, m: Math.round((m % 60) / 5) * 5 % 60, cb};
  openSheet(`${sheetHead(title || t("Be there by"))}<div id="tpBody"></div>`);
  renderTp();
}
function renderTp() {
  const T = S.tp, hours = [];
  const sh = S.netReady ? NW.serviceHours(svc().date) : null;
  const h0 = sh ? Math.floor(sh.first / 60) : 5, h1 = sh ? Math.min(24, Math.floor(sh.last / 60)) : 23;
  for (let h = h0; h <= h1; h++) hours.push(h % 24);
  $("tpBody").innerHTML = `<div class="tbig tnum">${String(T.h).padStart(2, "0")}:${String(T.m).padStart(2, "0")}</div>
    <div class="chips" style="justify-content:center;margin-bottom:14px">${[30, 45, 60, 90].map(n => `<button class="chip pick" data-act="tpQuick" data-v="${n}">${n < 60 ? t("In {n} min", {n}) : n === 60 ? t("In 1 h") : t("In 1½ h")}</button>`).join("")}</div>
    <label class="f">${t("Hour")}</label><div class="tgrid">${hours.map(h => `<button class="${h === T.h ? "on" : ""}" data-act="tpH" data-v="${h}">${String(h).padStart(2, "0")}</button>`).join("")}</div>
    <label class="f">${t("Minute")}</label><div class="tgrid">${Array.from({length: 12}, (_, i) => i * 5).map(mm => `<button class="${mm === T.m ? "on" : ""}" data-act="tpM" data-v="${mm}">:${String(mm).padStart(2, "0")}</button>`).join("")}</div>
    <button class="btn full" data-act="tpDone">${t("Done")}</button>`;
}
ACT.tpH = el => { S.tp.h = +el.dataset.v; renderTp(); };
ACT.tpM = el => { S.tp.m = +el.dataset.v; renderTp(); };
ACT.tpQuick = el => { const m = Math.ceil((nowReal() + +el.dataset.v) / 5) * 5; S.tp.h = Math.floor(m / 60) % 24; S.tp.m = m % 60; renderTp(); };
ACT.tpDone = el => { const v = String(S.tp.h).padStart(2, "0") + ":" + String(S.tp.m).padStart(2, "0"); el.closest(".sheet").remove(); S.tp.cb(v); };

// ============================================================ shared renderers
function statusText(st) {
  if (lang() === "en") return st.text;
  if (st.level === "disrupted") return t("Disruption: fault on {x}", {x: st.trains.filter(x => x.fault).map(x => x.train).join(", ")});
  if (st.level === "delayed") return t("Delays of up to {n} min", {n: (st.text.match(/\d+/) || [""])[0]});
  return t(st.level === "minor" ? "Minor delays" : "Good service");
}
const condText = c => t(c.text);
function statusStrip(st) {
  if (!st) return `<div class="strip">${skel("40%", 14)}${skel("30%", 12)}</div>`;
  // live mode with no live train data yet: say so, never claim "good service"
  if (S.meta.mode === "live" && !st.trains.length && !isStaff())
    return `<div class="strip" data-act="go" data-v="delays" role="button"><span class="t">${t("Timetable service")}</span><span class="conds"><span>${icon("info", "sm")}${t("Live updates soon")}</span></span>${icon("chevR", "sm")}</div>`;
  const conds = st.conditions.length ? st.conditions.map(c => `<span>${iconFor(c.icon, "sm")}${esc(condText(c))}</span>`).join("")
    : `<span>${icon("sun", "sm")}${t("Normal conditions")}</span>`;
  return `<div class="strip ${st.level}" data-act="go" data-v="${isStaff() ? "sdelays" : "delays"}" role="button"><span class="t">${esc(statusText(st))}</span><span class="conds">${conds}</span>${icon("chevR", "sm")}</div>`;
}
const lvlOf = d => d >= 3 ? "delayed" : d >= .75 ? "minor" : "good";
function delayPill(d, fault) {
  if (fault) return `<span class="pill disrupted">${icon("alert", "sm")}${t("Stopped")}</span>`;
  return d < .75 ? `<span class="pill good">${t("On time")}</span>` : `<span class="pill ${lvlOf(d)}">+${Math.max(1, Math.round(d))} ${t("min")}</span>`;
}
function causeText(c, train) {
  if (!c) return "";
  if (lang() === "en") return c.text;
  if (c.key === "fault") return knFault(c.fault_kind || train?.fault_kind) || c.text;
  return knCause(c.key) || c.text;
}
function mainCause(tr) {
  if (tr.fault && tr.fault_kind) { const fk = S.meta.fault_kinds[tr.fault_kind]; return {icon: fk?.icon, text: lang() === "kn" ? knFault(tr.fault_kind) : fk?.label}; }
  if (tr.why && tr.why.length) return {icon: tr.why[0].icon, text: causeText(tr.why[0], tr)};
  if (tr.cause && tr.cause.key !== "none") return {icon: tr.cause.icon, text: causeText(tr.cause, tr)};
  return null;
}
function whyBlock(tr) {
  const items = tr.why || [];
  if (!items.length && !(tr.cause && tr.cause.key !== "none")) return `<div class="note">${t("No particular cause: the train is running normally.")}</div>`;
  const mx = Math.max(1, ...items.map(w => w.minutes));
  return `<div class="why">
    ${items.length ? items.map(w => `<div class="whyrow ${esc(w.key)}"><span>${iconFor(w.icon, "sm")}${esc(causeText(w, tr))}</span><i><u style="width:${Math.min(100, w.minutes / mx * 100)}%"></u></i><b class="tnum">+${w.minutes.toFixed(1)}</b></div>`).join("")
      : `<div class="small row">${iconFor(tr.cause.icon, "sm")} ${esc(causeText(tr.cause, tr))}</div>`}
    <div class="note" style="margin-top:6px">${t("Minutes each cause adds, from the NammaPrayana ML model. It re-runs the forecast with each cause switched off.")}</div>
  </div>`;
}
function trainWhere(tr) {
  const at = stByName(tr.at);
  if (tr.fault) return t("Stopped near {s}", {s: at});
  if (tr.state === "running") return t("Left {s}", {s: at});
  if (tr.state === "at_station") return t("At {s}", {s: at});
  return esc(at || "");
}
function trainRow(tr) {
  const lv = tr.fault ? "disrupted" : lvlOf(tr.delay);
  const d = tr.fault ? t("Stopped") : tr.delay < .75 ? t("On time") : `+${Math.max(1, Math.round(tr.delay))} ${t("min")}`;
  const mc = (tr.fault || tr.delay >= .75 || tr.predicted_end >= .75) ? mainCause(tr) : null;
  return `<div class="card tight tap tcard ${lv}" data-act="trainSheet" data-v="${esc(tr.train)}" role="button">
    <div class="tid">${esc(tr.train)}</div>
    <div class="grow"><div class="line1"><span>${d}</span>${mc ? `<span class="sep">·</span><span class="cause">${iconFor(mc.icon, "sm")}${esc(mc.text)}</span>` : ""}</div>
      <div class="small muted">${trainWhere(tr)} · ${towards(tr.direction_id)}</div></div>
    ${icon("chevR")}</div>`;
}
function trainDetail(tr, staff) {
  const fk = tr.fault_kind && S.meta.fault_kinds[tr.fault_kind];
  return `<div class="between" style="margin-bottom:4px"><div class="small muted">${trainWhere(tr)} · ${towards(tr.direction_id)}</div>${delayPill(tr.delay, tr.fault)}</div>
    ${tr.fault && fk ? `<div class="banner bad" style="margin-top:10px">${iconFor(fk.icon)}<div>${t("Reported by the train:")} <b>${esc(lang() === "kn" ? knFault(tr.fault_kind) : fk.label)}</b>. ${t("The train is stopped; the forecast grows while it waits.")}</div></div>` : ""}
    <div class="card tight" style="margin:10px 0">
      <div class="kv"><span class="muted">${t("Late now")}</span><b class="tnum">${tr.delay >= .75 ? `${tr.delay.toFixed(1)} ${t("min")}` : t("On time")}</b></div>
      ${tr.end_station ? `<div class="kv"><span class="muted">${t("Expected at {s}", {s: stByName(tr.end_station)})}</span><b class="tnum">${tr.predicted_end >= .75 ? `+${tr.predicted_end.toFixed(1)} ${t("min")}` : t("On time")}</b></div>` : ""}
      ${staff && tr.range ? `<div class="kv"><span class="muted">${t("Likely range")}</span><b class="tnum">${tr.range[0].toFixed(1)}–${tr.range[1].toFixed(1)} ${t("min")}</b></div>` : ""}
    </div>
    <h3 style="margin-top:14px">${t("Why is it late?")}</h3>
    ${whyBlock(tr)}
    ${staff ? `<div id="stops-${esc(tr.train)}"></div>` : ""}`;
}
ACT.trainSheet = el => { S.openTrain = el.dataset.v; renderTrainSheet(true); };
async function renderTrainSheet(open) {
  const tr = S.status?.trains.find(x => x.train === S.openTrain);
  if (!tr) return;
  const staff = isStaff();
  const html = trainDetail(tr, staff);
  if (open) openSheet(`${sheetHead(t("Train {x}", {x: esc(tr.train)}))}<div id="tsBody">${html}</div><div class="center" style="margin-top:10px">${agoTag()}</div>`);
  else if ($("tsBody")) $("tsBody").innerHTML = html; else return;
  updateAgo();
  if (staff) {
    try {
      const d = await api("/api/app/train/" + tr.train), el = $("stops-" + tr.train);
      if (el && d.stops.length) el.innerHTML = `<h3 style="margin-top:16px">${t("Stops ahead")}</h3><div class="card tight">${d.stops.map(s => `<div class="kv"><span>${esc(stByName(s.station))}</span><span class="tnum"><b>${esc(s.expected)}</b> <span class="muted">${t("sched")} ${esc(s.scheduled)}${s.delay >= .75 ? ` · +${s.delay.toFixed(1)} (${s.range[0].toFixed(1)}–${s.range[1].toFixed(1)})` : ""}</span></span></div>`).join("")}</div>`;
    } catch (e) {}
  }
}
function lineMap(st) {
  const n = S.meta.stations.length, rows = [];
  for (let i = n - 1; i >= 0; i--) {
    const s = S.meta.stations[i];
    const here = dir => st.trains.filter(x => x.station_id === i && x.direction_id === dir).map(x =>
      `<button class="tchip ${x.fault ? "disrupted" : lvlOf(x.delay)}" data-act="trainSheet" data-v="${esc(x.train)}">${icon(dir === 0 ? "up" : "down")}${esc(x.train)}${x.fault ? " !" : x.delay >= .75 ? " +" + Math.round(x.delay) : ""}</button>`).join("");
    const ix = s.interchange ? `<span class="ix-tag" style="background:${S.meta.connections[i]?.color || "#555"}">${esc(lineName(s.interchange).replace(/ Line| ಮಾರ್ಗ/, ""))}</span>` : "";
    rows.push(`<div class="lm-l">${here(0)}<span class="lm-name">${esc(stName(i))}</span></div>
      <div class="lm-c ${i === n - 1 ? "first" : ""} ${i === 0 ? "last" : ""} ${s.interchange ? "ix" : ""}"><i></i></div>
      <div class="lm-r">${ix}${here(1)}</div>`);
  }
  return `<div class="card"><div class="between" style="margin-bottom:8px"><b>${t("Green Line now")}</b>${agoTag()}</div>
    <div class="linemap">${rows.join("")}</div>
    <div class="legend"><span>${icon("up", "sm")}${towards(0)}</span><span>${icon("down", "sm")}${towards(1)}</span><span>${t("Tap a train for details")}</span></div></div>`;
}
function connectionsCard(conns) {
  return `<div class="card"><b>${t("Changing lines")}</b>${conns.map(c => {
    const a = c.arrivals[0];
    return `<div class="conn"><span class="dot" style="background:${c.color}"></span><div class="grow">
      <div class="between"><b>${esc(lineName(c.line))} · ${esc(stByName(c.station))}</b>${c.line_delay >= 1 ? `<span class="pill delayed">+${Math.round(c.line_delay)} ${t("min")}</span>` : `<span class="small muted">${t("every {n} min", {n: c.headway})}</span>`}</div>
      ${a && a.connection ? `<div class="small row" style="margin-top:2px">${icon(a.connection.missed || a.connection.late ? "alert" : "check", "sm")} ${t("Train")} ${esc(a.train)} (${esc(a.expected)}): ${esc(a.connection.text)}</div>` : `<div class="small muted">${t("Next train {x}", {x: esc(c.next_departure)})}</div>`}
    </div></div>`;
  }).join("")}</div>`;
}

// ============================================================ CUSTOMER: home (answer first)
VIEWS.home = () => {
  const T = S.trip;
  if (!T.by || svcMin(T.by) < svc().minute - 5) T.by = hhmm(Math.ceil((svc().minute + 40) / 5) * 5);
  if (!S.homeInit) { S.homeInit = true; autoPick(); }
  $("view").innerHTML = `<div id="hAnswer"></div><div id="hStatus">${statusStrip(S.status)}</div><div id="hInstall">${installCard()}</div><div id="hAnn"></div><div id="hChips"></div><div id="hNext"></div><div id="hForm"></div><div id="pRes"></div><div id="hFest"></div>`;
  renderHome();
  festTeaser();
  S.unsubs.push(S.store.watchAnnouncements(a => { S.announcements = a; renderAnn(); }));
  S.tick = async () => {
    $("hStatus").innerHTML = statusStrip(S.status);
    if (!S.planned || S.editing) return;
    if (S.path !== "live" && livePossible()) { startPlan(); return renderHome(); }      // live data just arrived
    if (S.path === "live") await runPlan(true);
    else if (Date.now() - (S.netAt || 0) > 20000) { runNet(); renderHome(); }        // keep "leave in" counting down
  };
  if (S.planned && !S.editing) {
    if (!S.netRes && !S.planRes) { startPlan(); if (S.path === "net") renderHome(); }      // reopened on an earlier trip: show its answer
    else if (S.path === "live") runPlan(true);
  }
  S.timers.push(setInterval(tickCountdowns, 1000));       // live "next train" countdowns
};
// Live Green Line data (the simulator, or BMRCL's feed later) gives delay- and crowd-aware answers for trips
// on that stretch. Everything else is planned on the phone from the timetable.
function livePossible() {
  const T = S.trip;
  return T.mode === "arrive" && !!S.status?.trains?.length && corrOf(T.from) != null && corrOf(T.to) != null;
}
function startPlan() {
  const T = S.trip;
  S.planRes = null; S.planErr = null; S.netRes = null; S.delta = null;
  if (livePossible()) {
    S.path = "live";
    Object.assign(S.plan, {origin: corrOf(T.from), dest: corrOf(T.to), by: T.by});
    runPlan();
  } else { S.path = "net"; runNet(); }
}
function runNet() {
  const T = S.trip, P = S.plan;
  S.netAt = Date.now();
  if (!S.netReady) { S.planErr = t("The timetable hasn't loaded yet. Check your connection and try again."); return; }
  const now = svc(), time = T.mode === "now" ? now.minute : svcMin(T.by);
  S.netRes = NW.planTrip(now.date, now.minute, {from: T.from, to: T.to, mode: T.mode === "arrive" ? "arrive" : "depart",
    time, walk: P.walk, stepfree: P.stepfree});
  S.planErr = null;
}
// with a saved trip coming up (or a trip planned earlier today) open straight on the answer
function autoPick() {
  const now = svc().minute, trips = (S.profile.savedTrips || []).map(normTrip).filter(x => x && x.from && x.to);
  const up = trips.filter(x => x.by && svcMin(x.by) > now + 10).sort((a, b) => svcMin(a.by) - svcMin(b.by))[0];
  if (up) { Object.assign(S.trip, {from: up.from, to: up.to, by: up.by, mode: up.mode || "arrive"}); S.planned = true; return; }
  const last = LS.get("lastTrip", null);
  if (last && last.day === ymd(new Date()) && last.mode !== "now" && svcMin(last.by) > now + 5) {
    Object.assign(S.trip, {from: last.from, to: last.to, by: last.by, mode: last.mode}); S.planned = true;
  }
}
function renderHome() {
  const formMode = !S.planned || S.editing;
  const live = S.path === "live";
  $("hAnswer").innerHTML = formMode ? `<div class="greet">${S.profile.name ? t("Namaskara, {n}", {n: esc(S.profile.name.split(" ")[0])}) : t("Namaskara")}</div>` : live ? answerCard() : netAnswer();
  $("hForm").innerHTML = formMode ? planForm() : "";
  $("hChips").innerHTML = formMode ? tripChips() : "";
  $("hNext").innerHTML = formMode ? nextCard() : "";
  $("pRes").innerHTML = formMode ? "" : live ? planDetails() : netDetails();
  updateAgo();
}
function planForm() {
  const T = S.trip, P = S.plan;
  const timeLbl = T.mode === "arrive" ? t("Be at {s} by", {s: esc(nName(T.to))}) : t("Leave at");
  return `<div class="card">
    <div class="odpair field">
      <button class="odbtn" data-act="pickSt" data-k="from"><span class="dot"></span><span><small>${t("From")} ${lineDots(T.from)}</small><b>${esc(nName(T.from))}</b></span></button>
      <div class="odsep"></div>
      <button class="odbtn" data-act="pickSt" data-k="to"><span class="dot to"></span><span><small>${t("To")} ${lineDots(T.to)}</small><b>${esc(nName(T.to))}</b></span></button>
      <button class="iconbtn swap" data-act="swap" title="${t("Swap")}" aria-label="${t("Swap")}">${icon("swap")}</button>
    </div>
    <div class="seg field">${[["now", "Leave now"], ["depart", "Leave at"], ["arrive", "Arrive by"]].map(([k, l]) => `<button class="${T.mode === k ? "on" : ""}" data-act="tmode" data-v="${k}">${t(l)}</button>`).join("")}</div>
    <div class="row field" style="gap:12px;align-items:flex-end">
      ${T.mode !== "now" ? `<div class="grow"><label class="f">${timeLbl}</label><button class="fieldbtn tnum" data-act="pickTime">${icon("clock")}${esc(T.by)}</button></div>` : `<div class="grow small muted" style="padding-bottom:10px">${t("Next trains from {s}", {s: esc(nName(T.from))})}</div>`}
      <div><label class="f">${t("Walk to station")}</label><div class="stepper"><button data-act="walk" data-v="-1" aria-label="−">${icon("minus", "sm")}</button><b class="tnum" id="walkV">${P.walk} ${t("min")}</b><button data-act="walk" data-v="1" aria-label="+">${icon("plus", "sm")}</button></div></div>
    </div>
    <div class="toggle">${icon("wheelchair")}<div class="t"><b>${t("Step-free")}</b><span class="small muted">${t("Lifts only. Adds time and checks the lifts are working")}</span></div><button class="sw ${P.stepfree ? "on" : ""}" data-act="tog" data-k="stepfree" aria-label="${t("Step-free")}"></button></div>
    ${S.status?.trains?.length ? `<div class="toggle">${icon("smile")}<div class="t"><b>${t("Avoid packed trains")}</b><span class="small muted">${t("Uses live coach crowding where we have it")}</span></div><button class="sw ${P.avoid ? "on" : ""}" data-act="tog" data-k="avoid" aria-label="${t("Avoid packed trains")}"></button></div>` : ""}
    <button class="btn full" data-act="plan" style="margin-top:10px">${T.mode === "arrive" ? t("When should I leave?") : t("Find my train")}</button>
    ${S.planned ? `<button class="btn full quiet" data-act="cancelEdit" style="margin-top:8px">${t("Cancel")}</button>` : ""}
  </div>`;
}
function tripLine() {
  const P = S.plan;
  return `<button class="tripline" data-act="editPlan">${icon("pin", "sm")}<span class="grow"><b>${esc(stName(P.origin))}</b> → <b>${esc(stName(P.dest))}</b> · ${t("by")} <span class="tnum">${esc(P.by)}</span></span><span class="edit">${icon("edit", "sm")}${t("Edit")}</span></button>`;
}
function answerCard() {
  const res = S.planRes;
  if (S.planErr) return `<div class="answer late">${tripLine()}<div class="k">${t("Couldn't plan this trip")}</div><div class="small" style="margin-top:6px">${esc(S.planErr)}</div></div>`;
  if (!res) return `<div class="answer">${tripLine()}<div class="k">${t("Leave in")}</div>${skel("150px", 44, "margin:4px 0 10px")}${skel("85%", 12)}</div>`;
  const r = res.r, P = S.plan;
  if (r.status === "none" || !r.recommended) return `<div class="answer late">${tripLine()}<div class="k">${t("No trains found")}</div><div class="small" style="margin-top:6px">${t("No train gets you there by then. Try a later time.")}</div><button class="btn quiet sm" data-act="pickTimeReplan" style="margin-top:10px">${icon("clock", "sm")}${t("Change time")}</button></div>`;
  const o = r.recommended, late = r.status !== "ok", leaveIn = Math.round(o.leave_in);
  // notice when the recommended leave time moves
  const key = `${P.origin}-${P.dest}-${P.by}`;
  if (S.lastKey === key && S.lastLeaveAt && S.lastLeaveAt !== o.leave_at) {
    S.delta = {diff: toMin(o.leave_at) - toMin(S.lastLeaveAt), until: Date.now() + 45000, fresh: true};
    if (navigator.vibrate) navigator.vibrate(40);
  } else if (S.lastKey !== key) S.delta = null;
  S.lastKey = key; S.lastLeaveAt = o.leave_at;
  const D = S.delta && S.delta.until > Date.now() && S.delta.diff ? S.delta : null;
  const fresh = D && D.fresh; if (D) D.fresh = false;
  const deltaHtml = D ? `<span class="delta ${D.diff > 0 ? "later" : ""} ${fresh ? "new" : ""}">${icon(D.diff > 0 ? "down" : "up", "sm")}${D.diff > 0 ? t("{n} min later", {n: D.diff}) : t("{n} min earlier", {n: -D.diff})}</span>` : "";
  return `<div class="answer ${late ? "late" : ""}">${tripLine()}
    <div class="k">${late ? t("You may be late · best option: leave in") : t("Leave in")}</div>
    <div><span class="v tnum ${fresh ? "bump" : ""}">${leaveIn < 1 ? t("Leave now") : t("{n} min", {n: leaveIn})}</span>${deltaHtml}</div>
    <div class="facts"><span>${icon("walk", "sm")}${t("Leave")} <b class="tnum">${esc(o.leave_at)}</b></span><span>${icon("train", "sm")}${t("Train")} <b>${esc(o.train)}</b> <span class="tnum">${esc(o.board_at)}</span></span><span>${icon("pin", "sm")}${t("Arrive")} <b class="tnum">${esc(o.arrive)}</b></span></div>
    ${late ? `<div class="small" style="margin-top:8px;color:var(--warn)">${t("Could arrive as late as {a}; you wanted {b}.", {a: esc(o.arrive_worst), b: esc(r.arrive_by)})}</div>`
      : r.slack_min >= 1 ? `<div class="small muted" style="margin-top:8px">${t("{n} min to spare", {n: Math.round(r.slack_min)})}</div>` : ""}
  </div>`;
}
function planDetails() {
  const res = S.planRes;
  if (!res) return skelCard(5);
  const {r, eq, conns} = res;
  if (r.status === "none" || !r.recommended) return "";
  const P = S.plan, o = r.recommended;
  const pct = Math.round(o.crowd.coaches.reduce((a, c) => a + c.pct, 0) / o.crowd.coaches.length);
  const lvl = pct >= 60 ? "high" : pct >= 30 ? "medium" : "low";
  const lift = s => eq.filter(e => e.station_id === s && e.type === "lift");
  const liftWarn = P.stepfree ? [P.origin, P.dest].filter(s => lift(s).length && !lift(s).some(l => l.working)) : [];
  const conn = conns.find(c => c.station_id === P.dest);
  const ca = conn && conn.arrivals.find(a => a.train === o.train);
  const female = womenTips();
  const others = [...(r.comfort ? [{...r.comfort, comfort: true}] : []), ...(r.alternatives || [])];
  return `
    ${liftWarn.map(s => `<div class="banner bad">${icon("wheelchair")}<div>${t("The lift at {s} is out of service (reported by station staff). Ask at the Customer Care counter for help, or call {p}.", {s: `<b>${esc(stName(s))}</b>`, p: esc(S.meta.helpline.phone)})}</div></div>`).join("")}
    <div class="card">
      <div class="between" style="margin-bottom:12px"><b>${t("Your trip")}</b>${agoTag()}</div>
      <div class="timeline">
        <div class="tl"><b class="tnum">${esc(o.leave_at)} · ${t("Leave")}</b><span class="small muted">${t("{w} min walk to {s}", {w: P.walk, s: esc(stName(P.origin))})}${P.stepfree ? " " + t("+ 3 min for lifts") : ""} ${t("+ 2 min on the platform")}</span></div>
        <div class="tl"><b class="tnum">${esc(o.board_at)} · ${t("Board train {x}", {x: esc(o.train)})}</b><span class="small muted">${esc(stName(P.origin))} · ${towards(P.dest > P.origin ? 0 : 1)}</span>
          <div class="chips" style="margin-top:6px">${o.delay_origin >= .75 ? `<span class="pill delayed">+${Math.round(o.delay_origin)} ${t("min late")}</span>` : `<span class="pill good">${t("On time")}</span>`}
            ${o.cause && o.cause.key !== "none" ? `<span class="chip">${iconFor(o.cause.icon, "sm")} ${esc(causeText(o.cause))}</span>` : ""}</div>
          <div class="crowdbar"><span class="muted">${t("Crowding")}</span><i><u style="width:${Math.min(100, pct)}%;background:var(--${lvl === "high" ? "high" : lvl === "medium" ? "med" : "low"})"></u></i><span class="lvl ${lvl}">${t(lvl)}</span></div>
          ${female ? `<div class="note row" style="margin-top:6px">${icon("female", "sm")} ${t("Coach 1, at the front of the train, is reserved for women.")}</div>` : ""}
        </div>
        <div class="tl end"><b class="tnum">${esc(o.arrive)} · ${t("Arrive {s}", {s: esc(stName(P.dest))})}</b><span class="small muted">${t("{n} min ride", {n: Math.round(o.ride_min)})} · ${t("latest {x}", {x: esc(o.arrive_worst)})}</span>
          ${conn ? `<div class="small row" style="margin-top:6px"><span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${conn.color}"></span> ${ca && ca.connection ? esc(ca.connection.text) : t("{l} trains every {n} min", {l: esc(lineName(conn.line)), n: conn.headway})}</div>` : ""}
        </div>
      </div>
      ${o.projected ? `<div class="note" style="margin-top:6px">${t("Train {x} hasn't started this trip yet, so its delay is estimated from the trip it's on now.", {x: esc(o.train)})}</div>` : ""}
      ${tripActions()}
    </div>
    ${others.length ? `<div class="card"><b>${t("Other options")}</b>${others.map(a => `<div class="opt">${icon(a.comfort ? "smile" : "clock")}<div class="grow"><b class="tnum">${t("Leave {x}", {x: esc(a.leave_at)})}</b>${a.comfort ? ` <span class="small muted">· ${t("less crowded")}</span>` : ""}<div class="small muted tnum">${t("Train")} ${esc(a.train)} ${esc(a.board_at)} · ${t("arrive {x}", {x: esc(a.arrive)})}</div></div><span class="lvl ${a.crowd.level}">${t(a.crowd.level)}</span></div>`).join("")}</div>` : ""}
    <p class="note center">${t("Leave times use the slow end of the predicted delay range, so you still make it if the train runs late.")}</p>`;
}
// ---------------------------------------------------------- Home: the next trains, before you ask
// Station shown: one you picked for this card, else the nearest (if you shared location), else your
// station, else where your last trip started.
const homeStation = () => LS.get("nextSt", null) || S.near?.id || netIdOf(S.profile.station) || S.trip.from;
function cdText(dep) {
  const sec = Math.round((dep - svc().minute) * 60);
  if (sec < 30) return t("Now");
  if (sec < 600) return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
  return t("{n} min", {n: Math.round(sec / 60)});
}
function nextCard() {
  if (!S.netReady) return "";
  const id = homeStation(), {date, minute} = svc();
  const groups = NW.board(date, id, minute, 3).slice(0, 4);
  const why = LS.get("nextSt", null) === id ? t("Your pick") : S.near?.id === id ? `${t("Nearest to you")} · ${fmtDist(S.near.m)}`
    : netIdOf(S.profile.station) === id ? t("Your station") : t("Where your last trip started");
  return `<div class="card nextcard">
    <div class="between" style="align-items:flex-start;gap:10px"><div class="grow"><div class="small muted">${esc(why)}</div><button class="nc-st linkish" data-act="stationInfo" data-v="${id}">${esc(nName(id))} ${lineDots(id)} ${icon("chevR", "sm")}</button></div>
      <div class="row" style="gap:6px;flex:none"><button class="iconbtn" data-act="nearMe" title="${t("Nearest station")}" aria-label="${t("Nearest station")}">${icon("pin")}</button>
      <button class="iconbtn" data-act="nextSt" title="${t("Change station")}" aria-label="${t("Change station")}">${icon("edit", "sm")}</button></div></div>
    ${groups.length ? groups.map(g => {
      const L = NW.lineOf(g.line), x = g.trains[0], later = g.trains.slice(1);
      return `<div class="ncrow"><span class="lbar" style="background:${L.color}"></span>
        <div class="grow"><b class="clip">${t("towards {h}", {h: esc(shortName(g.towards))})}</b>
          <div class="small muted clip">${x.endsAt ? t("ends at {s}", {s: esc(shortName(x.endsAt))}) + " · " : ""}${later.length ? t("then {x}", {x: later.map(y => hhmm(y.dep)).join(", ")}) : ""}</div></div>
        <span class="cd tnum" data-dep="${x.dep}" style="background:${L.color};color:${L.text}">${cdText(x.dep)}</span></div>`;
    }).join("") : `<div style="padding:8px 0">${empty("train", t("No more trains today"), t("Trains start again in the morning."))}</div>`}
    <button class="btn quiet sm" data-act="planFromHere" style="margin-top:10px">${icon("arrowR", "sm")}${t("Plan a trip from here")}</button></div>`;
}
function tickCountdowns() {
  let stale = false;
  document.querySelectorAll(".cd[data-dep]").forEach(el => {
    const dep = +el.dataset.dep, sec = (dep - svc().minute) * 60;
    el.textContent = cdText(dep);
    el.classList.toggle("soon", sec < 90 && sec > -30);        // the train is close: gentle pulse
    if (sec < -30) stale = true;
  });
  if (stale && $("hNext") && (!S.planned || S.editing)) $("hNext").innerHTML = nextCard();
}
const fmtDist = m => m < 1000 ? t("{n} m", {n: Math.round(m / 10) * 10}) : t("{n} km", {n: (m / 1000).toFixed(1)});
function nearest(lat, lon) {
  const R = 6371000, rad = x => x * Math.PI / 180;
  let best = null;
  for (const st of NW.net().stations) {
    const dLat = rad(st.lat - lat), dLon = rad(st.lon - lon);
    const a = Math.sin(dLat / 2) ** 2 + Math.cos(rad(lat)) * Math.cos(rad(st.lat)) * Math.sin(dLon / 2) ** 2;
    const m = 2 * R * Math.asin(Math.sqrt(a));
    if (!best || m < best.m) best = {id: st.id, m};
  }
  return best;
}
// location is only asked for when you tap the pin, and never leaves the phone
ACT.nearMe = () => {
  if (!navigator.geolocation) return toast(t("Location isn't available on this phone."));
  toast(t("Finding the nearest station…"));
  navigator.geolocation.getCurrentPosition(pos => {
    const n = nearest(pos.coords.latitude, pos.coords.longitude);
    S.near = n; S.loc = {lat: pos.coords.latitude, lon: pos.coords.longitude}; LS.set("nextSt", null);
    if (n.m > 5000) toast(t("The nearest station, {s}, is {d} away.", {s: nName(n.id), d: fmtDist(n.m)}));
    if ($("hNext")) $("hNext").innerHTML = nextCard();
  }, err => toast(err.code === 1 ? t("Location permission is off. You can pick a station instead.") : t("Couldn't find your location. Try again outdoors.")),
  {enableHighAccuracy: false, timeout: 10000, maximumAge: 300000});
};
ACT.nextSt = () => pickNet(t("Show trains from"), homeStation(), null, "", id => { LS.set("nextSt", id); $("hNext").innerHTML = nextCard(); });
ACT.planFromHere = () => {
  const id = homeStation();
  if (id === S.trip.to) S.trip.to = S.trip.from;
  S.trip.from = id;
  if (S.near?.id === id && S.near.m < 3000) { S.plan.walk = Math.max(1, Math.round(S.near.m / 75)); }   // ~75 m a minute on foot
  savePlanPrefs(); renderHome(); document.querySelector(".odbtn[data-k=to]")?.scrollIntoView({behavior: "smooth", block: "center"});
};
// one-tap saved trips: an emoji from the name you gave it
const tripEmoji = l => /work|office|job|ಕೆಲಸ|ಆಫೀಸ್/i.test(l) ? "💼" : /home|house|ಮನೆ/i.test(l) ? "🏠" : /college|school|class|uni|ಕಾಲೇಜು|ಶಾಲೆ/i.test(l) ? "🎓"
  : /gym|sport/i.test(l) ? "🏋️" : /hospital|doctor|clinic/i.test(l) ? "🏥" : /mall|shop|market/i.test(l) ? "🛍️" : /friend|family|amma|appa/i.test(l) ? "❤️" : "⭐";
function tripChips() {
  const trips = (S.profile.savedTrips || []).map(normTrip).filter(x => x && x.from && x.to);
  if (!trips.length) return "";
  return `<div class="tripchips">${trips.map((x, i) => `<button class="tripchip" data-act="useTrip" data-i="${i}"><span class="em">${tripEmoji(x.label || "")}</span>
    <span class="grow"><b class="clip">${esc(x.label || nName(x.from) + " → " + nName(x.to))}</b><small class="clip">${esc(nName(x.from))} → ${esc(nName(x.to))}${x.by ? " · " + esc(x.by) : ""}</small></span></button>`).join("")}</div>`;
}

// ---------------------------------------------------------- station page: best time, gates, first / last trains
const DAYKINDS = [["weekday", "Weekday"], ["saturday", "Saturday"], ["sunday", "Sunday"]];
const metersBetween = (a, b) => { const R = 6371000, rad = x => x * Math.PI / 180, dLat = rad(b.lat - a.lat), dLon = rad(b.lon - a.lon);
  return 2 * R * Math.asin(Math.sqrt(Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLon / 2) ** 2)); };
const gateLabel = e => (e.name || "").replace(/^(Entrance|Exit|Gate)\s*/i, "").trim();
const mapsWalk = e => `https://www.google.com/maps/dir/?api=1&destination=${e.lat},${e.lon}&travelmode=walking`;
// hours in a row with the same level, as "11:00–16:00"
function spans(hours, level) {
  const out = []; let a = null;
  hours.forEach((h, i) => {
    const on = h.level === level;
    if (on && a == null) a = h.hour;
    if ((!on || i === hours.length - 1) && a != null) { const end = on ? h.hour + 1 : h.hour; if (end - a >= 1) out.push([a, end]); a = null; }
  });
  return out;
}
function bestTimeChart(id, kind) {
  const all = NW.crowdDay(id, kind), open = all.filter(h => h.hour >= 5 && h.hour <= 23 && h.entries > 0);
  if (!open.length) return `<div class="small muted">${t("No ridership data for this station yet.")}</div>`;
  const max = Math.max(...open.map(h => h.entries)), nowH = Math.floor(svc().minute / 60) % 24;
  const isToday = NW.dayType(svc().date) === kind || (kind === "weekday" && NW.dayType(svc().date) === "holiday");
  const quiet = spans(open, "low").sort((a, b) => (b[1] - b[0]) - (a[1] - a[0]))[0];
  const busy = open.reduce((a, h) => h.entries > a.entries ? h : a);
  const fmtH = h => String(h % 24).padStart(2, "0") + ":00";
  return `<div class="chart" role="img" aria-label="${t("How busy {s} usually is each hour", {s: esc(nName(id))})}">
      ${open.map(h => `<div class="bar ${h.level} ${isToday && h.hour === nowH ? "now" : ""}" style="height:${Math.max(6, Math.round(h.entries / max * 100))}%" title="${fmtH(h.hour)} · ${t(h.level)}"></div>`).join("")}
    </div>
    <div class="chartx small muted tnum"><span>${fmtH(open[0].hour)}</span><span>12:00</span><span>${fmtH(open[open.length - 1].hour)}</span></div>
    <div class="legend2 small"><span><i class="low"></i>${t("quiet")}</span><span><i class="medium"></i>${t("busy")}</span><span><i class="high"></i>${t("packed")}</span>${isToday ? `<span><i class="nowk"></i>${t("now")}</span>` : ""}</div>
    <p class="small" style="margin:8px 0 0">${quiet ? t("Usually quietest {a}–{b}.", {a: fmtH(quiet[0]), b: fmtH(quiet[1])}) + " " : ""}${t("Busiest around {x}.", {x: fmtH(busy.hour)})}</p>`;
}
ACT.stationInfo = el => openStation(el.dataset.v);
function openStation(id, kind) {
  const st = NW.station(id); if (!st) return;
  kind = kind || (["saturday", "sunday"].includes(NW.dayType(svc().date)) ? NW.dayType(svc().date) : "weekday");
  const me = S.loc;
  const gates = st.entrances.map(e => ({...e, m: me ? metersBetween(me, e) : null}));
  const near = me ? gates.reduce((a, e) => !a || e.m < a.m ? e : a, null) : null;
  const hours = NW.stationHours(svc().date, id);
  document.querySelectorAll(".sheet").forEach(x => x.remove());
  openSheet(`${sheetHead(esc(nName(id)))}
    <div class="small muted" style="margin:-6px 0 10px">${esc(st.name !== nName(id) ? st.name : "")}${st.kn ? (st.name !== nName(id) ? " · " : "") + esc(st.kn) : ""}</div>
    <div class="row wrap" style="gap:6px;margin-bottom:14px">${st.lines.map(lineChip).join("")}${st.step_free ? `<span class="chip">${icon("wheelchair", "sm")}${t("Step-free")}</span>` : ""}</div>
    <h2 style="margin-top:0">${t("Best time to travel")}</h2>
    <div class="seg" style="margin-bottom:10px">${DAYKINDS.map(([k, l]) => `<button class="${k === kind ? "on" : ""}" data-act="stDay" data-st="${id}" data-v="${k}">${t(l)}</button>`).join("")}</div>
    ${bestTimeChart(id, kind)}
    <p class="note" style="margin-top:6px">${t("From BMRCL ridership data: people entering this station each hour.")}</p>
    <h2>${t("Gates")}</h2>
    ${gates.length ? `<div class="card tight">${gates.map(e => `<div class="gate ${near === e ? "near" : ""}">
        <span class="gl">${esc(gateLabel(e).length <= 3 && gateLabel(e) ? gateLabel(e) : "•")}</span>
        <div class="grow"><b>${esc(e.name)}</b>${near === e ? ` <span class="pill good">${t("Nearest to you")}</span>` : ""}
          <div class="small muted">${[e.note ? esc(e.note) : "", e.mins ? t("about {n} min to the platform", {n: Math.round(e.mins)}) : "", e.m != null ? fmtDist(e.m) : ""].filter(Boolean).join(" · ")}</div></div>
        <a class="btn quiet sm" href="${mapsWalk(e)}" target="_blank" rel="noopener">${icon("walk", "sm")}${t("Directions")}</a></div>`).join("")}</div>
      ${me ? "" : `<button class="linkbtn small" data-act="gateNear" data-v="${id}">${icon("pin", "sm")} ${t("Show the gate nearest to me")}</button>`}`
    : `<div class="small muted">${t("Gate details aren't available for this station yet.")}</div>`}
    <h2>${t("First and last trains")}</h2>
    <div class="card tight">${hours.map(h => { const L = NW.lineOf(h.line); return `<div class="lrow"><span class="lbar" style="background:${L.color}"></span>
      <div class="grow"><b class="clip">${t("towards {h}", {h: esc(shortName(h.towards))})}</b><div class="small muted">${esc(t(L.name))}</div></div>
      <div class="right small tnum"><b>${hhmm(h.first)} – ${hhmm(h.last)}</b></div></div>`; }).join("") || `<div class="small muted">${t("No trains today")}</div>`}</div>
    <button class="btn full" data-act="planFromSt" data-v="${id}" style="margin-top:14px">${t("Plan a trip from here")}</button>`, "tall");
}
ACT.stDay = el => openStation(el.dataset.st, el.dataset.v);
ACT.gateNear = el => {
  if (!navigator.geolocation) return toast(t("Location isn't available on this phone."));
  navigator.geolocation.getCurrentPosition(pos => { S.loc = {lat: pos.coords.latitude, lon: pos.coords.longitude}; openStation(el.dataset.v); },
    () => toast(t("Location permission is off.")), {timeout: 10000, maximumAge: 120000});
};
ACT.planFromSt = el => { document.querySelectorAll(".sheet").forEach(x => x.remove()); LS.set("nextSt", el.dataset.v); S.near = null;
  if (S.view !== "home") go("home"); S.planned = false; S.editing = false; ACT.planFromHere(); };

// a drawn map of the trip: one coloured bar per line, sized by ride time, dots where you change
function tripMap(b) {
  const total = b.legs.reduce((a, l) => a + (l.arr - l.dep), 0) || 1;
  const stops = [b.legs[0].from, ...b.legs.map(l => l.to)];
  return `<div class="tripmap" aria-hidden="true">
    <div class="tm-bars">${b.legs.map(l => { const L = NW.lineOf(l.line);
      return `<div class="tm-leg" style="flex:${Math.max(.12, (l.arr - l.dep) / total)};background:${L.color}"><span style="color:${L.text}">${Math.round(l.arr - l.dep)}′</span></div>`; }).join(`<div class="tm-chg"></div>`)}</div>
    <div class="tm-names small"><span class="a">${esc(nName(stops[0]))}</span>
      ${stops.length > 2 ? `<span class="m">${icon("transfer", "sm")} ${stops.slice(1, -1).map(id => esc(nName(id))).join(", ")}</span>` : ""}
      <span class="z">${esc(nName(stops[stops.length - 1]))}</span></div></div>`;
}

// ---------------------------------------------------------- add to home screen (from the second visit)
const standalone = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
const isIOS = () => /iphone|ipad|ipod/i.test(navigator.userAgent);
function installCard() {
  if (standalone() || LS.get("installed", false) || LS.get("visits", 0) < 2) return "";
  if (Date.now() - LS.get("installNo", 0) < 14 * 864e5) return "";
  if (!S.installEvt && !isIOS()) return "";
  return `<div class="card install row" style="gap:12px">${LOGO(40)}<div class="grow"><b>${t("Add NammaPrayana to your home screen")}</b>
      <div class="small muted">${isIOS() && !S.installEvt ? t("Tap Share, then \"Add to Home Screen\".") : t("Opens in one tap and works offline, underground too.")}</div></div>
    <div class="col" style="gap:6px;flex:none">${S.installEvt ? `<button class="btn sm" data-act="install">${t("Add")}</button>` : ""}<button class="linkbtn small" data-act="installNo">${t("Not now")}</button></div></div>`;
}
ACT.install = async () => {
  const e = S.installEvt; if (!e) return;
  e.prompt(); const r = await e.userChoice.catch(() => null);
  S.installEvt = null; if (r?.outcome !== "accepted") LS.set("installNo", Date.now());
  $("hInstall").innerHTML = "";
};
ACT.installNo = () => { LS.set("installNo", Date.now()); $("hInstall").innerHTML = ""; };

// ---------------------------------------------------------- share a trip, leave-time reminders
function tripFacts() {
  const T = S.trip;
  if (S.path === "live" && S.planRes?.r?.recommended) {
    const o = S.planRes.r.recommended;
    return {from: T.from, to: T.to, leave: svcMin(o.leave_at), board: svcMin(o.board_at), arrive: svcMin(o.arrive), via: ""};
  }
  const b = S.netRes?.best; if (!b) return null;
  return {from: T.from, to: T.to, leave: b.leave, board: b.board, arrive: b.arrive,
    via: b.changes ? b.legs.slice(0, -1).map(l => nName(l.to)).join(", ") : ""};
}
ACT.shareTrip = async () => {
  const f = tripFacts(); if (!f) return;
  const link = `${location.origin}/app#go=${f.from}-${f.to}`;
  const text = t("I'm taking the metro from {a} at {b} and should reach {c} around {d}.", {a: nName(f.from), b: hhmm(f.board), c: nName(f.to), d: hhmm(f.arrive)})
    + (f.via ? " " + t("Changing at {x}.", {x: f.via}) : "");
  try {
    if (navigator.share) { await navigator.share({title: "NammaPrayana", text, url: link}); return; }
  } catch (e) { if (e.name === "AbortError") return; }
  window.open("https://wa.me/?text=" + encodeURIComponent(text + "\n" + link), "_blank", "noopener");
};
// the trip's leave time as a real date (the service day runs past midnight)
const tripDate = minute => { const d = new Date(svc().date); d.setHours(0, 0, 0, 0); return new Date(d.getTime() + minute * 60000); };
ACT.remind = () => {
  const f = tripFacts(); if (!f) return;
  const at = f.leave - 5;
  if (at < svc().minute) return toast(t("It's already time to go!"));
  openSheet(`${sheetHead(t("Remind me to leave"))}
    <p class="small muted" style="margin-top:0">${t("Leave {a} at {b} for the {c} train.", {a: esc(nName(f.from)) , b: hhmm(f.leave), c: hhmm(f.board)})}</p>
    <button class="callbtn" data-act="remindCal" style="width:100%">${icon("calendar", "lg")}<div>${t("Add to my calendar")}<small>${t("Alert at {x}, even if the app is closed", {x: hhmm(at)})}</small></div></button>
    <button class="callbtn" data-act="remindNow" style="width:100%">${icon("bell", "lg")}<div>${t("Notify me at {x}", {x: hhmm(at)})}<small>${t("While NammaPrayana is open on this phone")}</small></div></button>`);
};
ACT.remindCal = el => {
  const f = tripFacts(); el.closest(".sheet").remove(); if (!f) return;
  const z = d => d.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
  const start = tripDate(f.leave), end = tripDate(f.arrive);
  const ics = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//NammaPrayana//EN", "BEGIN:VEVENT",
    `UID:${Date.now()}@nammaprayana`, `DTSTAMP:${z(new Date())}`, `DTSTART:${z(start)}`, `DTEND:${z(end)}`,
    `SUMMARY:${t("Metro: {a} → {b}", {a: nName(f.from), b: nName(f.to)})}`,
    `DESCRIPTION:${t("Leave at {x}. Train at {y}, arrive about {z}.", {x: hhmm(f.leave), y: hhmm(f.board), z: hhmm(f.arrive)})}${f.via ? " " + t("Changing at {x}.", {x: f.via}) : ""}`,
    "BEGIN:VALARM", "TRIGGER:-PT5M", "ACTION:DISPLAY", `DESCRIPTION:${t("Time to leave for the metro")}`, "END:VALARM",
    "END:VEVENT", "END:VCALENDAR"].join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([ics], {type: "text/calendar"}));
  a.download = "metro-trip.ics"; document.body.appendChild(a); a.click(); a.remove();
  toast(t("Open the file to add it to your calendar"));
};
ACT.remindNow = async el => {
  const f = tripFacts(); el.closest(".sheet").remove(); if (!f) return;
  if (!("Notification" in window)) return toast(t("Notifications aren't available here. Use the calendar option."));
  const ok = Notification.permission === "granted" || (await Notification.requestPermission()) === "granted";
  if (!ok) return toast(t("Notifications are off. Use the calendar option instead."));
  clearTimeout(S.remindT);
  const ms = tripDate(f.leave - 5) - Date.now();
  S.remindT = setTimeout(async () => {
    const body = t("Leave in 5 min for the {x} train from {s}.", {x: hhmm(f.board), s: nName(f.from)});
    try { const reg = await navigator.serviceWorker?.getRegistration(); reg ? reg.showNotification("NammaPrayana", {body, icon: "/static/app/icon-192.png", tag: "leave"}) : new Notification("NammaPrayana", {body}); }
    catch (e) { new Notification("NammaPrayana", {body}); }
    if (navigator.vibrate) navigator.vibrate([200, 100, 200]);
  }, Math.max(0, ms));
  toast(t("We'll remind you at {x}", {x: hhmm(f.leave - 5)}));
};

const tripActions = () => `<div class="row wrap tripact" style="margin-top:12px;gap:8px">
  <button class="btn ghost sm" data-act="remind">${icon("bell", "sm")}${t("Remind me")}</button>
  <button class="btn ghost sm" data-act="shareTrip">${icon("whatsapp", "sm")}${t("Share")}</button>
  <button class="btn ghost sm" data-act="saveTrip">${icon("star", "sm")}${t("Save")}</button></div>`;

function netTripLine() {
  const T = S.trip;
  const when = T.mode === "arrive" ? `${t("by")} <span class="tnum">${esc(T.by)}</span>` : T.mode === "depart" ? `${t("from")} <span class="tnum">${esc(T.by)}</span>` : t("now");
  return `<button class="tripline" data-act="editPlan">${icon("pin", "sm")}<span class="grow"><b>${esc(nName(T.from))}</b> → <b>${esc(nName(T.to))}</b> · ${when}</span><span class="edit">${icon("edit", "sm")}${t("Edit")}</span></button>`;
}
function netAnswer() {
  const R = S.netRes, T = S.trip;
  if (S.planErr) return `<div class="answer late">${netTripLine()}<div class="k">${t("Couldn't plan this trip")}</div><div class="small" style="margin-top:6px">${esc(S.planErr)}</div></div>`;
  if (!R) return `<div class="answer">${netTripLine()}<div class="k">${t("Leave in")}</div>${skel("150px", 44, "margin:4px 0 10px")}${skel("85%", 12)}</div>`;
  if (R.error === "same") return `<div class="answer late">${netTripLine()}<div class="k">${t("Pick two different stations.")}</div></div>`;
  if (R.error) {
    const from = esc(nName(T.from));
    const msg = R.afterLast
      ? t("No more trains today for this trip.") + (R.firstTomorrow != null ? " " + t("The first train from {s} tomorrow is at about {x}.", {s: from, x: hhmm(R.firstTomorrow)}) : "")
      : t("No train gets you to {s} by {b}.", {s: esc(nName(T.to)), b: esc(T.by)}) + (R.first != null ? " " + t("Trains from {s} start at about {x} today.", {s: from, x: hhmm(R.first)}) : "");
    return `<div class="answer late">${netTripLine()}<div class="k">${R.afterLast ? t("Last train has gone") : t("Too early")}</div><div class="small" style="margin-top:6px">${msg}</div>
      <button class="btn quiet sm" data-act="pickTimeReplan" style="margin-top:10px">${icon("clock", "sm")}${t("Change time")}</button></div>`;
  }
  const b = R.best, leaveIn = Math.round(b.leave - svc().minute);
  const big = leaveIn < 1 ? t("Leave now") : leaveIn >= 90 ? `${t("At")} ${hhmm(b.leave)}` : t("{n} min", {n: leaveIn});
  const path = b.legs.map(l => lineChip(l.line)).join(`<span class="arrow">${icon("arrowR", "sm")}</span>`);
  return `<div class="answer colored" style="--ac:${NW.lineOf(b.legs[0].line).color}">${netTripLine()}
    <div class="lpath">${path}</div>
    <div class="k">${leaveIn >= 90 ? t("Leave") : t("Leave in")}</div>
    <div><span class="v tnum ${leaveIn < 1 ? "go" : ""}">${big}</span></div>
    <div class="facts"><span>${icon("walk", "sm")}${t("Leave")} <b class="tnum">${hhmm(b.leave)}</b></span><span>${icon("train", "sm")}${t("Train")} <b class="tnum">${hhmm(b.board)}</b></span><span>${icon("pin", "sm")}${t("Arrive")} <b class="tnum">${hhmm(b.arrive)}</b></span></div>
    <div class="small" style="margin-top:8px;opacity:.92">${b.changes ? (b.changes === 1 ? t("1 change") : t("{n} changes", {n: b.changes})) : t("Direct")} · ${t("{n} min ride", {n: Math.round(b.ride)})}${b.fare ? ` · ₹${b.fare}` : ""}</div>
  </div>`;
}
function netDetails() {
  const R = S.netRes;
  if (!R || R.error) return "";
  const b = R.best, T = S.trip, P = S.plan, female = womenTips(), c = b.crowd;
  const eq = S.eqCache || [];
  const liftDown = P.stepfree ? [T.from, T.to].filter(id => { const k = corrOf(id); if (k == null) return false;
    const l = eq.filter(e => e.station_id === k && e.type === "lift"); return l.length && !l.some(x => x.working); }) : [];
  const noLift = P.stepfree ? [T.from, T.to].filter(id => NW.station(id) && !NW.station(id).step_free) : [];
  const crowdLine = c ? `<div class="crowdbar"><span class="muted">${t("Usually")}</span><i><u style="width:${c.level === "high" ? 90 : c.level === "medium" ? 55 : 22}%;background:var(--${c.level === "high" ? "high" : c.level === "medium" ? "med" : "low"})"></u></i><span class="lvl ${c.level}">${t(c.level)}</span></div>
    <div class="small muted">${t("How busy {s} usually is at this hour (BMRCL ridership).", {s: esc(nName(T.from))})} <button class="linkbtn small" data-act="stationInfo" data-v="${T.from}">${t("Best time to travel")}</button></div>` : "";
  const legs = b.legs.map((l, i) => {
    const L = NW.lineOf(l.line), next = b.legs[i + 1];
    return `<div class="tl" style="--lc:${L.color}"><b class="tnum">${hhmm(l.dep)} · ${lineChip(l.line)} ${t("towards {h}", {h: esc(shortName(l.headsign))})}</b>
        <span class="small muted">${esc(nName(l.from))} → ${esc(nName(l.to))} · ${l.stops === 1 ? t("1 stop") : t("{n} stops", {n: l.stops})} · ${t("{n} min", {n: Math.round(l.arr - l.dep)})}</span>
        ${i === 0 ? crowdLine : ""}
        ${i === 0 && female ? `<div class="note row" style="margin-top:6px">${icon("female", "sm")} ${t("The first coach, at the front of the train, is reserved for women.")}</div>` : ""}
      </div>
      ${next ? `<div class="tl chg"><b class="tnum">${hhmm(l.arr)} · ${t("Change at {s}", {s: esc(nName(l.to))})}</b><span class="small muted">${t("Follow the signs to the {l}. We've allowed time to walk between platforms.", {l: esc(t(NW.lineOf(next.line).name))})}</span></div>` : ""}`;
  }).join("");
  const opt = (a, label) => `<div class="opt">${icon("clock")}<div class="grow"><b class="tnum">${t("Leave {x}", {x: hhmm(a.leave)})}</b>${label ? ` <span class="small muted">· ${label}</span>` : ""}<div class="small muted tnum">${t("Train")} ${hhmm(a.board)} · ${t("arrive {x}", {x: hhmm(a.arrive)})}${a.changes ? " · " + (a.changes === 1 ? t("1 change") : t("{n} changes", {n: a.changes})) : ""}</div></div></div>`;
  const others = [...(R.earlier ? [opt(R.earlier, t("more time to spare"))] : []), ...R.next.map(a => opt(a, ""))];
  return `
    ${liftDown.map(id => `<div class="banner bad">${icon("wheelchair")}<div>${t("The lift at {s} is out of service (reported by station staff). Ask at the Customer Care counter for help, or call {p}.", {s: `<b>${esc(nName(id))}</b>`, p: esc(S.meta.helpline.phone)})}</div></div>`).join("")}
    ${noLift.map(id => `<div class="banner warn">${icon("wheelchair")}<div>${t("{s} isn't listed as step-free. Call {p} before you travel.", {s: `<b>${esc(nName(id))}</b>`, p: esc(S.meta.helpline.phone)})}</div></div>`).join("")}
    <div class="card">
      <div class="between" style="margin-bottom:12px"><b>${t("Your trip")}</b><span class="small muted">${t("Timetable")}</span></div>
      ${tripMap(b)}
      <div class="timeline">
        <div class="tl"><b class="tnum">${hhmm(b.leave)} · ${t("Leave")}</b><span class="small muted">${t("{w} min walk to {s}", {w: P.walk, s: esc(nName(T.from))})}${P.stepfree ? " " + t("+ 3 min for lifts") : ""} ${t("+ 2 min on the platform")}</span></div>
        ${legs}
        <div class="tl end"><b class="tnum">${hhmm(b.arrive)} · ${t("Arrive {s}", {s: esc(nName(T.to))})}</b><span class="small muted">${t("{n} min ride", {n: Math.round(b.ride)})}</span>
          ${(NW.station(T.to)?.entrances || []).length ? `<button class="exitrow" data-act="stationInfo" data-v="${T.to}">${icon("door", "sm")}<span class="grow">${t("Exits: {g}", {g: esc([...new Set(NW.station(T.to).entrances.map(gateLabel).filter(x => x && x.length <= 3))].join(" · ") || t("see gates"))})}</span>${icon("chevR", "sm")}</button>` : ""}</div>
      </div>
      ${b.fare ? `<div class="fare"><div>${icon("card", "sm")} <b>₹${b.fare}</b> <span class="small muted">${t("token or QR ticket")}</span></div><div class="small muted">${t("Smart card ₹{x}", {x: b.card})} (${b.peak ? t("peak") : t("off-peak")})</div></div>` : ""}
      ${tripActions()}
    </div>
    ${others.length ? `<div class="card"><b>${t("Other trains")}</b>${others.join("")}</div>` : ""}
    <p class="note center">${t("Times and fares are from the BMRCL timetable. Live delays will show here once BMRCL shares live train data.")}</p>`;
}

function renderAnn() {
  const el = $("hAnn"); if (!el) return;
  const mine = new Set([S.trip.from, S.trip.to, netIdOf(S.profile.station)].filter(Boolean));
  const list = S.announcements.filter(a => mine.has(netIdOf(a.station))).slice(0, 3);
  el.innerHTML = list.map(a => `<div class="banner ${a.level === "warn" ? "warn" : "info"}">${icon(a.level === "warn" ? "alert" : "megaphone")}<div><b>${esc(stByName(a.stationName))}:</b> ${esc(a.text)}<div class="small muted" style="margin-top:2px">${t("Station staff")} · ${ago(a.createdAt)}</div></div></div>`).join("");
}
function festTeaser() {
  const today = ymd(new Date());
  const next = FESTIVALS.filter(f => f.date >= today)[0];
  if (!next) return;
  const days = Math.round((new Date(next.date) - new Date(today)) / 864e5);
  if (days > 21) return;
  $("hFest").innerHTML = `<div class="card tight row tap" data-act="go" data-v="calendar" role="button">${icon("calendar")}
    <div class="grow"><b>${esc(next.name)}</b><div class="small muted">${days === 0 ? t("Today") : days === 1 ? t("Tomorrow") : t("In {n} days", {n: days})} · ${next.crowd === "high" ? t("expect heavy crowds") : t("expect extra crowds")}</div></div>${icon("chevR", "sm")}</div>`;
}
const savePlanPrefs = () => { const P = S.plan; LS.set("plan", {walk: P.walk, stepfree: P.stepfree, avoid: P.avoid});
  const T = S.trip; LS.set("trip", {from: T.from, to: T.to, mode: T.mode}); };
ACT.pickSt = el => {
  const k = el.dataset.k, T = S.trip, o = k === "from" ? "to" : "from";
  pickNet(k === "from" ? t("Where do you start?") : t("Where are you going?"), T[k], T[o], k === "from" ? t("To") : t("From"), id => {
    if (id === T[o]) T[o] = T[k];                // picked the other end: swap
    T[k] = id; savePlanPrefs(); renderHome(); renderAnn();
  });
};
ACT.pickTimeReplan = () => pickTime(S.trip.by, v => { S.trip.by = v; if (S.trip.mode === "now") S.trip.mode = "depart"; ACT.plan(); },
  S.trip.mode === "arrive" ? t("Be there by") : t("Leave at"));
ACT.pickTime = () => pickTime(S.trip.by, v => { S.trip.by = v; renderHome(); }, S.trip.mode === "arrive" ? t("Be there by") : t("Leave at"));
ACT.swap = () => { const T = S.trip; [T.from, T.to] = [T.to, T.from]; savePlanPrefs(); renderHome(); renderAnn(); };
ACT.tmode = el => { S.trip.mode = el.dataset.v; if (S.trip.mode === "depart" && svcMin(S.trip.by) > svc().minute + 30) S.trip.by = hhmm(Math.ceil(svc().minute / 5) * 5);
  savePlanPrefs(); renderHome(); };
ACT.walk = el => { S.plan.walk = Math.max(0, Math.min(60, S.plan.walk + (+el.dataset.v) * (S.plan.walk >= 10 ? 5 : 1))); $("walkV").textContent = S.plan.walk + " " + t("min"); savePlanPrefs(); };
ACT.tog = el => { S.plan[el.dataset.k] = !S.plan[el.dataset.k]; el.classList.toggle("on"); savePlanPrefs(); };
ACT.plan = () => {
  const T = S.trip;
  if (T.from === T.to) return toast(t("Pick two different stations."));
  // a time that has already passed today: plan from now instead (and say so)
  if (T.mode !== "now" && T.by && svcMin(T.by) < svc().minute - 1) {
    toast(T.mode === "arrive" ? t("{x} has passed, so here are the next trains", {x: T.by}) : t("Leaving now: {x} has passed", {x: T.by}));
    T.mode = "now"; T.by = hhmm(Math.ceil((svc().minute + 40) / 5) * 5);
  }
  S.planned = true; S.editing = false;
  LS.set("lastTrip", {from: T.from, to: T.to, by: T.by, mode: T.mode, day: ymd(new Date())});
  savePlanPrefs(); startPlan(); renderHome(); window.scrollTo(0, 0);
  if (S.plan.stepfree) api("/api/app/equipment").then(e => { S.eqCache = e; if (S.path === "net" && S.view === "home" && !S.editing) renderHome(); }).catch(() => {});
};
ACT.editPlan = () => { S.editing = true; renderHome(); };
ACT.cancelEdit = () => { S.editing = false; renderHome(); };
ACT.useTrip = el => {
  const x = (S.profile.savedTrips || []).map(normTrip).filter(x => x && x.from && x.to)[+el.dataset.i]; if (!x) return;
  Object.assign(S.trip, {from: x.from, to: x.to, by: x.by || S.trip.by, mode: x.mode || "arrive"}); ACT.plan();
};
ACT.saveTrip = async () => {
  const T = S.trip, trips = (S.profile.savedTrips || []).map(normTrip).filter(x => x && x.from && !(x.from === T.from && x.to === T.to));
  const label = await askText(t("Name this trip"), t("e.g. Work"), t("Save trip"));
  if (label === null) return;
  trips.unshift({from: T.from, to: T.to, by: T.by, mode: T.mode === "now" ? "depart" : T.mode, label: label.trim() || `${nName(T.from)} → ${nName(T.to)}`});
  await saveMine({savedTrips: trips.slice(0, 5)});
  toast(t("Trip saved"));
};
async function runPlan(silent) {
  const P = S.plan;
  if (!$("hAnswer")) return;
  if (P.origin === P.dest) { S.planErr = t("Pick two different stations."); return renderHome(); }
  const LIFT = 3;
  try {
    const [r, eq, conns] = await Promise.all([
      api("/api/app/plan", {origin: P.origin, dest: P.dest, arrive_by: P.by, walk_min: P.walk + (P.stepfree ? LIFT : 0), avoid_crowds: P.avoid}),
      P.stepfree ? api("/api/app/equipment") : Promise.resolve([]),
      S.meta.stations[P.dest].interchange ? api("/api/app/connections") : Promise.resolve([])]);
    S.planRes = {r, eq, conns}; S.planErr = null;
  } catch (e) { if (silent && S.planRes) return; S.planErr = e.message; }
  if (S.view === "home" && S.planned && !S.editing) renderHome();
}

// ============================================================ delays (customer + staff)
// every line: how often trains run now (trains passing its busiest station) and first / last train
function lineState(sv) {
  if (sv.state === "before") return `<b class="muted">${t("Opens {x}", {x: hhmm(sv.first)})}</b>`;
  if (sv.state === "after" || sv.state === "none") return `<b class="muted">${t("Closed for the night")}</b>`;
  if (sv.every) return `<b>${t("Every {n} min", {n: sv.every})}</b>`;
  return `<b>${sv.next != null ? t("Next {x}", {x: hhmm(sv.next)}) : t("Last trains running")}</b>`;
}
function netLinesCard() {
  if (!S.netReady) return "";
  const {date, minute} = svc();
  return `<div class="card"><div class="between" style="margin-bottom:4px"><b>${t("All lines")}</b><span class="small muted">${t("BMRCL timetable")}</span></div>
    ${NW.net().lines.map(L => {
      const sv = NW.lineService(date, L.id, minute);
      const pat = L.patterns.reduce((a, q) => q.stops.length > a.stops.length ? q : a);
      const span = `${nName(pat.stops[0])} – ${nName(pat.stops[pat.stops.length - 1])}`;
      return `<div class="lrow"><span class="lbar" style="background:${L.color}"></span><div class="grow"><b>${esc(t(L.name))}</b><div class="small muted clip">${esc(span)}</div></div>
        <div class="right small">${lineState(sv)}<div class="muted tnum">${sv.first != null ? `${hhmm(sv.first)} – ${hhmm(sv.last)}` : ""}</div></div></div>`;
    }).join("")}</div>`;
}
function nextTrainsCard() {
  if (!S.netReady) return "";
  const id = S.trip.from, {date, minute} = svc();
  const groups = NW.board(date, id, minute, 3);
  const mins = d => { const n = Math.round(d - minute); return n < 1 ? t("now") : t("{n} min", {n}); };
  return `<div class="card"><div class="between" style="margin-bottom:6px"><b class="clip">${t("Next trains from {s}", {s: esc(nName(id))})}</b><button class="linkbtn small" data-act="boardSt">${t("Change")}</button></div>
    ${groups.length ? groups.map(g => {
      const L = NW.lineOf(g.line), ends = [...new Set(g.trains.filter(x => x.endsAt).map(x => shortName(x.endsAt)))];
      return `<div class="brow"><div class="bhead"><span class="lbar" style="background:${L.color}"></span>
          <div class="grow"><b>${t("towards {h}", {h: esc(shortName(g.towards))})}</b><div class="small muted">${esc(t(L.name))}</div></div></div>
        <div class="bdeps tnum">${g.trains.map((x, i) => `<span class="dep ${i ? "" : "first"}" style="${i ? "" : `background:${L.color};color:${L.text}`}">${mins(x.dep)}${x.endsAt ? "*" : ""}</span>`).join("")}</div>
        ${ends.length ? `<div class="small muted bnote">* ${t("ends at {s}", {s: esc(ends.join(", "))})}</div>` : ""}</div>`;
    }).join("") : empty("train", t("No more trains today"), t("Trains start again in the morning."))}</div>`;
}
ACT.boardSt = () => pickNet(t("Show trains from"), S.trip.from, null, "", id => { S.trip.from = id; savePlanPrefs(); VIEWS.delays(); });

// ---------------------------------------------------------- network map: every line on its real alignment
function netMapSvg(full) {
  const N = NW.net(), st = N.stations;
  const lat0 = st.reduce((a, s) => a + s.lat, 0) / st.length, k = Math.cos(lat0 * Math.PI / 180);
  const xs = st.map(s => s.lon * k), ys = st.map(s => -s.lat);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const W = full ? 2300 : 600, pad = full ? 110 : 24, sc = (W - 2 * pad) / (maxX - minX), H = Math.round((maxY - minY) * sc + 2 * pad);
  const P = s => [pad + (s.lon * k - minX) * sc, pad + (-s.lat - minY) * sc];
  // direction of the line at each station, to place labels like a printed metro map: angled above
  // east-west stretches, beside north-south ones
  const dirAt = {};
  const pats = N.lines.map(L => L.patterns.reduce((a, q) => q.stops.length > a.stops.length ? q : a));
  pats.forEach(pat => pat.stops.forEach((id, i) => {
    const a = NW.station(pat.stops[Math.max(0, i - 1)]), b = NW.station(pat.stops[Math.min(pat.stops.length - 1, i + 1)]);
    const [ax, ay] = P(a), [bx, by] = P(b);
    if (!dirAt[id]) dirAt[id] = {h: Math.abs(bx - ax) > Math.abs(by - ay), flip: i % 2 === 1};     // neighbours alternate sides
  }));
  const lines = N.lines.map((L, i) => `<polyline points="${pats[i].stops.map(id => P(NW.station(id)).map(v => v.toFixed(1)).join(",")).join(" ")}" fill="none" stroke="${L.color}" stroke-width="${full ? 12 : 7}" stroke-linecap="round" stroke-linejoin="round"/>`).join("");
  const here = homeStation();
  // ---- labels that don't collide: interchanges and line ends first, then the rest; each label tries several
  // positions and takes the first one clear of other labels and station dots (else it's left off: tap the dot)
  const pos = Object.fromEntries(st.map(s => [s.id, P(s)]));
  const rOf = s => s.lines.length > 1 ? (full ? 13 : 6) : (full ? 7 : 4);
  const ends = new Set(pats.flatMap(pt => [pt.stops[0], pt.stops[pt.stops.length - 1]]));
  const boxes = st.map(s => { const [x, y] = pos[s.id], r = rOf(s) + 2; return [x - r, y - r, x + r, y + r]; });
  const hit = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
  const labelBox = (x, y, w, h, ang, anchorEnd) => {          // axis-aligned box around a (possibly rotated) label
    const x0 = anchorEnd ? -w : 0, pts = [[x0, -h], [x0 + w, -h], [x0, 3], [x0 + w, 3]];
    const c = Math.cos(ang * Math.PI / 180), sn = Math.sin(ang * Math.PI / 180);
    const xs = pts.map(([px, py]) => x + px * c - py * sn), ys = pts.map(([px, py]) => y + px * sn + py * c);
    return [Math.min(...xs) - 3, Math.min(...ys) - 3, Math.max(...xs) + 3, Math.max(...ys) + 3];
  };
  const labels = {};
  if (full) {
    const order = [...st].sort((a, b) => (b.lines.length > 1) - (a.lines.length > 1) || ends.has(b.id) - ends.has(a.id));
    for (const s of order) {
      const [x, y] = pos[s.id], r = rOf(s), ix = s.lines.length > 1, fs = ix ? 20 : 17;
      const name = nName(s.id), w = name.length * fs * (ix ? 0.6 : 0.56), h = fs * 0.8;
      const d = dirAt[s.id] || {h: false, flip: false};
      const cand = [
        {x: x + 4, y: y - r - 6, a: -38}, {x: x + 4, y: y + r + 18, a: 38},
        {x: x + r + 8, y: y + 5, a: 0}, {x: x - r - 8, y: y + 5, a: 0, end: true},
        {x: x - w / 2, y: y - r - 8, a: 0}, {x: x - w / 2, y: y + r + h + 8, a: 0},
        {x: x - 4, y: y - r - 6, a: 38, end: true}, {x: x - 4, y: y + r + 18, a: -38, end: true},     // angled to the left
      ];
      if (!d.h) cand.unshift(cand.splice(d.flip ? 3 : 2, 1)[0]);       // north-south stretches: beside the line first
      else if (d.flip) cand.unshift(cand.splice(1, 1)[0]);             // east-west: alternate above / below
      let placed = null;
      for (const c of cand) {
        const bx = labelBox(c.x, c.y, w, h, c.a, c.end);
        if (bx[0] < 0 || bx[2] > W || bx[1] < 0 || bx[3] > H) continue;
        if (boxes.some((o, i) => hit(bx, o) && i !== st.indexOf(s))) continue;
        placed = {...c, bx}; break;
      }
      if (!placed) continue;                 // no clear spot: the dot is still there and tappable
      boxes.push(placed.bx);
      const tf = placed.a ? `transform="translate(${placed.x.toFixed(1)},${placed.y.toFixed(1)}) rotate(${placed.a})"` : `x="${placed.x.toFixed(1)}" y="${placed.y.toFixed(1)}"`;
      labels[s.id] = `<text ${tf} ${placed.end ? `text-anchor="end"` : ""} class="ml ${ix ? "ix" : ""}">${esc(name)}</text>`;
    }
  }
  const dots = st.map(s => {
    const [x, y] = pos[s.id], ix = s.lines.length > 1;
    if (!full && !ix && s.id !== here) return "";
    const r = rOf(s), fill = ix ? "var(--card)" : NW.lineOf(s.lines[0]).color;
    return `<g ${full ? `data-act="mapSt" data-v="${s.id}" class="mst"` : ""}><circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r}" fill="${fill}" stroke="${ix ? "var(--ink)" : "var(--card)"}" stroke-width="${ix ? 3.5 : 2}"/>
      ${full ? `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r + 12}" fill="transparent"/>` : ""}
      ${s.id === here ? `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r + 8}" fill="none" stroke="var(--brand)" stroke-width="3.5" class="herering"/>` : ""}${labels[s.id] || ""}</g>`;
  }).join("");
  return `<svg viewBox="0 0 ${W} ${H}" width="${full ? W : "100%"}" ${full ? `height="${H}"` : ""} class="netmap" role="img" aria-label="${t("Namma Metro network map")}">${lines}${dots}</svg>`;
}
function mapCard() {
  if (!S.netReady) return "";
  return `<button class="card mapcard" data-act="openMap"><div class="between" style="margin-bottom:6px"><b>${t("Network map")}</b><span class="small muted">${t("Tap to explore")} ${icon("chevR", "sm")}</span></div>${netMapSvg(false)}
    <div class="legend2 small">${NW.net().lines.map(L => `<span><i style="background:${L.color}"></i>${esc(t(L.name))}</span>`).join("")}</div></button>`;
}
ACT.openMap = () => {
  openSheet(`${sheetHead(t("Network map"))}<div class="small muted" style="margin:-6px 0 8px">${t("Drag to move around. Tap a station for its trains, gates and quiet times.")}</div>
    <div class="mapwrap" id="mapWrap">${netMapSvg(true)}</div>`, "tall");
  const w = $("mapWrap"), c = w.querySelector(".herering");
  requestAnimationFrame(() => {
    const target = c ? {x: +c.getAttribute("cx"), y: +c.getAttribute("cy")} : {x: w.scrollWidth / 2, y: w.scrollHeight / 2};
    w.scrollLeft = target.x - w.clientWidth / 2; w.scrollTop = target.y - w.clientHeight / 2;
  });
};
ACT.mapSt = el => openStation(el.dataset.v);

function delaysView(staff) {
  // the public app without live data: timetable view only (no simulated or invented delays)
  const liveData = !!S.status?.trains?.length || S.meta.mode === "sim";
  if (!staff && !liveData) {
    $("view").innerHTML = `<h1>${t("Trains")}</h1><div id="dStatus">${statusStrip(S.status)}</div>
      <div id="dNext">${nextTrainsCard()}</div><div id="dLines">${netLinesCard()}</div>${mapCard()}
      <p class="note center">${t("Times are from the BMRCL timetable. Live delays will appear here once BMRCL shares live train data.")}</p>`;
    S.tick = async () => { $("dStatus").innerHTML = statusStrip(S.status); $("dNext").innerHTML = nextTrainsCard(); $("dLines").innerHTML = netLinesCard();
      if (S.status?.trains?.length) delaysView(false); };
    return;
  }
  $("view").innerHTML = `<div class="between"><h1>${staff ? t("Delays & causes") : t("Trains")}</h1></div>
    <div id="dStatus">${statusStrip(S.status)}</div>
    ${staff ? "" : `<div id="dNext">${nextTrainsCard()}</div><div id="dLines">${netLinesCard()}</div>${mapCard()}<h2>${t("Green Line live")}${S.meta.mode === "sim" ? ` <span class="pill" style="font-size:11px">${t("simulated")}</span>` : ""}</h2>`}
    <div class="cols"><div><div id="dMap">${skelCard(9)}</div></div>
      <div><h2 style="margin-top:4px">${t("Trains")}</h2><div id="dTrains">${skelCard(1)}${skelCard(1)}</div><div id="dConn"></div><div id="dAlerts"></div>${staff ? `<div id="dAcc"></div>` : ""}</div></div>
    <p class="note center">${t("Delays and their likely causes are predicted by the NammaPrayana ML model.")}${S.meta.mode === "sim" ? " " + t("Train data is simulated.") : ""}</p>`;
  S.tick = async () => {
    const st = S.status;
    $("dStatus").innerHTML = statusStrip(st);
    if ($("dNext")) { $("dNext").innerHTML = nextTrainsCard(); $("dLines").innerHTML = netLinesCard(); }
    $("dMap").innerHTML = lineMap(st);
    $("dTrains").innerHTML = st.trains.length ? st.trains.map(trainRow).join("") : `<div class="card">${empty("train", t("No trains running yet"), t("Trains start running from 05:00. Check back then."))}</div>`;
    $("dAlerts").innerHTML = st.alerts.length ? `<div class="card"><b>${t("Alerts")}</b><div style="margin-top:6px">${st.alerts.map(a => `<div class="alert"><b class="tnum">${esc(a.at)}</b>${a.kind === "fault" ? iconFor(S.meta.fault_kinds[a.fault_kind]?.icon || "⚠️", "sm") : icon("checkCircle", "sm")}<span>${esc(a.text)}</span></div>`).join("")}</div></div>` : "";
    if (S.openTrain) renderTrainSheet(false);
    updateAgo();
    try { $("dConn").innerHTML = connectionsCard(await api("/api/app/connections")); } catch (e) {}
    if (staff) {
      const acc = await api("/api/model/accuracy"), L = acc.live;
      if (!$("dAcc")) return;
      $("dAcc").innerHTML = `<div class="card"><b>${t("Is the model right?")}</b><div class="note" style="margin:4px 0 10px">${t("Every forecast is checked when the train really arrives, against a simple baseline (\"it stays as late as it is now\").")}</div>
        ${L.n ? `<div class="kpi" style="margin:0"><div class="card tight"><span class="small muted">${t("Model error")}</span><b class="tnum">${L.model_mae} ${t("min")}</b></div><div class="card tight"><span class="small muted">${t("Baseline error")}</span><b class="tnum">${L.baseline_mae} ${t("min")}</b></div><div class="card tight"><span class="small muted">${t("Within 1 min")}</span><b class="tnum">${L.model_within_1}%</b></div></div><div class="note" style="margin-top:8px">${t("{n} forecasts checked this session", {n: L.n})}${L.disrupted_n ? ` · ${t("on delayed trains")}: ${L.disrupted_model_mae} vs ${L.disrupted_baseline_mae} ${t("min")}` : ""}</div>`
        : empty("clock", t("Waiting for trains to arrive"), t("The first check appears when a train reaches its next station."))}</div>`;
    }
  };
  if (S.status) S.tick();
}
VIEWS.delays = () => delaysView(false);
VIEWS.sdelays = () => delaysView(true);

// ============================================================ CUSTOMER: calendar (festival emoji kept here)
VIEWS.calendar = () => {
  const now = new Date();
  S.cal = S.cal || {y: now.getFullYear(), m: now.getMonth(), sel: ymd(now)};
  $("view").innerHTML = `<h1>${t("Calendar")}</h1>
    <div class="card between"><div><div class="bigclock tnum" id="cClock">${skel("140px", 36)}</div><div class="small muted" id="cDate"></div></div>
      <div style="text-align:right"><div class="small muted">${t("Metro network")}</div><b class="tnum" id="cNet">${S.status || S.meta.mode === "live" ? clockText() : skel("44px", 16, "display:inline-block")}</b><div class="small faint">${S.meta.mode === "sim" ? t("simulated") : S.status?.trains?.length ? t("live") : t("timetable")}</div></div></div>
    <div id="cBanner"></div>
    <div class="card" id="cGrid"></div>
    <div id="cSel"></div>
    <h2>${t("Coming up")}</h2><div class="card" id="cList"></div>
    <p class="note center">${t("Karnataka Government holiday list 2026. 2027 dates are tentative. On festival days the delay model expects heavier crowds, especially in the evening and at Majestic.")}</p>`;
  const clock = () => { const d = new Date(); if (!$("cClock")) return;
    $("cClock").textContent = d.toLocaleTimeString("en-GB", {hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false});
    $("cDate").textContent = d.toLocaleDateString(locale(), {weekday: "long", day: "numeric", month: "long", year: "numeric"});
    if (ymd(d) !== calRender.today) calRender(); };
  calRender(); clock();
  S.timers.push(setInterval(clock, 1000));
  S.tick = async () => {
    $("cNet").textContent = clockText();
    const fest = S.status.conditions.find(c => c.icon.startsWith("🎉"));
    const today = FESTIVALS.find(f => f.date === ymd(new Date()));
    $("cBanner").innerHTML = fest ? `<div class="banner warn"><span>🎉</span><div><b>${t("{x} crowds on the network right now.", {x: esc(fest.text)})}</b> ${t("Allow extra time, especially around Majestic.")}</div></div>`
      : today ? `<div class="banner info"><span>🎉</span><div>${t("Today is {x}.", {x: `<b>${esc(today.name)}</b>`})} ${today.crowd === "high" ? t("Expect heavy crowds.") : t("Expect extra crowds.")}</div></div>` : "";
  };
  if (S.status) S.tick();
};
function calRender() {
  const C = S.cal, today = ymd(new Date());
  calRender.today = today;
  const first = new Date(C.y, C.m, 1), days = new Date(C.y, C.m + 1, 0).getDate(), lead = first.getDay();
  const byDate = Object.fromEntries(FESTIVALS.map(f => [f.date, f]));
  let cells = "";
  for (let i = 0; i < lead; i++) cells += `<button class="out" tabindex="-1"></button>`;
  for (let d = 1; d <= days; d++) {
    const k = `${C.y}-${String(C.m + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`, f = byDate[k];
    const sun = (lead + d - 1) % 7 === 0;
    cells += `<button data-act="calSel" data-d="${k}" class="${k === today ? "today" : ""} ${f ? "fest " + f.crowd : ""} ${k === C.sel ? "sel" : ""} ${sun ? "sun" : ""}">${d}${f ? `<span class="d"></span>` : ""}</button>`;
  }
  const wd = lang() === "kn" ? ["ಭಾ", "ಸೋ", "ಮಂ", "ಬು", "ಗು", "ಶು", "ಶ"] : ["S", "M", "T", "W", "T", "F", "S"];
  $("cGrid").innerHTML = `<div class="between" style="margin-bottom:10px"><button class="iconbtn" data-act="calNav" data-v="-1" aria-label="‹">${icon("chevL")}</button>
    <b>${first.toLocaleDateString(locale(), {month: "long", year: "numeric"})}</b><button class="iconbtn" data-act="calNav" data-v="1" aria-label="›">${icon("chevR")}</button></div>
    <div class="cal">${wd.map(d => `<div class="dh">${d}</div>`).join("")}${cells}</div>
    <div class="legend"><span><span class="chip" style="background:var(--warn-soft);padding:2px 10px">&nbsp;</span> ${t("Festival or holiday")}</span><span>${t("Long dot = big crowds")}</span></div>`;
  const f = byDate[C.sel];
  const sd = new Date(C.sel + "T00:00");
  $("cSel").innerHTML = `<div class="card tight"><b>${sd.toLocaleDateString(locale(), {weekday: "long", day: "numeric", month: "long"})}</b>
    <div class="small" style="margin-top:4px">${f ? `🎉 <b>${esc(f.name)}</b>${f.tentative ? ` <span class='muted'>(${t("date tentative")})</span>` : ""}<br>${f.crowd === "high" ? t("Expect heavy crowds and longer stops, especially in the evening and at Majestic. Leave earlier than usual.") : t("Holiday traffic: some stations busier than usual.")}${f.note ? "<br>" + esc(f.note) : ""}`
      : `<span class="muted">${t("No festival or public holiday.")}</span>`}</div></div>`;
  const up = FESTIVALS.filter(x => x.date >= today).slice(0, 6);
  $("cList").innerHTML = up.map(x => {
    const d = new Date(x.date + "T00:00");
    return `<div class="fest-li"><div class="dt"><b>${d.getDate()}</b><span>${d.toLocaleDateString(locale(), {month: "short"})}</span></div>
      <div class="grow"><b>${esc(x.name)}</b><div class="small muted">${d.toLocaleDateString(locale(), {weekday: "long"})} · ${x.crowd === "high" ? t("heavy crowds") : t("holiday traffic")}${x.tentative ? " · " + t("tentative") : ""}</div></div></div>`;
  }).join("") || empty("calendar", t("Nothing coming up"), t("We'll list festivals here as soon as the dates are announced."));
}
ACT.calNav = el => { const C = S.cal; C.m += +el.dataset.v; if (C.m < 0) { C.m = 11; C.y--; } if (C.m > 11) { C.m = 0; C.y++; } calRender(); };
ACT.calSel = el => { S.cal.sel = el.dataset.d; calRender(); };

// ============================================================ CUSTOMER: help + complaints (3 short steps)
ACT.sos = () => {
  openSheet(`${sheetHead(t("Emergency help"))}
    <p class="small muted" style="margin-top:0">${t("If someone is in danger, call 112 first. On a platform or in a train, you can also alert any metro staff member.")}</p>
    <a class="callbtn red" href="tel:112">${icon("siren", "lg")}<div>${t("Call 112")}<small>${t("Police · ambulance · fire")}</small></div></a>
    <a class="callbtn" href="tel:${S.meta.helpline.phone.replace(/\D/g, "")}">${icon("phone", "lg")}<div>${t("BMRCL helpline")} ${esc(S.meta.helpline.phone)}<small>${t("Toll-free · 24×7")}</small></div></a>
    <a class="callbtn" href="https://wa.me/918105556677" target="_blank" rel="noopener">${icon("whatsapp", "lg")}<div>WhatsApp ${esc(S.meta.helpline.whatsapp)}<small>${t("BMRCL support")}</small></div></a>
    <button class="btn full ghost" data-act="sosReport">${icon("complaints", "sm")}${t("Report an accident or safety issue")}</button>`);
};
ACT.sosReport = el => { el.closest(".sheet").remove(); if (isGuest()) { go("help"); return ACT.startReport(); } S.cf = {step: 2, cat: "accident"}; go("help"); };

VIEWS.help = () => {
  const F = S.cf;
  if (F.step === "done") return renderDone();
  if (F.step >= 1) return renderReportStep();
  $("view").innerHTML = `<h1>${t("Help & reports")}</h1>
    <div class="card row" style="gap:12px">${icon("siren", "lg")}<div class="grow"><b>${t("Emergency?")}</b><div class="small muted">${t("Call 112 or the BMRCL helpline")}</div></div><button class="btn red sm" data-act="sos">SOS</button></div>
    <div class="card tap row" data-act="startReport" role="button" style="gap:12px">${icon("complaints", "lg")}<div class="grow"><b>${t("Report a problem")}</b><div class="small muted">${t("Three quick steps. Station staff see it straight away.")}</div></div>${icon("chevR")}</div>
    <h2 id="myRep">${t("My reports")}</h2><div id="myReports">${isGuest() ? signInCard(t("Sign in to report a problem and follow staff replies here.")) : skelCard(2)}</div>`;
  if (!isGuest()) S.unsubs.push(S.store.watchComplaints({uid: S.user.uid}, list => { S.complaints = list; renderMyReports(); }));
};
function signInCard(text) {
  if (!canSignIn()) return reportElsewhereCard();
  return `<div class="card">${empty("profile", t("No account needed for trips"), text)}
    <button class="btn full" data-act="signIn" style="margin-top:12px">${t("Sign in with mobile number")}</button></div>`;
}
function reportElsewhereCard() {
  return `<div class="card"><b>${t("Report a problem to BMRCL")}</b>
    <p class="small muted" style="margin:4px 0 12px">${t("Reporting inside NammaPrayana opens soon. Until then, BMRCL's own helpline and WhatsApp reach station staff directly.")}</p>
    <a class="callbtn" href="tel:${S.meta.helpline.phone.replace(/\D/g, "")}">${icon("phone", "lg")}<div>${t("BMRCL helpline")} ${esc(S.meta.helpline.phone)}<small>${t("Toll-free · 24×7")}</small></div></a>
    <a class="callbtn" href="https://wa.me/918105556677" target="_blank" rel="noopener">${icon("whatsapp", "lg")}<div>WhatsApp ${esc(S.meta.helpline.whatsapp)}<small>${t("BMRCL support")}</small></div></a></div>`;
}
ACT.startReport = () => {
  if (!canSignIn()) { openSheet(`${sheetHead(t("Report a problem"))}${reportElsewhereCard()}`); return; }
  if (isGuest()) { toast(t("Sign in first, so staff can reply to you")); return ACT.signIn(); }
  S.cf = {step: 1}; VIEWS.help();
};
function renderReportStep() {
  const F = S.cf, st = F.step;
  const heads = {1: t("What happened?"), 2: t("Where?"), 3: t("Details")};
  let body = "";
  if (st === 1) {
    body = `<div class="cats">${Object.entries(CATS).map(([k, c]) => `<button data-act="cat" data-v="${k}" class="${F.cat === k ? "on" : ""} ${c.urgent ? "urgent" : ""}">${icon(c.icon)}${t(c.label)}</button>`).join("")}</div>`;
  } else if (st === 2) {
    if (F.station == null) F.station = S.trip.from ?? netIdOf(S.profile.station) ?? null;
    if (!F.where) F.where = F.cat === "equipment" ? "Lift" : "Platform";
    body = `${F.cat === "accident" ? `<div class="banner bad">${icon("medical")}<div>${t("Is someone hurt right now?")} <a href="tel:112"><b>${t("Call 112")}</b></a> ${t("first, then tell the nearest metro staff member.")}</div></div>` : ""}
      ${F.cat === "safety" ? `<div class="banner bad">${icon("shield")}<div>${t("If you feel unsafe right now, call")} <a href="tel:112"><b>112</b></a> ${t("or go to the Customer Care counter.")}</div></div>` : ""}
      <div class="field"><label class="f">${t("Station")}</label><button class="fieldbtn" data-act="cfStation">${icon("pin")}${F.station == null ? `<span class="muted">${t("Choose…")}</span>` : esc(anyName(F.station))}</button></div>
      <div class="field"><label class="f">${t("Where exactly?")}</label><div class="chips">${WHERE.map(w => `<button class="chip pick ${F.where === w ? "on" : ""}" data-act="cfSet" data-k="where" data-v="${w}">${t(w)}</button>`).join("")}</div></div>
      ${F.cat === "equipment" ? `<div class="field"><label class="f">${t("What's broken?")}</label><div class="chips">${BROKEN.map(w => `<button class="chip pick ${F.equipment === w ? "on" : ""}" data-act="cfSet" data-k="equipment" data-v="${w}">${t(w)}</button>`).join("")}</div></div>` : ""}
      <button class="btn full" data-act="cfNext">${t("Next")}</button>`;
  } else {
    body = `${F.cat === "card" ? `<div class="field"><label class="f">${t("Card number, last 4 digits (optional)")}</label><input type="text" id="cfCard" data-inp="cfVal" data-k="cardLast4" inputmode="numeric" maxlength="4" placeholder="1234" value="${esc(F.cardLast4 || "")}">
        <div class="note" style="margin-top:6px">${t("Never share your full card number or any PIN / OTP.")}</div></div>` : ""}
      ${F.cat === "lost" ? `<div class="field"><label class="f">${t("Item and colour")}</label><input type="text" data-inp="cfVal" data-k="item" placeholder="${t("Black backpack")}" value="${esc(F.item || "")}"></div>` : ""}
      ${["accident", "safety", "lost", "other"].includes(F.cat) ? `<div class="field"><label class="f">${t("Train / coach (if you know)")}</label><input type="text" data-inp="cfVal" data-k="train" placeholder="${t("e.g. G1, coach 3")}" value="${esc(F.train || "")}"></div>` : ""}
      <div class="field"><label class="f">${t("Describe it")}</label><textarea id="cfDesc" data-inp="cfVal" data-k="desc" placeholder="${t("What happened, and when?")}">${esc(F.desc || "")}</textarea></div>
      <div class="field"><label class="f">${t("Photo (optional)")}</label>
        ${F.photo ? `<div class="photo"><img src="${F.photo}" alt=""><button class="iconbtn" data-act="cfNoPhoto" aria-label="${t("Remove photo")}">${icon("x", "sm")}</button></div>`
          : `<label class="addphoto">${icon("camera")}${t("Add a photo")}<input type="file" accept="image/*" data-chg="cfPhoto" hidden></label>`}</div>
      <button class="btn full" data-act="sendComplaint">${t("Send report")}</button>`;
  }
  const cat = F.cat && CATS[F.cat];
  $("view").innerHTML = `<div class="row" style="margin-bottom:6px"><button class="iconbtn" data-act="cfBack" aria-label="${t("Back")}">${icon("chevL")}</button>
      <div class="grow"><div class="small muted">${t("Step {n} of 3", {n: st})}${cat && st > 1 ? " · " + t(cat.label) : ""}</div><b>${heads[st]}</b></div></div>
    <div class="steps">${[1, 2, 3].map(i => `<i class="${i <= st ? "on" : ""}"></i>`).join("")}</div>
    <div class="card">${body}</div>`;
}
ACT.cat = el => { S.cf.cat = el.dataset.v; S.cf.step = 2; S.cf.equipment = null; renderReportStep(); };
ACT.cfBack = () => { const F = S.cf; F.step = F.step - 1; if (F.step < 1) S.cf = {step: 0}; VIEWS.help(); window.scrollTo(0, 0); };
ACT.cfSet = el => { S.cf[el.dataset.k] = el.dataset.v; el.parentElement.querySelectorAll("button").forEach(b => b.classList.toggle("on", b === el)); };
ACT.cfStation = () => pickNet(t("Which station?"), netIdOf(S.cf.station), null, "", id => { S.cf.station = id; renderReportStep(); });
ACT.cfNext = () => { const F = S.cf; if (F.station == null) return toast(t("Choose the station")); F.step = 3; renderReportStep(); window.scrollTo(0, 0); };
INP.cfVal = el => { S.cf[el.dataset.k] = el.value; };
CHG.cfPhoto = async el => {
  const f = el.files && el.files[0]; if (!f) return;
  try { S.cf.photo = await shrinkImage(f, 1024, .72); renderReportStep(); }
  catch (e) { toast(t("Couldn't read that photo")); }
};
ACT.cfNoPhoto = () => { S.cf.photo = null; renderReportStep(); };
function shrinkImage(file, max, q) {
  return new Promise((res, rej) => {
    const url = URL.createObjectURL(file), img = new Image();
    img.onload = () => {
      const k = Math.min(1, max / Math.max(img.width, img.height)), c = document.createElement("canvas");
      c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url); res(c.toDataURL("image/jpeg", q));
    };
    img.onerror = rej; img.src = url;
  });
}
ACT.sendComplaint = async el => {
  const F = S.cf, desc = (F.desc || "").trim();
  if (desc.length < 5) { $("cfDesc")?.focus(); return toast(t("Please describe the issue")); }
  el.disabled = true; el.textContent = t("Sending…");
  const details = {where: F.where};
  if (F.cat === "equipment" && F.equipment) details.equipment = F.equipment;
  if (F.cardLast4) details.cardLast4 = F.cardLast4.replace(/\D/g, "");
  if (F.item) details.item = F.item;
  if (F.train) details.train = F.train;
  try {
    const c = await S.store.addComplaint({uid: S.user.uid, name: S.profile.name || t("Passenger"), phone: S.user.phone,
      category: F.cat, station: netIdOf(F.station), stationName: NW.station(netIdOf(F.station))?.name || anyName(F.station), details, description: desc,
      urgent: !!CATS[F.cat].urgent, networkTime: clockText(), ...(F.photo ? {photo: F.photo} : {})});
    S.cf = {step: "done", ref: c.ref, station: netIdOf(F.station), urgent: !!CATS[F.cat].urgent};
    VIEWS.help(); window.scrollTo(0, 0);
  } catch (e) { toast(t("Couldn't send:") + " " + e.message); el.disabled = false; el.textContent = t("Send report"); }
};
function renderDone() {
  const F = S.cf;
  $("view").innerHTML = `<div class="card done">
    <div class="tick">${icon("check")}</div>
    <h1 style="margin:0 0 4px">${t("Report sent")}</h1>
    <div class="small muted">${t("Your reference number")}</div>
    <div class="ref tnum">${esc(F.ref)}<button class="iconbtn" data-act="copyRef" data-v="${esc(F.ref)}" aria-label="${t("Copy")}" style="width:34px;height:34px">${icon("copy", "sm")}</button></div>
    <p class="small muted" style="margin:8px 0 18px">${t("Staff at {s} can see it now. Their replies will appear in My reports.", {s: `<b>${esc(anyName(F.station))}</b>`})}${F.urgent ? " " + t("If anyone is in danger, call 112.") : ""}</p>
    <button class="btn full" data-act="reportsDone">${t("Done")}</button>
  </div>`;
}
ACT.copyRef = async el => { try { await navigator.clipboard.writeText(el.dataset.v); toast(t("Copied")); } catch (e) { toast(el.dataset.v); } };
ACT.reportsDone = () => { S.cf = {step: 0}; VIEWS.help(); setTimeout(() => $("myRep")?.scrollIntoView({behavior: "smooth"}), 50); };
function ticketCard(c, staff) {
  const cat = CATS[c.category] || CATS.other, d = c.details || {}, urgent = c.urgent && c.status !== "resolved";
  const extra = [d.where && t(d.where), d.equipment && t(d.equipment), d.item, d.train && t("Train") + " " + d.train, d.cardLast4 && t("Card") + " ••" + d.cardLast4].filter(Boolean).join(" · ");
  // flash a new report once only: the list is redrawn on every poll, and replaying the flash each time made it blink
  const fresh = S.fresh.has(c.id); if (fresh) S.fresh.delete(c.id);
  return `<div class="card ticket ${c.status} ${urgent ? "urgent" : ""} ${fresh ? "fresh" : ""}">
    <div class="between" style="align-items:flex-start"><div class="row" style="align-items:flex-start"><span class="cic">${icon(cat.icon)}</span><div><b>${esc(t(cat.label))}</b>${urgent ? ` <span class="pill urgent">${t("Urgent")}</span>` : ""}<div class="small muted">${esc(c.ref)} · ${esc(stByName(c.stationName))} · ${ago(c.createdAt)}</div></div></div>
      <span class="pill ${c.status}">${t(STATUS_TXT[c.status] || c.status)}</span></div>
    <div style="margin-top:10px">${esc(c.description)}</div>
    ${extra ? `<div class="small muted" style="margin-top:4px">${esc(extra)}</div>` : ""}
    ${c.photo ? `<img class="thumb" src="${c.photo}" alt="${t("Photo")}" data-act="viewPhoto" data-id="${esc(c.id)}">` : ""}
    ${staff ? `<div class="small row" style="margin-top:8px">${icon("profile", "sm")} ${esc(c.name)} · <a href="tel:${esc(c.phone)}">${esc(c.phone)}</a></div>` : ""}
    ${(c.updates || []).map(u => `<div class="upd"><b>${t(STATUS_TXT[u.status] || u.status)}</b>${u.note ? ": " + esc(u.note) : ""} <span class="muted">· ${esc(u.by || t("Staff"))}, ${ago(u.at)}</span></div>`).join("")}
    ${staff ? `<div class="row wrap" style="margin-top:12px;gap:6px">
      <select id="ns-${c.id}" style="width:auto;padding:8px 10px;font-size:14px">${Object.entries(STATUS_TXT).map(([k, v]) => `<option value="${k}" ${k === (c.status === "open" ? "in_progress" : c.status) ? "selected" : ""}>${t(v)}</option>`).join("")}</select>
      <input type="text" id="nn-${c.id}" placeholder="${t("Note to the passenger")}" style="flex:1;min-width:160px;padding:8px 10px;font-size:14px">
      <button class="btn sm" data-act="updTicket" data-id="${c.id}">${t("Update")}</button></div>` : ""}
  </div>`;
}
ACT.viewPhoto = el => { const c = S.complaints.find(x => x.id === el.dataset.id); if (c) openSheet(`${sheetHead(t("Photo"))}<img src="${c.photo}" alt="" style="width:100%;border-radius:12px">`); };
function renderMyReports() {
  const el = $("myReports"); if (!el) return;
  el.innerHTML = S.complaints.length ? S.complaints.map(c => ticketCard(c, false)).join("")
    : `<div class="card">${empty("inbox", t("No reports yet"), t("If something's wrong at a station, report it above. You'll see staff replies here."))}</div>`;
}

// ============================================================ profile + settings (both)
VIEWS.profile = () => {
  const p = S.profile, staff = isStaff(), th = LS.get("theme", "system"), guest = isGuest();
  $("view").innerHTML = `<h1>${guest ? t("Me") : t("My profile")}</h1>
    ${guest ? `<div class="card"><div class="row" style="gap:14px;align-items:flex-start">${icon("profile", "lg")}<div class="grow"><b>${t("You're using NammaPrayana without an account")}</b>
        <div class="small muted" style="margin-top:2px">${canSignIn() ? t("Trips and settings are saved on this phone. Sign in to report problems and keep your trips on every phone.") : t("Trips and settings are saved on this phone. No account needed.")}</div></div></div>
        ${canSignIn() ? `<button class="btn full" data-act="signIn" style="margin-top:12px">${t("Sign in with mobile number")}</button>` : ""}</div>`
    : `<div class="card row" style="gap:14px"><div class="avatar" style="width:54px;height:54px;font-size:18px;display:grid;place-items:center">${esc(initials(p.name || "?"))}</div>
      <div class="grow"><b style="font-size:var(--fs-h)">${esc(p.name || t("Passenger"))}</b><div class="small muted">${esc(p.phone || S.user.phone)}</div><div class="small muted">${staff ? `${esc(t(p.designation))} · ${esc(p.employeeId)}` : t("Passenger")}</div></div></div>`}
    <h2>${t("Settings")}</h2>
    <div class="card">
      <label class="f">${t("Appearance")}</label>
      <div class="seg">${[["system", "phone", "System"], ["light", "sun", "Light"], ["dark", "moon", "Dark"]].map(([k, ic, l]) => `<button class="${th === k ? "on" : ""}" data-act="theme" data-v="${k}">${icon(ic, "sm")}${t(l)}</button>`).join("")}</div>
      ${staff ? `<div class="hr"></div><div class="toggle">${icon("bell")}<div class="t"><b>${t("Sound and vibration for urgent reports")}</b><span class="small muted">${t("Accidents and safety reports at your station")}</span></div><button class="sw ${LS.get("alertSound", true) ? "on" : ""}" data-act="alertTog"></button></div>
        <button class="btn quiet sm" data-act="alertTest">${icon("play", "sm")}${t("Test the alert")}</button>`
      : `<div class="hr"></div><div class="toggle">${icon("female")}<div class="t"><b>${t("Women-only coach tips")}</b><span class="small muted">${t("Show where the women-only coach stops on each trip")}</span></div><button class="sw ${womenTips() ? "on" : ""}" data-act="womenTog" aria-label="${t("Women-only coach tips")}"></button></div>
        <div class="hr"></div><button class="linkbtn" data-act="tour">${icon("info", "sm")} ${t("Show the welcome tour again")}</button>`}
      <div class="hr"></div><div class="toggle"><span class="ico aa" aria-hidden="true">Aa</span><div class="t"><b>${t("Larger text")}</b><span class="small muted">${t("Easier to read on the go")}</span></div><button class="sw ${LS.get("bigText", false) ? "on" : ""}" data-act="bigText" aria-label="${t("Larger text")}"></button></div>
    </div>
    <h2>${guest ? t("Your station") : t("Your details")}</h2>
    <div class="card">
      ${guest ? "" : `<div class="field"><label class="f">${t("Name")}${staff ? "" : " " + t("(optional)")}</label><input type="text" id="prName" value="${esc(p.name || "")}"></div>`}
      ${staff ? `<div class="field"><label class="f">${t("Station of reporting")}</label><select id="prSt">${netOpts(netIdOf(p.station))}</select></div>
        <div class="field"><label class="f">${t("Designation")}</label><select id="prDesig">${DESIGNATIONS.map(d => `<option value="${d}" ${p.designation === d ? "selected" : ""}>${t(d)}</option>`).join("")}</select></div>`
      : `<div class="field"><label class="f">${t("Station you use most")}</label><select id="prSt">${netOpts(netIdOf(p.station) ?? "", t("None"))}</select></div>`}
      <button class="btn full" data-act="saveProfile">${t("Save changes")}</button>
    </div>
    ${!staff ? `<h2>${t("Saved trips")}</h2><div class="card">${(p.savedTrips || []).length ? p.savedTrips.map((x, i) => `<div class="between" style="padding:8px 0;${i ? "border-top:1px solid var(--line)" : ""}"><span class="row">${icon("star", "sm")}<span><b>${esc(x.label)}</b><br><span class="small muted">${esc(nName(normTrip(x)?.from))} → ${esc(nName(normTrip(x)?.to))}${x.by ? " · " + esc(x.by) : ""}</span></span></span><button class="iconbtn" data-act="delTrip" data-i="${i}" aria-label="${t("Remove")}">${icon("trash", "sm")}</button></div>`).join("")
      : empty("star", t("No saved trips"), t("Plan a trip on Home and tap \"Save this trip\". The app will then open straight on your leave time."))}</div>` : ""}
    ${S.meta.prod ? "" : `<div class="note" style="margin:14px 4px">${t("Data")}: ${S.store.mode === "firebase" ? "Firebase (nammaprayanamain)" : t("demo mode on this server. Connect Firebase in web/app/firebase-config.js")} · ${t("Trains")}: ${S.meta.mode === "sim" ? t("simulated") : t("live feed")}</div>`}
    ${guest ? (S.meta.staff ? `<p class="center small" style="margin-top:18px"><button class="linkbtn" data-act="signIn" data-r="employee">${icon("station", "sm")} ${t("Metro staff? Sign in here")}</button></p>` : "")
      : `<button class="btn full ghost" data-act="signOut" style="margin-top:14px">${icon("logout", "sm")}${t("Sign out")}</button>`}`;
};
ACT.womenTog = async el => { const on = !womenTips(); el.classList.toggle("on", on); try { await saveMine({womenTips: on}); toast(on ? t("Women-only coach tips on") : t("Women-only coach tips off")); } catch (e) { toast(e.message); } };
ACT.bigText = el => { const on = !LS.get("bigText", false); LS.set("bigText", on); document.documentElement.classList.toggle("big", on); el.classList.toggle("on", on); };
ACT.theme = el => { LS.set("theme", el.dataset.v); applyTheme(); el.parentElement.querySelectorAll("button").forEach(b => b.classList.toggle("on", b === el)); };
ACT.tour = () => showWelcome(0);
ACT.saveProfile = async () => {
  const staff = isStaff(), st = $("prSt").value;
  const patch = {station: st === "" ? null : st, stationName: st === "" ? "" : NW.station(st)?.name || ""};
  if ($("prName")) patch.name = $("prName").value.trim() || (staff ? S.profile.name : "");
  if (staff) patch.designation = $("prDesig").value;
  try { await saveMine(patch); toast(t("Saved")); if (staff) { S.staffNet = netIdOf(S.profile.station); S.staffStation = corrOf(S.staffNet) ?? S.staffStation; stopStaffFeed(); renderApp(); } else VIEWS.profile(); }
  catch (e) { toast(e.message); }
};
ACT.delTrip = async el => {
  const trips = [...(S.profile.savedTrips || [])]; trips.splice(+el.dataset.i, 1);
  await saveMine({savedTrips: trips}); VIEWS.profile();
};

// ============================================================ STAFF: new-report badge + urgent alerts
function startStaffFeed() {
  if (S.bg) return;
  S.known = null;
  S.bg = S.store.watchComplaints({stations: myStations()}, onStaffFeed);
}
function stopStaffFeed() { if (S.bg) { try { S.bg(); } catch (e) {} } S.bg = null; S.known = null; }
const seenKey = () => "seen_" + (S.user?.uid || "");
function onStaffFeed(list) {
  if (S.known) {
    const fresh = list.filter(c => !S.known.has(c.id));
    fresh.forEach(c => { S.fresh.add(c.id); setTimeout(() => S.fresh.delete(c.id), 15000); });
    const urgent = fresh.filter(c => c.urgent && c.status !== "resolved");
    if (urgent.length) alertUrgent(urgent[0]);
    else if (fresh.length) toast(t("New report at {s}", {s: stByName(fresh[0].stationName)}));
  }
  S.known = new Set(list.map(c => c.id));
  if (S.view === "complaints") LS.set(seenKey(), Date.now());
  const seen = LS.get(seenKey(), 0);
  setBadge(list.filter(c => c.status !== "resolved" && (c.createdAt || 0) > seen).length);
}
function setBadge(n) {
  const b = $("cBadge"); if (!b) return;
  const was = +b.textContent || 0;
  b.hidden = !n; b.textContent = n > 99 ? "99+" : n || "";
  if (n > was) { b.classList.remove("pop"); void b.offsetWidth; b.classList.add("pop"); }
}
let AC = null;
function unlockAudio() { try { AC = AC || new (window.AudioContext || window.webkitAudioContext)(); AC.resume(); } catch (e) {} }
function beep() {
  try {
    unlockAudio(); if (!AC) return;
    const t0 = AC.currentTime;
    [0, .28, .56].forEach((d, i) => {
      const o = AC.createOscillator(), g = AC.createGain();
      o.type = "sine"; o.frequency.value = i % 2 ? 660 : 880;
      g.gain.setValueAtTime(0, t0 + d); g.gain.linearRampToValueAtTime(.35, t0 + d + .02); g.gain.linearRampToValueAtTime(0, t0 + d + .22);
      o.connect(g).connect(AC.destination); o.start(t0 + d); o.stop(t0 + d + .25);
    });
  } catch (e) {}
}
function alertUrgent(c) {
  toast(t("Urgent: {c} at {s}", {c: t((CATS[c.category] || CATS.other).label), s: stByName(c.stationName)}));
  if (!LS.get("alertSound", true)) return;
  beep();
  if (navigator.vibrate) navigator.vibrate([300, 120, 300, 120, 300]);
}
ACT.alertTog = el => { const on = !LS.get("alertSound", true); LS.set("alertSound", on); el.classList.toggle("on", on); };
ACT.alertTest = () => { beep(); if (navigator.vibrate) navigator.vibrate([300, 120, 300]); toast(t("This is how an urgent report sounds")); };

// ============================================================ STAFF: coaches
VIEWS.coaches = () => {
  $("view").innerHTML = `<h1>${t("Coach crowding")}</h1>
    <div class="card tight row wrap" style="gap:10px"><div class="grow" style="min-width:180px"><label class="f">${t("Station")}</label><select data-chg="staffSt">${stationOpts(S.staffStation)}</select></div>
      <div class="grow" style="min-width:220px"><label class="f">${t("Platform")}</label><div class="seg" id="dirSeg">${skel("100%", 30)}</div></div></div>
    <div id="coachBody">${skelCard(4)}</div>
    <p class="note center">${t("Coach sensors count people when the doors close; the occupancy model corrects what they miss in crowds and forecasts each coach for this station. Recommendations are for staff only: if every passenger got the same tip, that coach would fill up.")}</p>`;
  S.tick = async () => {
    const d = await api("/api/staff/coaches/" + S.staffStation);
    if (!$("dirSeg")) return;
    $("dirSeg").innerHTML = d.directions.map(x => `<button class="${x.direction === S.coachDir ? "on" : ""}" data-act="coachDir" data-v="${x.direction}">${icon(x.direction === 0 ? "up" : "down", "sm")} ${esc(towards(x.direction))}</button>`).join("");
    const D = d.directions[S.coachDir];
    const last = (S.coachDir === 0 && S.staffStation === S.meta.stations.length - 1) || (S.coachDir === 1 && S.staffStation === 0);
    $("coachBody").innerHTML = liveCoaches(d.live || []) + (D.trains.length ? D.trains.map((x, i) => coachTrain(x, D, i)).join("") :
      `<div class="card">${empty("train", t("No trains board here in this direction"), last ? t("This is the last stop.") : "")}</div>`);
  };
  if (S.status) S.tick();
};
CHG.staffSt = el => { S.staffStation = +el.value; S.tick && S.tick(); };
ACT.coachDir = el => { S.coachDir = +el.dataset.v; S.tick && S.tick(); };
// every train's latest count, whatever station / platform is picked below
function liveCoaches(live) {
  if (!live.length) return "";
  const lv = l => l === "high" ? "high" : l === "medium" ? "med" : "low";
  return `<div class="card"><b>${t("On board now")}</b> <span class="small muted">${t("counted by the coach sensors when the doors last closed")}</span>
    ${live.map(x => `<div style="margin-top:10px"><div class="between"><span><b>${t("train {x}", {x: esc(x.train)})}</b> <span class="small muted">${t("left {s}", {s: esc(stByName(x.at))})} · ${esc(towards(x.direction))}</span></span>
      ${x.next_id != null ? `<button class="chip" data-act="coachGo" data-st="${x.next_id}" data-dir="${x.direction}">${t("Forecast at {s}", {s: esc(stName(x.next_id))})}</button>` : ""}</div>
      <div class="lrows">${x.coaches.map(c => `<div class="crow"><div class="cn">C${c.coach}</div><i><u style="width:${Math.min(100, c.pct)}%;background:var(--${lv(c.level)})"></u></i><b class="tnum">${c.pct}%</b></div>`).join("")}</div></div>`).join("")}</div>`;
}
ACT.coachGo = el => {
  S.staffStation = +el.dataset.st; S.coachDir = +el.dataset.dir;
  const sel = document.querySelector('[data-chg="staffSt"]'); if (sel) sel.value = S.staffStation;
  S.tick && S.tick();
};
function coachTrain(tr, D, i) {
  const north = S.coachDir === 0;
  const eqName = e => e.type === "transfer" ? lineName(e.line).replace(/ Line| ಮಾರ್ಗ/, "") : e.type === "lift" ? t("Lift") : t("Esc");
  // wide screens: the platform drawing
  const plat = `<div class="platform">
    <div class="ends"><span>${icon("chevL", "sm")} ${t("South end")}</span><span>${t("North end")} ${icon("chevR", "sm")}</span></div>
    ${tr.coaches.map(c => `<div class="coach ${c.level} ${c.women_only ? "w" : ""}" style="left:${c.stop_pos * 100}%;width:23%"><div class="f" style="height:${Math.min(100, c.pct)}%"></div><span>${c.pct}%</span><small>C${c.coach}${c.women_only ? " ♀" : ""} · ${c.people}</small></div>`).join("")}
    <span class="arrow" style="${north ? "right:-8px" : "left:-8px"}">${icon(north ? "chevR" : "chevL")}</span>
    <div class="edge"></div>
    ${D.layout.map(e => `<div class="eq ${e.working ? "" : "off"}" style="left:${e.pos * 100}%">${icon(EQ_ICON[e.type], "sm")}${esc(eqName(e))}</div>`).join("")}
  </div>`;
  // phones: one row per coach with a bar, plus what's on the platform next to it
  const rows = `<div class="crows">${[...tr.coaches].sort((a, b) => north ? b.stop_pos - a.stop_pos : a.stop_pos - b.stop_pos).map(c => {
    const near = D.layout.filter(e => Math.abs(e.pos - c.stop_pos) <= .13);
    return `<div class="crow"><div class="cn">C${c.coach}<small>${c.women_only ? `${icon("female", "sm")} ${t("Women")}` : t(c.position || "")}</small></div>
      <i><u style="width:${Math.min(100, c.pct)}%;background:var(--${c.level === "high" ? "high" : c.level === "medium" ? "med" : "low"})"></u></i><b class="tnum">${c.pct}%</b>
      ${near.length ? `<div class="near">${near.map(e => `<span class="${e.working ? "" : "off"}">${icon(EQ_ICON[e.type], "sm")}${esc(eqName(e))}</span>`).join("")}</div>` : ""}</div>`;
  }).join("")}<div class="small muted" style="margin-top:6px">${t("Listed front of the train first")} · ${tr.coaches.reduce((a, c) => a + c.people, 0)} ${t("people")}</div></div>`;
  return `<div class="card">
    <div class="between"><div><b>${i === 0 ? t("Next") : t("Then")}: ${t("train {x}", {x: esc(tr.train)})}</b> <span class="small muted">${tr.eta_min < 1 ? t("arriving") : t("in {n} min", {n: Math.round(tr.eta_min)})} · ${esc(tr.expected)}</span></div>${delayPill(tr.delay, tr.status === "disrupted")}</div>
    <div class="small muted" style="margin:2px 0 10px">${t("Forecast for when the doors open at {s}, after people get off.", {s: esc(stName(S.staffStation))})}</div>
    ${plat}${rows}
    ${tr.sensors ? `<div class="small muted" style="margin-top:8px">${t("On board now (counted when the doors closed at {s})", {s: esc(stByName(tr.sensors.at))})}: ${tr.sensors.coaches.map(c => `C${c.coach} <b>${c.pct}%</b>`).join(" · ")}<br>${t("Sensor → model, people")}: ${tr.sensors.coaches.map(c => `C${c.coach} ${c.sensor} → ${c.model}`).join(" · ")}</div>` : tr.projected ? `<div class="small muted" style="margin-top:8px">${t("This train hasn't started its trip yet: crowding is forecast from typical demand at this hour.")}</div>` : ""}
    <div style="margin-top:10px">${tr.recommendations.map(r => `<div class="rec ${r.warning ? "warn" : ""}">${iconFor(r.icon)}<div class="grow"><b>${esc(r.title)}</b><div>${esc(r.text)}</div></div>${r.coach ? `<span class="cno">${t("Coach")} ${r.coach}</span>` : ""}</div>`).join("")}</div>
  </div>`;
}

// ============================================================ STAFF: complaints
VIEWS.complaints = () => {
  const F = S.cFilter;
  LS.set(seenKey(), Date.now()); setBadge(0);
  $("view").innerHTML = `<h1>${t("Passenger reports")}</h1>
    <div class="card tight stack">
      <div class="seg"><button class="${F.scope === "mine" ? "on" : ""}" data-act="cScope" data-v="mine">${icon("pin", "sm")} ${esc(stByName(S.profile.stationName))}</button><button class="${F.scope === "all" ? "on" : ""}" data-act="cScope" data-v="all">${t("All stations")}</button></div>
      <div class="seg">${[["open", "Open"], ["in_progress", "In progress"], ["resolved", "Resolved"], ["all", "All"]].map(([k, l]) => `<button class="${F.status === k ? "on" : ""}" data-act="cStatus" data-v="${k}">${t(l)} <span id="cnt-${k}" class="tnum"></span></button>`).join("")}</div>
    </div>
    <div id="cList">${skelCard(3)}${skelCard(3)}</div>`;
  S.unsubs.push(S.store.watchComplaints(F.scope === "mine" ? {stations: myStations()} : {}, list => { S.complaints = list; renderStaffList(); }));
};
function renderStaffList() {
  const el = $("cList"); if (!el) return;
  const F = S.cFilter, all = S.complaints;
  ["open", "in_progress", "resolved"].forEach(k => { const c = $("cnt-" + k); if (c) c.textContent = all.filter(x => x.status === k).length || ""; });
  const list = all.filter(c => F.status === "all" || c.status === F.status).sort((a, b) => (b.urgent && b.status !== "resolved") - (a.urgent && a.status !== "resolved") || b.createdAt - a.createdAt);
  // don't redraw while staff are using a card (status dropdown open, note being typed, Update being pressed):
  // redrawing closed the dropdown and reset it every few seconds, so reports couldn't be handled
  const a = document.activeElement;
  if (a && a !== document.body && el.contains(a) && /^(SELECT|INPUT|TEXTAREA|BUTTON)$/.test(a.tagName)) { S.cPending = true; return; }
  // redraw only when something actually changed, so the list stays still between polls
  const key = JSON.stringify([F.status, list.map(c => [c.id, c.status, c.urgent, (c.updates || []).length, ago(c.createdAt)])]);
  if (key === S.cKey && !el.querySelector(".skel") && !S.cPending) return;
  S.cKey = key; S.cPending = false;
  // keep any status/note the staff member picked but hasn't sent yet
  const drafts = {};
  el.querySelectorAll("[id^=ns-], [id^=nn-]").forEach(f => { if (f.id.startsWith("nn-") ? f.value : f.dataset.touched) drafts[f.id] = f.value; });
  el.innerHTML = list.length ? list.map(c => ticketCard(c, true)).join("")
    : `<div class="card">${empty("checkCircle", F.status === "open" ? t("No open reports") : t("Nothing here"), F.status === "open" ? t("All caught up. New reports appear here straight away.") : "")}</div>`;
  Object.entries(drafts).forEach(([id, v]) => { const f = $(id); if (f) { f.value = v; if (id.startsWith("ns-")) f.dataset.touched = "1"; } });
  el.querySelectorAll("[id^=ns-]").forEach(f => f.addEventListener("change", () => { f.dataset.touched = "1"; }));
  if (!el.dataset.blurHook) { el.dataset.blurHook = "1"; el.addEventListener("focusout", () => setTimeout(() => { if (S.cPending && !el.contains(document.activeElement)) renderStaffList(); }, 0)); }
}
ACT.cScope = el => { S.cFilter.scope = el.dataset.v; VIEWS.complaints(); };
ACT.cStatus = el => { S.cFilter.status = el.dataset.v; document.querySelectorAll("[data-act=cStatus]").forEach(b => b.classList.toggle("on", b === el)); renderStaffList(); };
ACT.updTicket = async el => {
  const id = el.dataset.id, status = $("ns-" + id).value, note = $("nn-" + id).value.trim();
  el.disabled = true;
  try { await S.store.updateComplaint(id, status, note, `${S.profile.name} (${S.profile.designation})`); $("nn-" + id).value = ""; toast(t("Updated: the passenger can see it now")); }
  catch (e) { toast(e.message); }
  el.disabled = false;
};

// ============================================================ STAFF: station (equipment + announcements)
VIEWS.station = () => {
  $("view").innerHTML = `<h1>${t("Station")}</h1>
    <div class="card tight"><label class="f">${t("Station")}</label><select data-chg="stationPick">${netOpts(S.staffNet)}</select></div>
    <div class="cols">
      <div><h2>${t("Lifts & escalators")}</h2><div class="card" id="eqList">${skel("80%", 14)}${skel("60%", 14, "margin-top:14px")}${skel("70%", 14, "margin-top:14px")}</div>
        <p class="note">${t("Marking a lift or escalator out of service warns step-free passengers planning trips here, and changes the coach recommendations for people changing lines.")}</p></div>
      <div><h2>${t("Announce to passengers")}</h2>
        <div class="card"><div class="field"><textarea id="anText" placeholder="${t("e.g. Platform 2 very crowded: please use the stairs at the north end")}"></textarea></div>
          <div class="row"><div class="seg grow"><button class="on" data-act="anLvl" data-v="info">${icon("info", "sm")}${t("Info")}</button><button data-act="anLvl" data-v="warn">${icon("alert", "sm")}${t("Warning")}</button></div><button class="btn" data-act="announce">${t("Post")}</button></div>
          <div class="note" style="margin-top:8px">${t("Shown on the home screen of passengers travelling to or from this station.")}</div></div>
        <div id="anList"></div></div>
    </div>`;
  S.anLvl = "info";
  loadEq();
  S.unsubs.push(S.store.watchAnnouncements(a => { S.announcements = a; renderAnnList(); }));
};
CHG.stationPick = el => { S.staffNet = el.value; if (corrOf(S.staffNet) != null) S.staffStation = corrOf(S.staffNet); loadEq(); renderAnnList(); };
async function loadEq() {
  if (corrOf(S.staffNet) == null) {
    const el = $("eqList"); if (el) el.innerHTML = empty("lift", t("Lifts and escalators aren't tracked here yet"), t("Equipment status covers the Green Line stations in the simulator for now. Announcements work at every station."));
    return;
  }
  const eq = await api("/api/app/equipment?station=" + corrOf(S.staffNet));
  if (!$("eqList")) return;
  $("eqList").innerHTML = eq.map(e => `<div class="eqrow ${e.working ? "" : "off"}">${icon(EQ_ICON[e.type], "lg")}<div class="grow"><b>${esc(e.label)}</b>
    <div class="small muted">${e.working ? t("Working") : `<span style="color:var(--bad)">${t("Out of service")}</span>${e.note ? ": " + esc(e.note) : ""}`}${e.updated_by ? ` · ${esc(e.updated_by)}, ${esc(e.updated_at)}` : ""}</div></div>
    <button class="sw ${e.working ? "on" : ""}" data-act="eqTog" data-id="${e.id}" data-w="${e.working ? 1 : 0}" aria-label="${t("Working?")}"></button></div>`).join("")
    || empty("lift", t("No lifts or escalators listed"), "");
}
ACT.eqTog = async el => {
  const working = el.dataset.w !== "1";
  let note = "";
  if (!working) { note = await askText(t("What's wrong? (optional)"), t("e.g. Door stuck, engineer called"), t("Mark out of service")); if (note === null) return; }
  await api("/api/staff/equipment", {id: el.dataset.id, working, note, by: S.profile.name});
  toast(working ? t("Marked working") : t("Marked out of service")); loadEq();
};
ACT.anLvl = el => { S.anLvl = el.dataset.v; el.parentElement.querySelectorAll("button").forEach(b => b.classList.toggle("on", b === el)); };
ACT.announce = async () => {
  const text = $("anText").value.trim(); if (text.length < 4) return toast(t("Write a message first"));
  await S.store.addAnnouncement({station: S.staffNet, stationName: NW.station(S.staffNet)?.name || "", text, level: S.anLvl, by: S.profile.name, uid: S.user.uid});
  $("anText").value = ""; toast(t("Posted to passengers"));
};
function renderAnnList() {
  const el = $("anList"); if (!el) return;
  const list = S.announcements.filter(a => netIdOf(a.station) === S.staffNet);
  el.innerHTML = list.length ? list.map(a => `<div class="card tight"><div class="between"><span class="small row">${icon(a.level === "warn" ? "alert" : "info", "sm")} ${esc(a.text)}</span><button class="btn ghost sm" data-act="endAnn" data-id="${a.id}">${t("Remove")}</button></div><div class="small muted">${esc(a.by)} · ${ago(a.createdAt)}</div></div>`).join("")
    : `<div class="note" style="margin:4px">${t("No announcements live at this station.")}</div>`;
}
ACT.endAnn = async el => { await S.store.endAnnouncement(el.dataset.id); toast(t("Removed")); };

// ============================================================ STAFF: summary
VIEWS.summary = () => {
  $("view").innerHTML = `<div class="between"><h1>${t("Today at a glance")}</h1>${agoTag()}</div><div id="smTop">${statusStrip(S.status)}<div class="kpi">${skelCard(1)}${skelCard(1)}${skelCard(1)}${skelCard(1)}</div></div><div class="cols"><div id="smC"></div><div id="smOps">${skelCard(6)}</div></div>`;
  S.unsubs.push(S.store.watchComplaints({}, list => { S.complaints = list; renderSummaryC(); }));
  S.tick = async () => {
    const s = await api("/api/staff/summary");
    if (!$("smTop")) return;
    const L = s.accuracy;
    $("smTop").innerHTML = statusStrip(S.status) + `<div class="kpi">
      <div class="card tight"><span class="small muted">${t("Worst predicted delay")}</span><b class="tnum">${s.worst_delay.toFixed(1)} ${t("min")}</b></div>
      <div class="card tight"><span class="small muted">${t("Model error (live)")}</span><b class="tnum">${L.n ? L.model_mae + " " + t("min") : "–"}</b><span class="small muted">${L.n ? `${t("baseline")} ${L.baseline_mae} · ${L.n} ${t("checks")}` : t("waiting for arrivals")}</span></div>
      <div class="card tight"><span class="small muted">${t("Open reports")}</span><b class="tnum" id="kOpen">–</b><span class="small muted" id="kUrg"></span></div>
      <div class="card tight"><span class="small muted">${t("Lifts/escalators out")}</span><b class="tnum">${s.equipment_out.length}</b><span class="small muted">${t("of {n}", {n: s.equipment_total})}</span></div></div>`;
    $("smOps").innerHTML = `<div class="card"><b>${t("Busiest hours")}</b><div class="note" style="margin:2px 0 8px">${t("From real BMRCL ridership on this corridor (people per minute per platform)")}</div>
      ${s.peak_hours.map(h => `<div class="bar"><span class="tnum">${h.hour}</span><i><u style="width:${h.rate / Math.max(...s.peak_hours.map(x => x.rate)) * 100}%;background:var(--brand)"></u></i><b class="tnum">${h.rate}</b></div>`).join("")}</div>
      ${s.equipment_out.length ? `<div class="card"><b>${t("Out of service")}</b>${s.equipment_out.map(e => `<div class="small row" style="padding:5px 0">${icon("wrench", "sm")} ${esc(stByName(e.station))}: ${esc(e.label)}${e.note ? " · " + esc(e.note) : ""}</div>`).join("")}</div>` : ""}
      ${s.alerts.length ? `<div class="card"><b>${t("Train alerts")}</b>${s.alerts.map(a => `<div class="alert"><b class="tnum">${esc(a.at)}</b><span>${esc(a.text)}</span></div>`).join("")}</div>` : ""}`;
    renderSummaryC();
    updateAgo();
  };
  if (S.status) S.tick();
};
function renderSummaryC() {
  const el = $("smC"); if (!el) return;
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const all = S.complaints, td = all.filter(c => c.createdAt >= today.getTime());
  const open = all.filter(c => c.status !== "resolved"), urg = open.filter(c => c.urgent);
  if ($("kOpen")) { $("kOpen").textContent = open.length; $("kUrg").innerHTML = urg.length ? `<span style="color:var(--bad)">${t("{n} urgent", {n: urg.length})}</span>` : t("none urgent"); }
  const by = Object.keys(CATS).map(k => [k, td.filter(c => c.category === k).length]).filter(x => x[1]);
  const mx = Math.max(1, ...by.map(x => x[1]));
  const st = {}; open.forEach(c => st[c.stationName] = (st[c.stationName] || 0) + 1);
  el.innerHTML = `<div class="card"><b>${t("Reports today: {n}", {n: td.length})}</b><div style="margin-top:8px">${by.length ? by.map(([k, n]) => `<div class="bar"><span>${icon(CATS[k].icon, "sm")} ${t(CATS[k].label)}</span><i><u style="width:${n / mx * 100}%"></u></i><b class="tnum">${n}</b></div>`).join("") : `<div class="note">${t("No reports yet today.")}</div>`}</div></div>
    <div class="card"><b>${t("Open reports by station")}</b><div style="margin-top:6px">${Object.keys(st).length ? Object.entries(st).sort((a, b) => b[1] - a[1]).map(([s, n]) => `<div class="kv"><span>${esc(stByName(s))}</span><b class="tnum">${n}</b></div>`).join("") : `<div class="note">${t("All clear.")}</div>`}</div>
    <button class="btn ghost sm" style="margin-top:10px" data-act="go" data-v="complaints">${t("Open reports")} ${icon("chevR", "sm")}</button></div>`;
}

boot();
