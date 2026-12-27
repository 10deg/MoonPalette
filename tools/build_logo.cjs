// node tools/build_logo.cjs ../Moon/src/moonlib/data/moon_outlines.geojson
// Only the coastline geometry is generated. Edit colours and layers in moonpalette/web/logo.svg.
const fs = require('node:fs');
const path = require('node:path');

const logo = path.resolve(__dirname, '../moonpalette/web/logo.svg');
const output = path.resolve(__dirname, '../results/branding');
const source = process.argv[2];
if (!source) throw Error('Expected the path to Tsukikage moon_outlines.geojson');

// Tsukikage feature_index and paintPhaseMaria, with zero libration and an
// orthographic camera. Keep the existing logo's 496-unit disc and north up.
function project(pair) {
  const [lon, lat] = pair.map((angle) => (Number(angle.toFixed(2)) * Math.PI) / 180);
  if (Math.cos(lon) * Math.cos(lat) <= 0) return null;
  return [512 + 496 * Math.cos(lat) * Math.sin(lon), 512 - 496 * Math.sin(lat)];
}

const rings = new Map();
for (const { properties, geometry } of JSON.parse(fs.readFileSync(source, 'utf8')).features) {
  const { name, label } = properties;
  if (!/^(Mare|Oceanus) [A-Za-z]+$/.test(name) || !label || label.bbox_only) continue;
  if (geometry.type !== 'Polygon' || !geometry.coordinates[0]?.length) continue;
  const id = name.replaceAll(' ', '-');
  const points = geometry.coordinates[0].map(project);
  if (!rings.has(id) && points.some(Boolean)) rings.set(id, points);
}

// A hidden arc must start a new subpath, never a chord across the visible disc.
function outline([id, points]) {
  const d = points.map((point, i) => {
    if (!point) return '';
    return (points[i - 1] ? 'L' : 'M') + point.map((v) => v.toFixed(3)).join(' ');
  });
  return `    <path id="${id}" d="${d.join('')}"/>`;
}

// Resample by arc length so dense coastlines get no extra weight. Joining at
// midpoints gives tangent-continuous quadratic curves, including at the seam.
function smooth(points, count) {
  const lengths = [0];
  for (let i = 1; i < points.length; i++) {
    const [x, y] = points[i];
    const [u, v] = points[i - 1];
    lengths.push(lengths[i - 1] + Math.hypot(x - u, y - v));
  }
  const length = lengths.at(-1);
  if (!(length > 0) || count < 3) throw Error('A filled region needs a nondegenerate ring');
  const controls = [];
  let j = 1;
  for (let i = 0; i < count; i++) {
    const distance = (i * length) / count;
    while (lengths[j] <= distance) j++;
    const t = (distance - lengths[j - 1]) / (lengths[j] - lengths[j - 1]);
    controls.push(points[j - 1].map((v, k) => v + t * (points[j][k] - v)));
  }
  const xy = (p) => p.map((v) => Math.round(v * 10) / 10).join(' ');
  const mid = (i) => xy(controls[i].map((v, k) => (v + controls[(i + 1) % count][k]) / 2));
  const segments = controls.map((p, i) => xy(p) + ' ' + mid(i));
  return 'M' + mid(count - 1) + 'Q' + segments.join(' ') + 'Z';
}

const template = fs.readFileSync(logo, 'utf8');
const region = /(<path id="([^"]+)" [^>]*data-samples="(\d+)" d=")[^"]*/g;
let filled = 0;
const svg = template.replace(region, (_, start, id, count) => {
  const points = rings.get(id);
  if (!points?.every(Boolean) || points[0].some((v, i) => v !== points.at(-1)[i])) {
    throw Error(`Missing or incomplete coastline for ${id}`);
  }
  filled++;
  return start + smooth(points, Number(count));
});
const expected = template.match(/<path id="(?:Mare|Oceanus)-/g) || [];
if (!filled || filled !== expected.length || svg.includes('NaN')) {
  throw Error('Check the named coastline paths in logo.svg');
}

const reference = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">
  <title>Tsukikage · 月海轮廓</title>
  <desc>IAU / USGS Planetary Nomenclature. Orthographic, north up, zero libration.</desc>
  <style>
    #overlay:target { fill: none }
    #overlay:target + g { stroke: white; stroke-width: 3 }
  </style>
  <circle id="overlay" cx="512" cy="512" r="496" fill="#e7e7e7"/>
  <g fill="none" stroke="#74747a" stroke-linecap="round" stroke-linejoin="round" stroke-width="4">
${Array.from(rings, outline).join('\n')}
  </g>
</svg>
`;
fs.mkdirSync(output, { recursive: true });
fs.writeFileSync(path.join(output, 'maria.svg'), reference);
fs.writeFileSync(path.join(output, 'master.svg'), svg);
if (svg !== template) fs.writeFileSync(logo, svg);
console.log(`${rings.size} visible outlines, ${filled} filled regions`);
