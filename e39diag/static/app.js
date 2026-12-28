import { ChartGroup } from "./chart.js";
import { TEXT } from "./text.js";

const $ = id => document.getElementById(id);
const el = (tag, props = {}, ...children) => {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...children);
  return e;
};
const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private window */ } },
};
const api = async (method, path, body) => {
  const r = await fetch(`/api/${path}`, {
    method,
    headers: { "X-E39diag": "1", ...(body && { "Content-Type": "application/json" }) },
    body: body && JSON.stringify(body),
  });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r;
};

const WINDOW = 60; // seconds shown in the live charts
const defs = await (await fetch("/api/definitions")).json();
const byName = new Map([...defs.measurements, ...defs.chassis].map(m => [m.name, m]));
const HEATING = defs.chassis.map(c => c.name).filter(n => n.startsWith("heat."));
const CHASSIS = defs.chassis.map(c => c.name).filter(n => !n.startsWith("heat."));
// What the car is asked for: the chosen engine values, or what the chassis, the heating or the health tab needs.
// The heating tab also reads the pedal and the feed pressure, so one recording is enough for the drive analysis.
const polled = () => tab === "chassis" ? ["dzmNmit", ...CHASSIS] : tab === "heating" ? ["dzmNmit", "anmWTF", "fgmFGAKT", "mrmPWGfi", "anmVDF", ...HEATING] : tab === "health" ? defs.health : selected;
const sendPolled = () => api("POST", "channels", { names: polled() }).catch(() => { /* sent again on reconnect */ });
// The language of the computer, until the button is used. That choice holds as long as the computer keeps its language.
const chosen = store.get("language", {});
let lang = chosen.system === defs.language && TEXT[chosen.lang] ? chosen.lang : defs.language;
let T = TEXT[lang];
let status = null;
let selected = store.get("selected", defs.defaults).filter(n => byName.has(n));
const latest = new Map();  // name -> value
const samples = new Map(); // name -> [[time, value], ...]
let lastTime = Date.now() / 1000;

const DIGITS = { mbar: 0, rpm: 0, "ot/min": 0, km: 0, "mg/stroke": 0, "mg/zdvih": 0, "µs": 0, Nm: 0, mA: 0, V: 2, "mm³": 2 };
const locale = () => lang === "cs" ? "cs-CZ" : "en-GB";
const format = (v, unit) => {
  const d = DIGITS[unit] ?? 1;
  return v == null ? "–" : v.toLocaleString(locale(), { minimumFractionDigits: d, maximumFractionDigits: d });
};
const show = name => format(latest.get(name), byName.get(name)?.unit.en);

// ---- Engine

const PAIRS = [
  ["boost", "ldmP_Llin", "ldmP_Lsoll", [800, 2400]],
  ["rail", "anmKDF", "zumPQsoll", [0, 1400]],
  ["air", "armM_List", "armM_Lsoll", [0, 900]],
];
const SIDE = ["anmWTF", "anmUBT", "mrmPWGfi", "mrmM_EAKT", "fgmFGAKT", "anmLTF"];
const liveCharts = new ChartGroup($("charts"));
let readings = new Map();

function buildEngine() {
  liveCharts.clear();
  for (const [key, actual, target, range] of PAIRS) {
    const names = [actual, target].filter(n => selected.includes(n));
    if (!names.length) continue;
    const unit = byName.get(names[0]).unit[lang];
    liveCharts.add({
      title: T[key], unit, range, locale: locale(), format: v => format(v, unit),
      series: names.map(n => ({
        label: n === target ? T.target : T.actual, target: n === target, points: () => samples.get(n) ?? [],
      })),
      window: () => [lastTime - WINDOW, lastTime],
      timeLabel: (t, end) => `${Math.round(t - end)} s`,
    });
  }
  const elsewhere = new Set(["dzmNmit", ...PAIRS.flatMap(p => [p[1], p[2]]), ...defs.cylinders, ...SIDE]);
  const names = [...SIDE.filter(n => selected.includes(n)), ...selected.filter(n => !elsewhere.has(n))];
  readings = new Map();
  $("readings").replaceChildren(...names.map(n => {
    const value = el("span"), m = byName.get(n);
    readings.set(n, value);
    return el("div", {}, el("dt", { textContent: m.label[lang] }),
      el("dd", {}, value, " ", el("small", { textContent: m.unit[lang] })));
  }));
  $("rpm-unit").textContent = byName.get("dzmNmit")?.unit[lang] ?? "";
}

function drawEngine() {
  const rpm = latest.get("dzmNmit");
  $("rpm").textContent = format(rpm, "rpm");
  $("rpm-bar").style.transform = `scaleX(${Math.min(1, (rpm ?? 0) / 5000)})`;
  for (const [n, value] of readings) value.textContent = show(n);
  liveCharts.draw();
}

// ---- Cylinders

function drawCylinders() {
  const values = defs.cylinders.map(n => status?.cylinder_test ? latest.get(n) : null);
  const max = Math.max(2, ...values.map(v => Math.abs(v ?? 0)));
  $("cyl").replaceChildren(...values.map((v, i) => {
    const bar = el("i", { className: v < 0 ? "down" : "up" });
    bar.style.height = `${Math.abs(v ?? 0) / max * 50}%`;
    return el("div", {},
      el("b", { textContent: (v > 0 ? "+" : "") + format(v, "mm³") }), el("span", { textContent: "mm³" }),
      el("div", { className: "bar" }, bar), el("span", { textContent: `${T.cyl} ${i + 1}` }));
  }));
}

