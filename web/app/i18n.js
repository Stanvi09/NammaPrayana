// UI text helper. English only for now: every string in app.js goes through t(), so a Kannada
// (or any other) translation can be added later by filling DICT and calling setLang("kn").
const DICT = {en: {}};
let current = "en";

export const lang = () => current;
export function setLang(l) {
  current = DICT[l] ? l : "en";
  document.documentElement.lang = current;
}
export function t(s, vars) {
  let out = (DICT[current] && DICT[current][s]) || s;
  if (vars) out = out.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? vars[k] : m));
  return out;
}
// Local-language station names, cause and fault labels go here when a translation is added.
export const KN_STATIONS = {};
export const knCause = () => null;
export const knFault = () => null;
