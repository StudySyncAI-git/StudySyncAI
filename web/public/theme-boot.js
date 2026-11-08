/* StudySync 自动主题：白天「麦金晴昼」，日落后「樱粉夜色」。
   纯本地天文算法计算日出/日落，不联网、不依赖任何库。
   本文件在 <head> 同步执行，首帧就设定 data-theme，避免主题闪烁。 */
(function () {
  "use strict";

  var MODE_KEY = "ss-theme-mode";   // auto | light | dark
  var GEO_KEY = "ss-geo";           // { lat, lon, label }
  var LEGACY_KEY = "ss-theme";      // 旧版手动主题，升级后清理
  var DEFAULT_GEO = { lat: 39.9042, lon: 116.4074, label: "北京" };
  var DEG = Math.PI / 180;

  function read(key) { try { return window.localStorage.getItem(key); } catch (e) { return null; } }
  function write(key, val) { try { window.localStorage.setItem(key, val); } catch (e) {} }
  function remove(key) { try { window.localStorage.removeItem(key); } catch (e) {} }
  function emit() {
    try { window.dispatchEvent(new CustomEvent("ss-theme-change")); } catch (e) {}
  }
  function currentTheme() {
    try { return document.documentElement.dataset.theme || ""; } catch (e) { return ""; }
  }

  function getGeo() {
    try {
      var raw = read(GEO_KEY);
      if (raw) {
        var g = JSON.parse(raw);
        if (g && isFinite(g.lat) && isFinite(g.lon) &&
            Math.abs(g.lat) <= 90 && Math.abs(g.lon) <= 180) {
          return { lat: +g.lat, lon: +g.lon, label: String(g.label || "自定义") };
        }
      }
    } catch (e) {}
    return { lat: DEFAULT_GEO.lat, lon: DEFAULT_GEO.lon, label: DEFAULT_GEO.label };
  }

  function setGeo(lat, lon, label) {
    write(GEO_KEY, JSON.stringify({ lat: +lat, lon: +lon, label: label || "自定义" }));
    apply(); emit();
  }

  /* 新版默认「自动」；旧的 ss-theme 手动值不再沿用，避免升级后仍锁在手动模式 */
  function getMode() {
    var m = read(MODE_KEY);
    return m === "auto" || m === "light" || m === "dark" ? m : "auto";
  }
  function setMode(mode) {
    if (mode !== "auto" && mode !== "light" && mode !== "dark") mode = "auto";
    write(MODE_KEY, mode);
    remove(LEGACY_KEY);
    apply(); emit();
  }

  /* 日出方程（NOAA 简化式）：返回本地时区的 sunrise / sunset Date。
     太阳中心 -0.833° 视为日出日落，含大气折射修正。 */
  function toJulian(ms) { return ms / 86400000 + 2440587.5; }
  function fromJulian(j) { return (j - 2440587.5) * 86400000; }

  function sunTimes(date) {
    var d = date || new Date();
    var geo = getGeo();
    /* n 必须基于当日 UTC 0 点（Julian 日以正午换日），用正午会整体错后一天 */
    var midnightUTC = Date.UTC(d.getFullYear(), d.getMonth(), d.getDate(), 0, 0, 0);
    var n = Math.ceil(toJulian(midnightUTC) - 2451545.0 + 0.0008);
    var jstar = n - geo.lon / 360;              // 东经为正：正午在 UTC 更早
    var m = (357.5291 + 0.98560028 * jstar) % 360;
    var mr = m * DEG;
    var c = 1.9148 * Math.sin(mr) + 0.02 * Math.sin(2 * mr) + 0.0003 * Math.sin(3 * mr);
    var l = (m + 102.9372 + c + 180) % 360;
    var lr = l * DEG;
    var jtransit = 2451545.0 + jstar + 0.0053 * Math.sin(mr) - 0.0069 * Math.sin(2 * lr);
    var decl = Math.asin(Math.sin(lr) * Math.sin(23.44 * DEG));
    var phi = geo.lat * DEG;
    var cosw = (Math.sin(-0.833 * DEG) - Math.sin(phi) * Math.sin(decl)) /
               (Math.cos(phi) * Math.cos(decl));
    var polar = !isFinite(cosw) || cosw > 1 || cosw < -1;
    cosw = Math.max(-1, Math.min(1, cosw));
    var omega = Math.acos(cosw) / DEG;          // 时角，单位度
    return {
      sunrise: new Date(fromJulian(jtransit - omega / 360)),
      sunset: new Date(fromJulian(jtransit + omega / 360)),
      polar: polar,
    };
  }

  function resolve(now) {
    var mode = getMode();
    if (mode === "light") return "light";
    if (mode === "dark") return "";
    var d = now || new Date();
    var t = sunTimes(d);
    if (t.polar) return "";                     // 极昼/极夜兜底：保持夜色
    return d.getTime() >= t.sunrise.getTime() && d.getTime() < t.sunset.getTime()
      ? "light" : "";
  }

  function apply() {
    var theme = resolve(new Date());
    try { document.documentElement.dataset.theme = theme; } catch (e) {}
    return theme;
  }

  function nextSwitch(now) {
    var d = now || new Date();
    var t = sunTimes(d);
    if (d.getTime() < t.sunrise.getTime()) return t.sunrise;
    if (d.getTime() < t.sunset.getTime()) return t.sunset;
    return sunTimes(new Date(d.getTime() + 86400000)).sunrise;
  }

  /* 后台常驻时每分钟检查；多标签页通过 storage 事件同步 */
  function tick() {
    if (getMode() !== "auto") return;
    if (resolve(new Date()) !== currentTheme()) { apply(); emit(); }
  }

  window.StudySyncTheme = {
    DEFAULT_GEO: DEFAULT_GEO,
    MODE_LABEL: { auto: "自动（按日出日落）", light: "固定：麦金晴昼", dark: "固定：樱粉夜色" },
    getMode: getMode, setMode: setMode,
    getGeo: getGeo, setGeo: setGeo,
    sunTimes: sunTimes, resolve: resolve,
    apply: apply, nextSwitch: nextSwitch, tick: tick,
  };

  apply();
  try {
    setInterval(tick, 60000);
    window.addEventListener("storage", function (e) {
      if (e.key === MODE_KEY || e.key === GEO_KEY) { apply(); emit(); }
    });
  } catch (e) {}
})();