// ---- Engine health

const warmCharts = new ChartGroup($("warm-charts"));
const WARMUP = { anmWTF: [0, 100], dzmNmit: [0, 3000], fgmFGAKT: [0, 50], camT_UMG: [0, 20] }; // smallest range of each chart
let health = [], curve = [], healthError = "", healthAsked = 0;

async function loadHealthSources() {
  const list = await (await api("GET", "recordings")).json().catch(() => []), select = $("health-source"), keep = select.value;
  select.replaceChildren(el("option", { value: "", textContent: T.healthLive }),
    ...list.map(f => el("option", { value: f.name, textContent: recordingName(f.name) })));
  select.value = list.some(f => f.name === keep) ? keep : "";
  await loadHealth();
}

async function loadHealth() {
  const source = $("health-source").value;
  healthAsked = Date.now();
  try {
    const result = await (await api("GET", source ? `health?recording=${encodeURIComponent(source)}` : "health")).json();
    if (source !== $("health-source").value) return; // another source was chosen meanwhile
    health = result.checks;
    curve = result.curve;
    healthError = "";
  } catch (e) {
    if (source !== $("health-source").value) return;
    health = [];
    curve = [];
    healthError = `${T.healthFail}: ${e.message}`;
  }
  drawHealth();
}

function healthItem(h) {
  const [title, condition] = T.healthChecks[h.key], number = v => format(v, h.unit), [low, high] = h.limits;
  const limit = high == null ? `${T.healthFrom} ${number(low)}` : `${number(low)} – ${number(high)}`;
  const reason = h.reason === "missing" ? T.healthMissing(h.missing.map(n => byName.get(n)?.label[lang] ?? n).join(", ")) : T.healthReason[h.reason];
  const detail = h.cylinders?.length ? h.cylinders.map((v, i) => `${i + 1}: ${number(v)}`).join(" · ")
    : h.range && h.range[0] !== h.range[1] ? `${T.healthRange} ${number(h.range[0])} – ${number(h.range[1])} ${h.unit}` : "";
  return el("li", {}, el("div", {}, el("h3", { textContent: title }), el("p", { textContent: condition }),
    ...[reason, detail].filter(Boolean).map(text => el("p", { textContent: text }))),
  el("div", { className: "value" }, el("b", { textContent: number(h.value) }), ` ${h.unit}`,
    el("p", { textContent: `${T.healthLimit}: ${limit}` })),
  el("span", { className: `state ${h.state}`, textContent: T.healthState[h.state] }));
}

function drawHealth() {
  $("health-note").textContent = healthError;
  $("health-note").classList.toggle("bad", !!healthError);
  $("health-list").replaceChildren(...health.map(healthItem));
  drawWarmup();
}

function drawWarmup() {
  const shown = Object.keys(WARMUP).filter(n => curve.some(p => p.v[n] != null)), warm = health.find(h => h.key === "coolant")?.warmup;
  $("warmup").hidden = !shown.includes("anmWTF");
  warmCharts.clear();
  if ($("warmup").hidden) return;
  $("warm-note").textContent = warm ? T.warmTime(format(warm.from, "°C"), format(warm.minutes, "min")) : T.warmNoTime;
  for (const n of shown) {
    const m = byName.get(n), points = curve.map(p => [p.t, p.v[n]]);
    warmCharts.add({
      title: m.label[lang], unit: m.unit[lang], locale: locale(), format: v => format(v, m.unit.en),
      range: WARMUP[n],
      series: [{ points: () => points }], window: () => [0, Math.max(1, curve.at(-1).t)], timeLabel: minutes,
    });
  }
}

const minutes = t => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;

// live values are judged again every two seconds, a recording does not change
function refreshHealth() {
  if (!$("health-source").value && Date.now() - healthAsked > 2000) loadHealth();
}

// ---- Drive analysis

let driveResult = null, driveError = "";

async function loadDriveSources() {
  const list = await (await api("GET", "recordings")).json().catch(() => []), select = $("drive-source"), keep = select.value;
  select.replaceChildren(...list.map(f => el("option", { value: f.name, textContent: recordingName(f.name) })));
  select.value = list.some(f => f.name === keep) ? keep : list[0]?.name ?? "";
  await loadDrive();
}

async function loadDrive() {
  const source = $("drive-source").value;
  driveResult = null;
  driveError = "";
  if (source) {
    try {
      const result = await (await api("GET", `drive?recording=${encodeURIComponent(source)}`)).json();
      if (source !== $("drive-source").value) return; // another recording was chosen meanwhile
      driveResult = result;
    } catch (e) {
      if (source !== $("drive-source").value) return;
      driveError = `${T.healthFail}: ${e.message}`;
    }
  }
  drawDrive();
}

const table = (head, rows) => el("div", { className: "scroll" }, el("table", {},
  el("thead", {}, el("tr", {}, ...head.map(h => el("th", { textContent: h })))),
  el("tbody", {}, ...rows.map(cells => el("tr", {}, ...cells.map(c => typeof c === "string" ? el("td", { textContent: c }) : c))))));

function verdict(title, name, texts) {
  return el("div", { className: "verdict" }, el("h3", { textContent: title }), el("b", { textContent: name }),
    ...texts.filter(Boolean).map(text => el("p", { textContent: text })));
}

