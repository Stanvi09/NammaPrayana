// People data: logins, profiles, complaints, announcements.
// Firebase (Auth + Firestore) when firebase-config.js is filled in; otherwise a demo stand-in on
// the NammaPrayana server (/api/demo/*) with the same data shapes.
import { firebaseConfig } from "./firebase-config.js";

const FB = "https://www.gstatic.com/firebasejs/10.12.2/";

async function http(path, method = "GET", body) {
  const r = await fetch(path, {method, headers: {"Content-Type": "application/json"},
    body: body === undefined ? undefined : JSON.stringify(body)});
  if (!r.ok) { let m = r.status; try { m = (await r.json()).detail; } catch (e) {} throw new Error(m); }
  return r.json();
}

const refCode = () => "NP-" + Date.now().toString(36).slice(-5).toUpperCase() + Math.floor(Math.random() * 36).toString(36).toUpperCase();

// ============================================================================ demo
function demoStore() {
  const KEY = "np_demo_session";
  let user = null;
  try { user = JSON.parse(localStorage.getItem(KEY)); } catch (e) {}
  const listeners = new Set();
  const poll = (fn, cb) => { let on = true; const go = async () => { if (!on) return; try { cb(await fn()); } catch (e) {} setTimeout(go, 3000); }; go(); return () => { on = false; }; };
  return {
    mode: "demo",
    onAuth(cb) { listeners.add(cb); cb(user); return () => listeners.delete(cb); },
    async sendOtp(phone) {
      return {async confirm(code) {
        user = await http("/api/demo/verify", "POST", {phone, code});
        try { localStorage.setItem(KEY, JSON.stringify(user)); } catch (e) {}
        listeners.forEach(f => f(user));
        return user;
      }};
    },
    async signOut() { user = null; try { localStorage.removeItem(KEY); } catch (e) {} listeners.forEach(f => f(null)); },
    async getProfile(uid) { const p = await http("/api/demo/users/" + uid); return p && p.uid ? p : null; },
    async saveProfile(uid, data) { return http("/api/demo/users/" + uid, "PUT", data); },
    async addComplaint(data) { return http("/api/demo/complaints", "POST", {...data, ref: refCode(), status: "open", updates: []}); },
    watchComplaints(filter, cb) {
      const q = new URLSearchParams(); if (filter.uid) q.set("uid", filter.uid);
      (filter.stations || (filter.station != null ? [filter.station] : [])).forEach(s => q.append("station", s));
      return poll(() => http("/api/demo/complaints?" + q), cb);
    },
    async updateComplaint(id, status, note, by) {
      return http("/api/demo/complaints/" + id, "PATCH", {status, updatedAt: Date.now(), updates: {status, note, by, at: Date.now()}});
    },
    async addAnnouncement(data) { return http("/api/demo/announcements", "POST", {...data, active: true}); },
    watchAnnouncements(cb) { return poll(async () => (await http("/api/demo/announcements")).filter(a => a.active), cb); },
    async endAnnouncement(id) { return http("/api/demo/announcements/" + id, "PATCH", {active: false}); },
  };
}

// ============================================================================ firebase
async function firebaseStore(cfg) {
  const {initializeApp} = await import(FB + "firebase-app.js");
  const A = await import(FB + "firebase-auth.js");
  const F = await import(FB + "firebase-firestore.js");
  const app = initializeApp(cfg);
  const auth = A.getAuth(app);
  auth.languageCode = "en";
  const db = F.getFirestore(app);
  const sorted = snap => snap.docs.map(d => ({id: d.id, ...d.data()})).sort((a, b) => (b.createdAt || 0) - (a.createdAt || 0));
  let verifier = null;
  return {
    mode: "firebase",
    onAuth(cb) { return A.onAuthStateChanged(auth, u => cb(u ? {uid: u.uid, phone: u.phoneNumber} : null)); },
    async sendOtp(phone, buttonId) {
      if (verifier) { try { verifier.clear(); } catch (e) {} }
      verifier = new A.RecaptchaVerifier(auth, buttonId || "recaptcha", {size: "invisible"});
      const conf = await A.signInWithPhoneNumber(auth, phone, verifier);
      return {async confirm(code) { const c = await conf.confirm(code); return {uid: c.user.uid, phone: c.user.phoneNumber}; }};
    },
    async signOut() { await A.signOut(auth); },
    async getProfile(uid) { const s = await F.getDoc(F.doc(db, "users", uid)); return s.exists() ? s.data() : null; },
    async saveProfile(uid, data) {
      const ref = F.doc(db, "users", uid);
      const cur = await F.getDoc(ref);
      if (cur.exists()) {
        const {role, approved, ...rest} = data;              // role and approval can't be changed by the user
        await F.updateDoc(ref, {...rest, updatedAt: Date.now()});
      } else {
        await F.setDoc(ref, {...data, uid, approved: false, createdAt: Date.now()});
      }
      return (await F.getDoc(ref)).data();
    },
    async addComplaint(data) {
      const d = {...data, ref: refCode(), status: "open", updates: [], createdAt: Date.now()};
      const r = await F.addDoc(F.collection(db, "complaints"), d);
      return {id: r.id, ...d};
    },
    watchComplaints(filter, cb) {
      const col = F.collection(db, "complaints");
      const st = filter.stations || (filter.station != null ? [filter.station] : null);
      const q = filter.uid ? F.query(col, F.where("uid", "==", filter.uid))
        : st ? F.query(col, F.where("station", "in", st.slice(0, 10))) : col;
      return F.onSnapshot(q, s => cb(sorted(s)), e => console.warn(e));
    },
    async updateComplaint(id, status, note, by) {
      await F.updateDoc(F.doc(db, "complaints", id), {status, updatedAt: Date.now(),
        updates: F.arrayUnion({status, note, by, at: Date.now()})});
    },
    async addAnnouncement(data) { return F.addDoc(F.collection(db, "announcements"), {...data, active: true, createdAt: Date.now()}); },
    watchAnnouncements(cb) {
      return F.onSnapshot(F.query(F.collection(db, "announcements"), F.where("active", "==", true)), s => cb(sorted(s)), e => console.warn(e));
    },
    async endAnnouncement(id) { await F.updateDoc(F.doc(db, "announcements", id), {active: false}); },
  };
}

// Production never falls back to the demo login (any number + 123456): if Firebase isn't set
// up or fails to load, sign-in is shown as unavailable instead.
function offStore(reason) {
  const fail = async () => { throw new Error(reason); };
  return {
    mode: "off", error: reason,
    onAuth(cb) { cb(null); return () => {}; },
    sendOtp: fail, signOut: async () => {}, getProfile: async () => null, saveProfile: fail,
    addComplaint: fail, watchComplaints() { return () => {}; }, updateComplaint: fail,
    addAnnouncement: fail, watchAnnouncements(cb) { cb([]); return () => {}; }, endAnnouncement: fail,
  };
}

export async function createStore(meta = {}) {
  const demoAllowed = meta.demo_login !== false;
  if (firebaseConfig && firebaseConfig.apiKey) {
    try { return await firebaseStore(firebaseConfig); }
    catch (e) {
      console.error("Firebase failed to load", e);
      if (!demoAllowed) return offStore("Sign-in is temporarily unavailable. Please try again later.");
      const s = demoStore(); s.error = String(e.message || e); return s;
    }
  }
  return demoAllowed ? demoStore() : offStore("Sign-in isn't set up on this server yet.");
}
