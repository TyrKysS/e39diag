// Time chart in plain SVG: one unit, one or two lines.
// Charts in a group share the cursor; the caption shows the value under it.
const NS = "http://www.w3.org/2000/svg";
const LEFT = 48, RIGHT = 8, TOP = 10, BOTTOM = 22;
const MAX_GAP = 5; // seconds without data before the line breaks

const svg = (tag, attrs, text) => {
  const e = document.createElementNS(NS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (text != null) e.textContent = text;
  return e;
};

const niceStep = span => {
  const raw = span / 4, p = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 5, 10].map(k => k * p).find(s => s >= raw);
};

function valueAt(points, t) {
  if (!points.length) return null;
  if (t == null) return points.at(-1)[1];
  let a = 0, b = points.length - 1;
  while (a < b) {
    const m = (a + b) >> 1;
    if (points[m][0] < t) a = m + 1; else b = m;
  }
  if (a && t - points[a - 1][0] < points[a][0] - t) a--;
  return Math.abs(points[a][0] - t) < MAX_GAP ? points[a][1] : null;
}

export class ChartGroup {
  constructor(parent) {
    this.parent = parent;
    this.charts = [];
    this.cursor = null;
    this.resize = new ResizeObserver(() => this.draw());
  }
  clear() {
    this.resize.disconnect();
    this.charts = [];
    this.cursor = null;
    this.parent.replaceChildren();
  }
  draw() { for (const c of this.charts) c.draw(); }
  // title, unit; series: [{label, target, points: () => [[t, v]]}]; range: suggested [min, max];
  // window: () => [t0, t1]; timeLabel(t, t1); format(value); locale
  add(options) { this.charts.push(new TimeChart(this, options)); }
}

class TimeChart {
  constructor(group, options) {
    Object.assign(this, options, { group });
    const figure = document.createElement("figure"), caption = document.createElement("figcaption");
    const title = document.createElement("strong");
    title.textContent = this.title;
    caption.append(title);
    this.keys = this.series.map(s => {
      const key = document.createElement("span"), value = document.createElement("b");
      key.className = "key";
      if (s.label) {
        const mark = document.createElement("i");
        mark.className = s.target ? "target" : "";
        key.append(mark, `${s.label} `);
      }
      key.append(value, ` ${this.unit}`);
      caption.append(key);
      return value;
    });
    this.svg = svg("svg", { role: "img", "aria-label": this.title });
    figure.append(caption, this.svg);
    group.parent.append(figure);
    this.svg.addEventListener("pointermove", e => {
      const x = e.clientX - this.svg.getBoundingClientRect().left;
      const [t0, t1] = this.window(), width = this.svg.clientWidth - LEFT - RIGHT;
      group.cursor = t0 + Math.min(1, Math.max(0, (x - LEFT) / width)) * (t1 - t0);
      group.draw();
    });
    this.svg.addEventListener("pointerleave", () => { group.cursor = null; group.draw(); });
    group.resize.observe(this.svg);
  }

  draw() {
    const width = this.svg.clientWidth, height = this.svg.clientHeight;
    if (!width) return; // tab is hidden
    const right = width - RIGHT, bottom = height - BOTTOM, [t0, t1] = this.window();
    const data = this.series.map(s => s.points());

    let [lo, hi] = this.range ?? [Infinity, -Infinity];
    for (const points of data) {
      for (const [t, v] of points) {
        if (v != null && t >= t0 && t <= t1) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
      }
    }
    if (!(hi > lo)) {
      const mid = Number.isFinite(lo) ? lo : 0;
      lo = mid - 1; hi = mid + 1;
    }
    const step = niceStep(hi - lo);
    lo = Math.floor(lo / step) * step;
    hi = Math.ceil(hi / step) * step;
    const x = t => LEFT + (t - t0) / (t1 - t0) * (right - LEFT);
    const y = v => bottom - (v - lo) / (hi - lo) * (bottom - TOP);

    const out = [];
    for (let i = 0; i <= Math.round((hi - lo) / step); i++) {
      const v = lo + i * step;
      out.push(
        svg("line", { class: i ? "grid" : "axis", x1: LEFT, x2: right, y1: y(v), y2: y(v) }),
        svg("text", { x: LEFT - 8, y: y(v) + 4, "text-anchor": "end" },
          v.toLocaleString(this.locale, { maximumFractionDigits: 3 })));
    }
    for (let i = 0; i <= 4; i++) {
      const t = t0 + (t1 - t0) * i / 4, anchor = i === 0 ? "start" : i === 4 ? "end" : "middle";
      out.push(svg("text", { x: x(t), y: height - 5, "text-anchor": anchor }, this.timeLabel(t, t1)));
    }
    data.forEach((points, i) => {
      let d = "", last = null;
      for (const [t, v] of points) {
        if (t < t0 || t > t1) continue;
        if (v == null) { last = null; continue; }
        d += `${last != null && t - last < MAX_GAP ? "L" : "M"}${x(t).toFixed(1)} ${y(v).toFixed(1)}`;
        last = t;
      }
      out.push(svg("path", { class: this.series[i].target ? "line target" : "line", d }));
    });
    const c = this.group.cursor;
    if (c != null && c >= t0 && c <= t1) {
      out.push(svg("line", { class: "cursor", x1: x(c), x2: x(c), y1: TOP, y2: bottom }));
    }
    this.svg.replaceChildren(...out);
    data.forEach((points, i) => { this.keys[i].textContent = this.format(valueAt(points, c)); });
  }
}