function heatingResult(h) {
  const names = h.missing.map(n => byName.get(n)?.label[lang] ?? n).join(", ");
  const reason = h.reason === "missing" ? `${T.healthMissing(names)} ${T.driveRecordHint}` : T.driveReason[h.reason];
  const unclear = h.result === "unclear", part = h.cooled.length === 1 ? T.driveOneSide[h.cooled[0]] : "";
  const box = el("section", {}, verdict(T.tabs.heating, T.driveHeat[h.result][0], unclear ? [reason] : [T.driveHeat[h.result][1], part]));
  if (!h.events.length) return box;
  const arrow = ([a, b], unit, last) => [a, b, ...(last === undefined ? [] : [last])].map(v => format(v, unit)).join(" → ");
  const percent = pair => pair.map(v => v == null ? "–" : Math.round(v)).join(" → ");
  const share = pair => pair.map(v => v == null ? "–" : `${Math.round(v * 100)} %`).join(" → ");
  box.append(table(T.driveHeatHead, h.events.map(e => {
    const sides = Object.values(e.sides), flaps = Object.entries(e.flaps).map(([n, pair]) => `${byName.get(n).label[lang]} ${percent(pair)}\u00a0%`);
    const two = f => el("td", {}, ...sides.map(s => el("div", { textContent: f(s) })));
    return [minutes(e.t), `${Math.round(e.seconds)} s`, format(e.rpm, "rpm"),
      two(s => arrow(s.core, "°C", s.back)), two(s => arrow(s.set, "°C")), two(s => percent(s.demand)), two(s => share(s.valve)),
      share(e.pump), el("td", { className: "text", textContent: flaps.join(", ") || T.driveNoChange }),
      el("td", { className: "text", textContent: e.result === "unclear" ? `${T.driveHeat.unclear[0]}. ${T.driveReason[e.reason]}` : T.driveHeat[e.result][0] })];
  })), el("p", { className: "hint", textContent: T.driveHeatKey }));
  return box;
}

function feedResult(f, worse) {
  const bar = v => v == null ? "–" : v.toLocaleString(locale(), { minimumFractionDigits: 2, maximumFractionDigits: 2 }), unclear = f.result === "unclear";
  const reason = f.reason === "missing" ? T.healthMissing(f.missing.map(n => byName.get(n)?.label[lang] ?? n).join(", ")) : T.driveReason[f.reason];
  const box = el("section", {}, verdict(T.healthChecks.feed[0], T.driveFeed[f.result][0], [
    unclear ? reason : T.driveFeed[f.result][1],
    f.fell == null ? "" : T.driveFell(bar(f.fell)), f.load == null ? "" : T.driveLoad(bar(f.load)),
    f.trend == null ? "" : f.trend <= -worse ? T.driveWorse(bar(-f.trend)) : T.driveSteady]));
  if (f.table.length) box.append(table(T.driveFeedHead, f.table.map(x => [`${format(x.rpm[0], "rpm")} – ${format(x.rpm[1], "rpm")}`, bar(x.all), bar(x.off), bar(x.full)])),
    el("p", { className: "hint", textContent: T.driveFeedKey(bar(f.limit)) }));
  return box;
}

function drawDrive() {
  $("drive-note").textContent = driveError || ($("drive-source").value ? "" : T.recNone);
  $("drive-note").classList.toggle("bad", !!driveError);
  $("drive-results").replaceChildren(...(driveResult ? [heatingResult(driveResult.heating), feedResult(driveResult.feed, driveResult.worse)] : []));
}

// ---- Chassis

const chassisCharts = new ChartGroup($("chassis-charts"));
let chassisCells = new Map(), wheelCells = new Map(), switchCells = new Map();
const WHEELS = [["dsc.wheel_fl", "dsc.wheel_fr"], ["dsc.wheel_rl", "dsc.wheel_rr"]].flat();
// the values that have no chart of their own
const CHASSIS_LIST = ["lws.rate", "lws.speed", "dsc.ignition", "dsc.brake_light_u", "dsc.sensor_u", "dsc.button_u"];

function buildChassis() {
  chassisCharts.clear();
  const line = (title, names, range) => {
    const unit = byName.get(names[0]).unit[lang];
    chassisCharts.add({
      title, unit, range, locale: locale(), format: v => format(v, unit),
      series: names.map((n, i) => ({ label: names.length > 1 ? (i ? T.sensor : "DSC") : "", target: i > 0, points: () => samples.get(n) ?? [] })),
      window: () => [lastTime - WINDOW, lastTime],
      timeLabel: (t, end) => `${Math.round(t - end)} s`,
    });
  };
  line(T.steering, ["dsc.angle", "lws.angle"], [-90, 90]);
  line(T.yaw, ["dsc.yaw"], [-20, 20]);
  line(T.lateral, ["dsc.lateral"], [-5, 5]);
  line(T.pressure, ["dsc.pressure"], [0, 40]);
  wheelCells = new Map();
  $("wheels").replaceChildren(...WHEELS.map(n => {
    const value = el("b");
    wheelCells.set(n, value);
    return el("div", {}, el("span", { textContent: byName.get(n).label[lang] }), value, " ", el("small", { textContent: byName.get(n).unit[lang] }));
  }));
  switchCells = new Map();
  $("switches").replaceChildren(...defs.chassis.filter(c => c.switch && CHASSIS.includes(c.name)).map(c => {
    const item = el("li", { textContent: c.label[lang] });
    switchCells.set(c.name, item);
    return item;
  }));
  chassisCells = new Map();
  $("chassis-readings").replaceChildren(...CHASSIS_LIST.map(n => {
    const value = el("span"), m = byName.get(n);
    chassisCells.set(n, value);
    return el("div", {}, el("dt", { textContent: m.label[lang] }), el("dd", {}, value, " ", el("small", { textContent: m.unit[lang] })));
  }));
}

