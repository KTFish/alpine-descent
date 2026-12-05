// tiny hand-drawn helper on top of rough.js (svg)
const NS = 'http://www.w3.org/2000/svg';
const INK = '#1e1e1e', RED = '#e03131', BLUE = '#1971c2';
let SVG, RC;
function init(id) { SVG = document.getElementById(id); RC = rough.svg(SVG); }
function add(n) { SVG.appendChild(n); return n; }
function box(x, y, w, h, o = {}) {
  add(RC.rectangle(x, y, w, h, Object.assign({ roughness: 1.1, bowing: 1, stroke: INK, strokeWidth: 2.2,
    fill: o.fill, fillStyle: o.fillStyle || (o.fill ? 'solid' : undefined), hachureGap: 9, fillWeight: 1.6,
    seed: o.seed || 3 }, o.rough || {})));
}
function text(x, y, lines, o = {}) {
  const t = document.createElementNS(NS, 'text');
  t.setAttribute('x', x); t.setAttribute('y', y);
  t.setAttribute('text-anchor', o.anchor || 'middle');
  t.setAttribute('font-family', o.font || "'Architects Daughter', cursive");
  t.setAttribute('font-size', o.size || 24);
  t.setAttribute('fill', o.color || INK);
  if (o.weight) t.setAttribute('font-weight', o.weight);
  const lh = o.lh || (o.size || 24) * 1.25;
  [].concat(lines).forEach((l, i) => {
    const s = document.createElementNS(NS, 'tspan');
    s.setAttribute('x', x); s.setAttribute('dy', i === 0 ? 0 : lh); s.textContent = l; t.appendChild(s);
  });
  return add(t);
}
function title(x, y, s, o = {}) { return text(x, y, s, Object.assign({ font: "'Kalam', cursive", size: 40, color: RED, anchor: 'start', weight: 700 }, o)); }
function head(x, y, s, o = {}) { return text(x, y, s, Object.assign({ font: "'Kalam', cursive", size: 30, color: RED, weight: 700 }, o)); }
function arrowHead(x2, y2, ang, color, size = 16) {
  const a1 = ang + Math.PI * 0.82, a2 = ang - Math.PI * 0.82;
  add(RC.linearPath([[x2 + size * Math.cos(a1), y2 + size * Math.sin(a1)], [x2, y2], [x2 + size * Math.cos(a2), y2 + size * Math.sin(a2)]],
    { stroke: color, strokeWidth: 2.6, roughness: 0.6 }));
}
function arrow(x1, y1, x2, y2, o = {}) {
  const color = o.color || INK;
  add(RC.line(x1, y1, x2, y2, { stroke: color, strokeWidth: 2.6, roughness: 0.7, strokeLineDash: o.dash, seed: 5 }));
  arrowHead(x2, y2, Math.atan2(y2 - y1, x2 - x1), color);
}
function curve(x1, y1, cx, cy, x2, y2, o = {}) {  // quadratic, dashed by default
  const color = o.color || BLUE;
  add(RC.path(`M ${x1} ${y1} Q ${cx} ${cy} ${x2} ${y2}`, { stroke: color, strokeWidth: 2.6, roughness: 0.6,
    strokeLineDash: o.dash === undefined ? [10, 9] : o.dash, seed: 7 }));
  if (o.head !== false) arrowHead(x2, y2, Math.atan2(y2 - cy, x2 - cx), color);
}
function done() { document.fonts.ready.then(() => { document.body.dataset.ready = '1'; }); }