function drawChassis() {
  const angle = latest.get("dsc.angle") ?? latest.get("lws.angle");
  $("angle").textContent = format(latest.get("dsc.angle"), "°");
  // a positive angle means turned to the left, confirmed on the car
  $("wheel").firstElementChild.style.transform = `rotate(${-(angle ?? 0)}deg)`;
  $("angle-note").textContent = T.angleNote(format(latest.get("lws.angle"), "°"));
  for (const [n, value] of [...wheelCells, ...chassisCells]) value.textContent = show(n);
  for (const [n, item] of switchCells) item.classList.toggle("on", latest.get(n) === 1);
  unitNote($("chassis-note"), ["56", "57"]);
  chassisCharts.draw();
}

function unitNote(note, units) {
  const problems = Object.entries(status?.chassis?.errors ?? {}).filter(([addr]) => units.includes(addr))
    .map(([addr, e]) => T.chassisFail(T.chassisUnits[addr] ?? addr, T.errors[e] ?? e));
  note.textContent = problems.join(" ");
  note.classList.toggle("bad", problems.length > 0);
}

// ---- Heating

const heatCharts = new ChartGroup($("heat-charts"));
const HEAT_FLAPS = HEATING.filter(n => n.startsWith("heat.flap_"));
const HEAT_SWITCHES = HEATING.filter(n => byName.get(n).switch);
const HEAT_LIST = ["dzmNmit", "fgmFGAKT", "anmWTF", ...HEATING.filter(n => !HEAT_FLAPS.includes(n) && !HEAT_SWITCHES.includes(n))];
let heatCells = new Map(), heatPills = new Map(), heatBars = new Map();

function buildHeating() {
  heatCharts.clear();
  const line = (title, names, labels, range) => heatCharts.add({
    title, unit: "°C", range, locale: locale(), format: v => format(v, "°C"),
    series: names.map((n, i) => ({ label: labels[i] ?? "", target: i > 0, points: () => samples.get(n) ?? [] })),
    window: () => [lastTime - WINDOW, lastTime],
    timeLabel: (t, end) => `${Math.round(t - end)} s`,
  });
  line(T.heatCoreL, ["heat.core_l", "heat.core_set_l"], [T.actual, T.target], [0, 100]);
  line(T.heatCoreR, ["heat.core_r", "heat.core_set_r"], [T.actual, T.target], [0, 100]);
  line(byName.get("anmWTF").label[lang], ["anmWTF"], [], [0, 100]);
  line(T.heatRoom, ["heat.inside", "heat.set_l"], [T.actual, T.heatSet], [0, 30]);
  heatCells = new Map();
  $("heat-readings").replaceChildren(...HEAT_LIST.map(n => {
    const value = el("span"), m = byName.get(n);
    heatCells.set(n, value);
    return el("div", {}, el("dt", { textContent: m.label[lang] }), el("dd", {}, value, " ", el("small", { textContent: m.unit[lang] })));
  }));
  heatPills = new Map();
  $("heat-switches").replaceChildren(...HEAT_SWITCHES.map(n => {
    const item = el("li", { textContent: byName.get(n).label[lang] });
    heatPills.set(n, item);
    return item;
  }));
  heatBars = new Map();
  $("heat-flaps").replaceChildren(...HEAT_FLAPS.map(n => {
    const value = el("b"), bar = el("i");
    heatBars.set(n, { value, bar });
    return el("li", {}, el("span", { textContent: byName.get(n).label[lang] }), el("div", { className: "meter" }, bar), value);
  }));
}

function drawHeating() {
  for (const [n, value] of heatCells) value.textContent = show(n);
  for (const [n, item] of heatPills) item.classList.toggle("on", latest.get(n) === 1);
  for (const [n, { value, bar }] of heatBars) {
    value.textContent = `${show(n)} %`;
    bar.style.transform = `scaleX(${(latest.get(n) ?? 0) / 100})`;
  }
  unitNote($("heat-note"), ["5B"]);
  heatCharts.draw();
}

// what the last reading of the whole car found in the unit; live values do not include faults
function drawHeatFaults() {
  const unit = report?.engineOnly ? null : report?.modules.find(m => m.addr === "5B" && m.state === "ok");
  $("heat-fault-note").textContent = unit ? T.heatFaultsFrom(new Date(report.time).toLocaleString(locale(), { dateStyle: "medium", timeStyle: "short" }), unit.faults.length) : T.heatNoScan;
  $("heat-faults").replaceChildren(...(unit?.faults ?? []).map(faultItem));
}

// ---- Faults

// Engine faults and the scan of the whole car are shown in the same form:
// { time, modules: [{ name, state, variant, faults, error }] }
let report = null, reportError = "", busy = "";

const picked = new Set(); // addresses of the units ticked for clearing
const ENGINE = { cs: "Motor", en: "Engine" };

async function readFaults(kind) {
  if (busy) return;
  busy = kind;
  reportError = "";
  picked.clear();
  drawFaults();
  try {
    const r = await (await api("POST", kind)).json();
    report = kind === "scan" ? r : {
      engineOnly: true, time: new Date(), modules: [{
        name: ENGINE, state: "ok",
        faults: r.faults.map(f => ({ ...f, notes: f.causes, present: null, count: 0, conditions: [] })),
      }],
    };
  } catch (e) {
    report = null;
    reportError = status?.state === "connected" ? T.errors[e.message] ?? e.message : T.notConnected;
  }
  busy = "";
  drawFaults();
  loadScans();
}

const clearable = () => report && !report.engineOnly
  ? report.modules.filter(m => m.state === "ok" && m.faults.length && defs.clearable[m.addr] === m.variant) : [];
// nothing ticked means every unit that can be cleared
const toClear = () => picked.size ? clearable().filter(m => picked.has(m.addr)) : clearable();

function drawClear() {
  $("clear-row").hidden = !!busy || status?.supported === false || !clearable().length;
  $("clear").textContent = picked.size ? T.clearPicked(picked.size) : T.clearAll;
  $("clear").disabled = status?.state !== "connected";
}

function askClear() {
  const units = toClear();
  if (busy || !units.length) return;
  $("clear-title").textContent = picked.size ? T.clearAskPicked : T.clearAskAll;
  $("clear-units").replaceChildren(...units.map(m => el("li", { textContent: `${m.name[lang]}: ${T.faultCount(m.faults.length)}` })));
  $("clear-text").textContent = T.clearText;
  const dialog = $("clear-dialog");
  dialog.returnValue = "no";
  // exactly the units listed in the dialog are sent
  dialog.onclose = () => { if (dialog.returnValue === "yes") clearFaults(units.map(m => m.addr)); };
  dialog.showModal();
}

async function clearFaults(units) {
  busy = "clear";
  reportError = "";
  drawFaults();
  try {
    report = await (await api("POST", "clear", { units })).json();
    picked.clear();
  } catch (e) {
    reportError = T.errors[e.message] ?? e.message;
  }
  busy = "";
  drawFaults();
  loadScans();
}

function clearedItem(c) {
  const after = report.modules.find(m => m.addr === c.addr);
  const text = c.error ? `${T.clearFailed} (${T.errors[c.error] ?? c.error})`
    : after?.state !== "ok" ? T.clearUnknown : after.faults.length ? T.clearBack(after.faults.length) : T.clearDone;
  return el("li", {}, el("b", { textContent: c.name[lang] }), " ", text);
}

function unitTitle(m) {
  if (report.engineOnly) return "";
  if (defs.clearable[m.addr] !== m.variant) {
    return el("h3", { textContent: m.name[lang] }, el("small", { textContent: m.addr === "A4" ? T.noClearAirbag : defs.clearable[m.addr] ? T.noClearVersion : T.noClear }));
  }
  const box = el("input", { type: "checkbox", checked: picked.has(m.addr) });
  box.onchange = () => { picked[box.checked ? "add" : "delete"](m.addr); drawClear(); };
  return el("h3", {}, el("label", {}, box, m.name[lang]));
}

const conditionText = set => set.map(c =>
  `${c.label[lang]} ${c.value.toLocaleString(locale(), { maximumFractionDigits: c.unit.en === "V" ? 1 : 0 })} ${c.unit[lang]}`.trim()).join(", ");

function faultItem(f) {
  const title = el("h4", { textContent: f.label[lang] });
  if (f.present != null) title.append(" ", el("span", { className: f.present ? "now" : "past", textContent: f.present ? T.present : T.stored }));
  const german = [f.label, ...f.notes];
  return el("li", {}, el("span", { className: "code", textContent: f.code }), el("div", {}, title,
    ...f.notes.map(n => el("p", { textContent: n[lang] })),
    ...(f.count > 1 ? [el("p", { className: "detail", textContent: T.seen(f.count) })] : []),
    ...[...new Set(f.conditions.map(conditionText))].slice(0, 3).map(text => el("p", { className: "detail", textContent: `${T.when}: ${text}` })),
    ...(german.some(t => t.de && t.de !== t[lang]) ? [el("small", { lang: "de", textContent: german.map(t => t.de).join(" · ") })] : [])));
}

const errorText = e => e.startsWith("the control unit refused") ? `${T.refused} (${e.split(": ").at(-1)})`
  : lang === "cs" ? T.errors[e] ?? `${T.notRead}: ${e}` : e;

function drawFaults() {
  const modules = report?.modules ?? [];
  const bad = modules.filter(m => m.faults?.length), failed = modules.filter(m => m.state === "failed");
  const count = bad.reduce((n, m) => n + m.faults.length, 0), step = busy === "scan" || busy === "clear" ? status?.scan : null;
  drawClear();
  $("scan").disabled = !!busy;
  $("report").hidden = !!busy || !report || !!report.engineOnly;
  $("fault-load").disabled = !!busy || status?.supported === false;
  $("fault-title").textContent = busy === "clear" ? T.clearing : busy ? T.reading : reportError ? (report ? T.clearProblem : T.faultFail) : !report ? T.faultsIdle
    : count ? T.faultCount(count) : T.noFaults;
  const when = report && new Date(report.time);
  $("fault-note").textContent = step ? (step.phase === "clear" ? `${T.phase.clear}: ${step.name[lang]}` : (T.phase[step.phase] ? `${T.phase[step.phase]}: ` : "") + T.scanStep(step.name[lang], step.done + 1, step.total)) : busy ? "" : reportError
    || (report ? (report.engineOnly ? T.engineOnly : "") + T.readAt(when.toLocaleString(locale(),
      when.toDateString() === new Date().toDateString() ? { timeStyle: "short" } : { dateStyle: "medium", timeStyle: "short" })) : T.scanHint);
  $("scan-meter").hidden = busy !== "scan" && busy !== "clear";
  $("scan-meter").firstElementChild.style.transform = `scaleX(${step ? step.done / step.total : 0})`;
  if (busy) return; // the old list stays until the new one arrives
  const line = (title, list) => list.length ? [el("div", { className: "units" }, el("h3", { textContent: title }),
    el("p", { textContent: list.map(m => m.name[lang]).join(", ") }))] : [];
  $("fault-list").replaceChildren(
    ...(report?.cleared?.length ? [el("section", {}, el("h3", { textContent: T.clearResult }),
      el("ul", { className: "plain" }, ...report.cleared.map(clearedItem)))] : []),
    ...bad.map(m => el("section", {}, unitTitle(m), el("ul", {}, ...m.faults.map(faultItem)))),
    ...(failed.length ? [el("section", {}, el("h3", { textContent: T.failedUnits }), el("ul", { className: "plain" },
      ...failed.map(m => el("li", {}, el("b", { textContent: m.name[lang] }), " ", errorText(m.error)))))] : []),
    ...(report && !report.engineOnly ? [
      ...line(T.cleanUnits, modules.filter(m => m.state === "ok" && !m.faults.length)),
      ...line(T.silentUnits, modules.filter(m => m.state === "silent"))] : []));
}

// ---- Report of the newest scan, with the changes shown in the comparison below

async function saveReport() {
  const page = window.open("", "_blank"); // opened right away, browsers block it after a wait
  const old = $("cmp-old").value, latest = $("cmp-new").value === $("cmp-new").dataset.newest;
  const against = !$("compare").hidden && latest && old !== $("cmp-new").value ? old : undefined;
  try {
    const { name } = await (await api("POST", "report", { lang, against })).json();
    if (page) page.location = `/api/reports/${encodeURIComponent(name)}`;
    else location.href = `/api/reports/${encodeURIComponent(name)}`;
  } catch (e) {
    page?.close();
    alert(`${T.failed}: ${e.message}`);
  }
}

// ---- Comparison of two scans

let compared = null;

async function loadScans() {
  const list = await (await api("GET", "scans")).json().catch(() => []);
  $("compare").hidden = list.length < 2;
  if (list.length < 2) return;
  // a new reading is compared with the one before it
  const newest = $("cmp-new").dataset.newest === list[0].name;
  const keep = [$("cmp-old").value, $("cmp-new").value];
  [$("cmp-old"), $("cmp-new")].forEach((select, i) => {
    select.replaceChildren(...list.map(s => el("option", {
      value: s.name,
      textContent: `${new Date(s.time).toLocaleString(locale(), { dateStyle: "medium", timeStyle: "medium" })}, ${T.faultCount(s.faults)}${s.cleared ? `, ${T.cmpCleared}` : ""}`,
    })));
    select.value = newest && list.some(s => s.name === keep[i]) ? keep[i] : list[1 - i].name;
  });
  $("cmp-new").dataset.newest = list[0].name;
  await loadCompare();
}

async function loadCompare() {
  const a = $("cmp-old").value, b = $("cmp-new").value;
  compared = a === b ? null : await (await api("GET", `scans/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`)).json();
  drawCompare();
}

function drawCompare() {
  const units = compared?.units ?? [], total = kind => units.reduce((n, u) => n + u[kind].length, 0);
  const sum = ["new", "gone", "stayed"].map(total), unread = units.filter(u => !u.readable);
  $("cmp-note").textContent = !compared ? T.cmpSame : sum.some(Boolean) || unread.length ? T.cmpSum(...sum) : T.cmpNothing;
  const item = (f, className, tag, detail) => el("li", {}, el("span", { className: "code", textContent: f.code }), el("div", {},
    el("h4", { textContent: f.label[lang] }, " ", el("span", { className, textContent: tag })),
    ...(detail ? [el("p", { className: "detail", textContent: detail })] : [])));
  const seen = f => f.count > 1 ? T.seen(f.count) : "";
  $("cmp-list").replaceChildren(
    ...units.filter(u => u.new.length + u.gone.length + u.stayed.length).map(u => el("section", {}, el("h3", { textContent: u.name[lang] }), el("ul", {},
      ...u.new.map(f => item(f, "now", T.cmpFresh, seen(f))),
      ...u.gone.map(f => item(f, "gone", T.cmpGone, seen(f))),
      ...u.stayed.map(f => item(f, "past", T.cmpStayed, f.before || f.count ? T.cmpCount(f.before, f.count) : ""))))),
    ...(unread.length ? [el("div", { className: "units" }, el("h3", { textContent: T.cmpUnread }),
      el("p", { textContent: unread.map(u => u.name[lang]).join(", ") }))] : []));
}

// ---- Component test

const testRows = new Map();

function buildTests() {
  testRows.clear();
  const item = c => {
    const run = el("button", { type: "button" }), yes = el("button", { type: "button", textContent: T.testYes }), no = el("button", { type: "button", textContent: T.testNo });
    const send = (method, path, body) => api(method, path, body).then(async r => { status = await r.json(); drawTests(); })
      .catch(e => alert(`${T.failed}: ${T.errors[e.message] ?? e.message}`));
    run.onclick = () => status?.test?.running ? send("DELETE", "test") : send("POST", "test", { key: c.key });
    yes.onclick = () => send("POST", "test/result", { key: c.key, works: true });
    no.onclick = () => send("POST", "test/result", { key: c.key, works: false });
    const text = el("p", {});
    testRows.set(c.key, { c, run, yes, no, text });
    return el("li", {}, el("div", {}, el("b", { textContent: c.label[lang] }), text), run, yes, no);
  };
  $("test-list").replaceChildren(...Object.entries(T.testUnits).flatMap(([addr, name]) => [el("h3", { textContent: name }),
    el("ul", {}, ...defs.components.filter(c => c.addr === addr).map(item))]));
  drawTests();
}

function drawTests(down = false) {
  const test = status?.test, results = status?.results ?? {}, all = [...testRows.values()];
  const ready = !down && status?.state === "connected" && status.supported !== false && !status.scan;
  for (const { c, run, yes, no, text } of all) {
    const on = !!test?.running && test.key === c.key, step = on && test.step;
    // the note on top of the page may be out of sight
    const error = !on && test?.key === c.key && test.error;
    text.textContent = step ? `${step[lang]} (${step.at})` : error ? `${T.testFailed}: ${T.errors[error] ?? error}` : c.expect[lang];
    text.className = step ? "step" : error ? "bad" : "";
    run.textContent = on ? T.testStop : T.testStart;
    run.className = on ? "danger" : "";
    run.disabled = !ready || (test?.running && !on);
    yes.hidden = no.hidden = on || (!(c.key in results) && !(test?.key === c.key && !test.error));
    yes.setAttribute("aria-pressed", results[c.key] === true);
    no.setAttribute("aria-pressed", results[c.key] === false);
  }
  const values = Object.values(results), note = $("test-note");
  note.classList.toggle("bad", !!test?.error);
  note.textContent = test?.running ? T.testRuns(testRows.get(test.key).c.label[lang])
    : test?.error ? `${T.testFailed} (${testRows.get(test.key).c.label[lang]}): ${T.errors[test.error] ?? test.error}`
      : values.length ? T.testDone(values.length, all.length, values.filter(v => !v).length) : "";
}

// ---- All values

let valueCells = new Map();

function buildValues() {
  $("search").placeholder = T.search;
  $("search").setAttribute("aria-label", T.search);
  const q = $("search").value.trim().toLowerCase();
  valueCells = new Map();
  const items = defs.measurements
    .filter(m => !q || [m.name, ...Object.values(m.label)].some(s => s.toLowerCase().includes(q)))
    .sort((a, b) => a.label[lang].localeCompare(b.label[lang], locale()));
  $("value-list").replaceChildren(...items.map(m => {
    const box = el("input", { type: "checkbox", checked: selected.includes(m.name) }), value = el("b");
    valueCells.set(m.name, value);
    box.onchange = () => setSelected(box.checked ? [...selected, m.name] : selected.filter(n => n !== m.name));
    return el("li", {}, el("label", { title: m.name }, box, el("span", { textContent: m.label[lang] }), value));
  }));
  drawValues();
}

function drawValues() {
  for (const [n, value] of valueCells) {
    value.textContent = selected.includes(n) ? `${show(n)} ${byName.get(n).unit[lang]}` : "";
  }
}

function setSelected(names) {
  selected = names;
  store.set("selected", names);
  for (const n of [...samples.keys()]) if (!polled().includes(n)) { latest.delete(n); samples.delete(n); }
  sendPolled();
  buildEngine();
  drawValues();
}

// ---- Recordings

const recCharts = new ChartGroup($("rec-charts"));
let recording = null;

function recordingName(file) {
  const [date, time] = file.replace(".csv", "").split("_");
  const when = new Date(`${date}T${time?.replaceAll("-", ":")}`);
  return isNaN(when) ? file : when.toLocaleString(locale(), { dateStyle: "medium", timeStyle: "short" });
}

async function loadRecordings() {
  const list = await (await api("GET", "recordings")).json();
  $("rec-note").textContent = list.length ? T.recPick : T.recNone;
  $("rec-list").replaceChildren(...list.map(f => {
    const open = el("button", { type: "button", textContent: recordingName(f.name), onclick: () => openRecording(f.name) });
    if (recording?.name === f.name) open.setAttribute("aria-current", "true");
    return el("li", {}, open, el("a", {
      href: `/api/recordings/${encodeURIComponent(f.name)}`, textContent: T.csv, download: f.name,
    }));
  }));
}

async function openRecording(name) {
  const text = await (await api("GET", `recordings/${encodeURIComponent(name)}`)).text();
  const rows = text.replace(/^\uFEFF/, "").trim().split(/\r?\n/).map(r => r.split(";"));
  const number = s => s ? Number(s.replace(",", ".")) : null;
  const body = rows.slice(1).map(r => r.map(number));
  const columns = rows[0].slice(1).map((head, i) => {
    const m = head.match(/^(.*) \[(.*)\]$/);
    return { title: m ? m[1] : head, unit: m ? m[2] : "", on: i < 4, points: body.map(r => [r[0], r[i + 1]]) };
  });
  recording = { name, columns, end: Math.max(1, body.at(-1)?.[0] ?? 1) };
  loadRecordings();
  drawRecording();
}

function drawRecording() {
  recCharts.clear();
  const columns = recording?.columns ?? [];
  $("rec-columns").replaceChildren(...columns.map(c => {
    const b = el("button", { type: "button", textContent: c.title, onclick: () => { c.on = !c.on; drawRecording(); } });
    b.setAttribute("aria-pressed", c.on);
    return b;
  }));
  for (const c of columns.filter(c => c.on)) {
    recCharts.add({
      title: c.title, unit: c.unit, locale: locale(), format: v => format(v, c.unit),
      series: [{ points: () => c.points }],
      window: () => [0, recording.end],
      timeLabel: minutes,
    });
  }
}

// ---- Frame: tabs, language, connection

const DRAW = { health: refreshHealth, chassis: drawChassis, heating: drawHeating, components: drawTests, engine: drawEngine, cylinders: drawCylinders, values: drawValues, faults: () => { if (busy === "scan" || busy === "clear") drawFaults(); else drawClear(); } };
let tab = location.hash.slice(1);
if (!TEXT.cs.tabs[tab]) tab = "engine";

function openTab(name) {
  const before = polled();
  tab = name;
  if (polled() !== before) sendPolled();
  history.replaceState(null, "", `#${name}`);
  for (const s of document.querySelectorAll("main > section")) s.hidden = s.id !== name;
  for (const b of $("tabs").children) {
    if (b.dataset.tab === name) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  }
  DRAW[name]?.();
  if (name === "recordings") loadRecordings();
  if (name === "faults") loadScans();
  if (name === "health") loadHealthSources();
  if (name === "drive") loadDriveSources();
  if (name === "heating") drawHeatFaults();
}

function drawStatus(down = false) {
  const on = !down && status?.state === "connected", live = on && status.supported;
  const error = status?.error ? ` (${T.errors[status.error] ?? status.error})` : "";
  $("link").classList.toggle("on", on);
  $("link").lastElementChild.textContent = down ? T.appDown
    : on ? T.connected + (live ? `, ${format(status.rate)} ${T.perSec}` : "") : T.connecting + error;
  $("sim").hidden = !status?.simulated;
  $("help").hidden = live || !status;
  $("help").textContent = on ? T.unsupported : T.helpFor[status?.error] ?? T.help;
  $("cyl-test").textContent = status?.cylinder_test ? T.cylStop : T.cylStart;
  $("cyl-test").disabled = $("fault-load").disabled = !live;
  const r = status?.recording;
  $("rec").classList.toggle("on", !!r);
  $("rec").textContent = r ? `${T.stop} (${r.rows})` : T.rec;
  $("rec").disabled = down || (!r && !live);
}

function setLanguage() {
  T = TEXT[lang];
  document.documentElement.lang = lang;
  for (const e of document.querySelectorAll("[data-t]")) e.textContent = T[e.dataset.t];
  $("lang").textContent = lang === "cs" ? "English" : "Česky";
  $("tabs").replaceChildren(...Object.entries(T.tabs).map(([key, name]) => {
    const b = el("button", { type: "button", textContent: name, onclick: () => openTab(key) });
    b.dataset.tab = key;
    return b;
  }));
  $("rec-folder").textContent = T.recFolder(defs.recordings);
  buildEngine();
  buildChassis();
  buildHeating();
  buildValues();
  buildTests();
  drawFaults();
  drawRecording();
  drawStatus();
  openTab(tab);
}

$("lang").onclick = () => { lang = lang === "cs" ? "en" : "cs"; store.set("language", { lang, system: defs.language }); setLanguage(); };
$("rec").onclick = async () => {
  try {
    if (status.recording) {
      await api("DELETE", "recording");
      if (tab === "recordings") loadRecordings();
      if (tab === "health") loadHealthSources();
      if (tab === "drive") loadDriveSources();
    } else {
      await api("POST", "recording", { lang });
    }
  } catch (e) { alert(`${T.failed}: ${e.message}`); }
};
$("health-source").onchange = loadHealth;
$("drive-source").onchange = loadDrive;
$("cyl-test").onclick = async () => {
  const on = !status.cylinder_test;
  try {
    // the corrections have to be among the values being read
    if (on && !defs.cylinders.every(n => selected.includes(n))) setSelected([...new Set([...selected, ...defs.cylinders])]);
    for (const n of defs.cylinders) latest.delete(n);
    status = await (await api("POST", "cylinder-test", { on })).json();
    drawStatus();
    drawCylinders();
  } catch (e) { alert(`${T.failed}: ${T.errors[e.message] ?? e.message}`); }
};
$("scan").onclick = () => readFaults("scan");
$("clear").onclick = askClear;
$("report").onclick = saveReport;
$("cmp-old").onchange = $("cmp-new").onchange = loadCompare;
$("fault-load").onclick = () => readFaults("faults");
$("search").oninput = buildValues;
$("defaults").onclick = () => { setSelected([...defs.defaults]); buildValues(); };

try { report = await (await api("GET", "scan")).json(); } catch { /* no scan saved yet */ }
setLanguage();

const events = new EventSource("/api/events");
let fresh = true;
events.onopen = () => {
  fresh = true; // the server replays its history on every new connection
  sendPolled();
};
events.onerror = () => { latest.clear(); drawStatus(true); DRAW[tab]?.(); drawTests(true); };
events.onmessage = e => {
  const msg = JSON.parse(e.data), before = status?.state;
  status = msg.status;
  if (fresh) { samples.clear(); fresh = false; }
  const wanted = new Set(polled());
  for (const { t, v } of msg.samples) {
    lastTime = t;
    for (const n in v) {
      if (!wanted.has(n)) continue;
      if (!samples.has(n)) samples.set(n, []);
      const list = samples.get(n);
      list.push([t, v[n]]);
      if (list.length > 2000) list.splice(0, 1000);
      latest.set(n, v[n]);
    }
  }
  if (status.state !== "connected") {
    latest.clear();
  }
  drawStatus();
  DRAW[tab]?.();
};
