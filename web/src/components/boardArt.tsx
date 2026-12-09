/* Built-in covers and profile pictures for client boards, drawn as SVG here (no image files, nothing to license).
   A board stores only the name: cover "builtin:<id>", icon "builtin:mo:<n>" | "builtin:em:<name>" | "builtin:sh:<n>".
   The same drawings are in docs/design/donna-client-board-designs.html, where they were chosen. */
import { useMemo } from "react";

let uid = 0;
/* ------------------------------------------------------------------ covers, 1600 × 500 */
const W = 1600, H = 500;
function rng(seed: number) { return () => { seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
const lg = (id: string, stops: [number, string][], x2 = 0, y2 = 1) => `<linearGradient id="${id}" x1="0" y1="0" x2="${x2}" y2="${y2}">${stops.map(([o, c]) => `<stop offset="${o}" stop-color="${c}"/>`).join("")}</linearGradient>`;
const blur = (id: string, sd: number) => `<filter id="${id}" x="-40%" y="-100%" width="180%" height="300%"><feGaussianBlur stdDeviation="${sd}"/></filter>`;
const fill = (id: string) => `<rect width="${W}" height="${H}" fill="url(#${id})"/>`;
const stars = (r: () => number, n: number, h = H) => { let s = ""; for (let i = 0; i < n; i++) s += `<circle cx="${(r() * W) | 0}" cy="${(r() * h) | 0}" r="${(r() * 1.6 + .4).toFixed(1)}" fill="#fff" opacity="${(r() * .85 + .05).toFixed(2)}"/>`; return s; };
function wave(base: number, amp: number, len: number, ph: number, amp2 = 0, len2 = 1) { let d = `M0 ${H}L0 ${base}`; for (let x = 0; x <= W; x += 20) d += `L${x} ${(base + Math.sin(x / len + ph) * amp + Math.sin(x / len2 + ph * 1.7) * amp2).toFixed(1)}`; return d + `L${W} ${H}Z`; }
function ridge(r: () => number, base: number, amp: number, step: number) { let d = `M0 ${H}L0 ${base}`, y = 0; for (let x = 0; x <= W + step; x += step) { y = y * .55 + (r() - .5) * amp * 2; d += `L${x} ${(base + y).toFixed(1)}`; } return d + `L${W} ${H}Z`; }
function blob(cx: number, cy: number, rx: number, ry: number, p1: number, p2: number, k = .14) { let d = ""; for (let a = 0; a <= 360; a += 5) { const t = a * Math.PI / 180, m = 1 + k * Math.sin(3 * t + p1) + k * .6 * Math.sin(5 * t + p2); d += (a ? "L" : "M") + (cx + Math.cos(t) * rx * m).toFixed(1) + " " + (cy + Math.sin(t) * ry * m).toFixed(1); } return d + "Z"; }

const COVER_ART: [string, string, (u: string) => string][] = [
  ["aurora", "Aurora", (u) => `<defs>${lg(u + "a", [[0, "#0B0720"], [1, "#1B0B3F"]], 1, 1)}${blur(u + "b", 55)}</defs>${fill(u + "a")}
    <g filter="url(#${u}b)" fill="none"><path d="M-100 380C200 180 420 420 760 250S1300 80 1750 260" stroke="#A855F7" stroke-width="110"/><path d="M-100 470C300 330 520 520 900 360S1400 240 1750 380" stroke="#22D3EE" stroke-width="70" opacity=".75"/><path d="M-50 240C260 60 560 260 860 120S1380 -20 1700 120" stroke="#EC4899" stroke-width="80" opacity=".7"/><ellipse cx="1250" cy="440" rx="320" ry="80" fill="#6366F1" opacity=".7"/></g>${stars(rng(7), 70)}`],
  ["dusk", "Dusk ridge", (u) => { const r = rng(4); return `<defs>${lg(u + "a", [[0, "#150B3A"], [.55, "#6D2A8C"], [1, "#F59E6B"]])}${blur(u + "b", 40)}</defs>${fill(u + "a")}${stars(r, 60, 200)}
    <circle cx="1180" cy="300" r="120" fill="#FDBA74" opacity=".55" filter="url(#${u}b)"/><circle cx="1180" cy="300" r="62" fill="#FFE1B3"/>
    <path d="${ridge(r, 310, 60, 70)}" fill="#55278A"/><path d="${ridge(r, 360, 50, 60)}" fill="#391A66"/><path d="${ridge(r, 410, 40, 50)}" fill="#221048"/><path d="${ridge(r, 455, 28, 40)}" fill="#12092B"/>`; }],
  ["grid", "Horizon grid", (u) => { let v = "", h = "", st = ""; for (let x = -2400; x <= 4000; x += 160) v += `M800 300L${x} 500`; for (let i = 1; i <= 9; i++) h += `M0 ${(300 + 200 * Math.pow(i / 9, 2.2)).toFixed(1)}H1600`; for (let i = 0; i < 6; i++) st += `<rect x="600" y="${228 + i * 13}" width="400" height="${(2 + i * 1.4).toFixed(1)}" fill="#1A0C36"/>`;
    return `<defs>${lg(u + "a", [[0, "#07051A"], [1, "#2B1052"]])}${lg(u + "s", [[0, "#FDE68A"], [.55, "#F472B6"], [1, "#A855F7"]])}<clipPath id="${u}c"><rect width="1600" height="300"/></clipPath>${blur(u + "b", 34)}</defs>
    <rect width="1600" height="500" fill="#07051A"/><rect width="1600" height="300" fill="url(#${u}a)"/>${stars(rng(3), 80, 230)}
    <circle cx="800" cy="285" r="190" fill="#F472B6" opacity=".35" filter="url(#${u}b)"/><g clip-path="url(#${u}c)"><circle cx="800" cy="270" r="130" fill="url(#${u}s)"/>${st}</g>
    <path d="M0 300L120 250 200 275 330 215 430 268 520 240 600 300M1000 300l90-55 70 30 120-70 110 60 90-30 120 65" fill="#0D0722" stroke="#A855F7" stroke-width="1.5"/>
    <path d="${v}" stroke="#A855F7" stroke-width="1.2" opacity=".55"/><path d="${h}" stroke="#C084FC" stroke-width="1.2" opacity=".5"/><rect y="298" width="1600" height="3" fill="#E879F9" opacity=".85"/>`; }],
  ["topo", "Contours", (u) => { let d = "", d2 = ""; for (let k = 1; k <= 36; k++) { const p = blob(520 + k * 7, 270 - k * 2, k * 36, k * 27, .6 + k * .04, 2.1 - k * .03, .13); if (k % 4 === 0) d2 += p; else d += p; }
    return `<defs>${lg(u + "a", [[0, "#06201D"], [1, "#11524A"]], 1, 1)}</defs>${fill(u + "a")}<path d="${d}" fill="none" stroke="#5EEAD4" stroke-opacity=".28" stroke-width="1.4"/><path d="${d2}" fill="none" stroke="#99F6E4" stroke-opacity=".5" stroke-width="2"/><circle cx="527" cy="268" r="5" fill="#FDE68A"/>`; }],
  ["waves", "Tide", (u) => { const c = ["#1C74A6", "#176495", "#125483", "#0E4570", "#0A365C", "#072848"]; let g = ""; c.forEach((col, i) => { g += `<path d="${wave(235 + i * 46, 22 - i * 2, 150 + i * 30, i * 1.3, 8, 60 + i * 9)}" fill="${col}"/>`; });
    return `<defs>${lg(u + "a", [[0, "#050E2B"], [1, "#0F4A78"]])}${blur(u + "b", 30)}</defs>${fill(u + "a")}${stars(rng(9), 70, 220)}<circle cx="1290" cy="112" r="90" fill="#BAE6FD" opacity=".35" filter="url(#${u}b)"/><circle cx="1290" cy="112" r="44" fill="#E0F2FE"/>${g}`; }],
  ["city", "Night city", (u) => { const r = rng(11); let back = "", front = "", win = "";
    for (let x = -20; x < W;) { const w = 40 + r() * 70, h = 130 + r() * 170; back += `<rect x="${x | 0}" y="${(H - h) | 0}" width="${w | 0}" height="${(h + 2) | 0}"/>`; x += w + 2; }
    for (let x = -10; x < W;) { const w = 50 + r() * 80, h = 60 + r() * 150, top = H - h; front += `<rect x="${x | 0}" y="${top | 0}" width="${w | 0}" height="${(h + 2) | 0}"/>`;
      for (let wy = top + 12; wy < H - 10; wy += 16) for (let wx = x + 8; wx < x + w - 10; wx += 13) if (r() < .3) win += `<rect x="${wx | 0}" y="${wy | 0}" width="5" height="7" fill="${r() < .8 ? "#FDE68A" : "#F9A8D4"}" opacity="${(.5 + r() * .5).toFixed(2)}"/>`;
      x += w + 3; }
    return `<defs>${lg(u + "a", [[0, "#080B22"], [.6, "#2B1B55"], [1, "#6B2F78"]])}${blur(u + "b", 26)}</defs>${fill(u + "a")}${stars(r, 90, 260)}<circle cx="300" cy="110" r="70" fill="#FDE68A" opacity=".25" filter="url(#${u}b)"/><circle cx="300" cy="110" r="34" fill="#FEF3C7"/><g fill="#1E1A50">${back}</g><g fill="#0C0A20">${front}</g>${win}`; }],
  ["dunes", "Dunes", (u) => { const c = ["#C96A45", "#A44A3E", "#763039", "#4A1E30", "#2A1124"]; let g = ""; c.forEach((col, i) => { g += `<path d="${wave(255 + i * 50, 38 - i * 4, 260 - i * 20, i * 2.1, 10, 90)}" fill="${col}"/>`; });
    return `<defs>${lg(u + "a", [[0, "#2A1533"], [.55, "#A8456B"], [1, "#F6A65C"]])}${blur(u + "b", 36)}</defs>${fill(u + "a")}<circle cx="420" cy="225" r="120" fill="#FED7AA" opacity=".5" filter="url(#${u}b)"/><circle cx="420" cy="225" r="58" fill="#FFE8C2"/>${g}`; }],
  ["paper", "Paper cut", (u) => { const c = ["#0E3445", "#12485A", "#176070", "#1F7B86", "#35999A", "#6BBBAA", "#B2DEC2"]; let g = ""; c.forEach((col, i) => { g += `<path d="${blob(800 + i * 18, 250 + i * 4, 980 - i * 135, 420 - i * 58, i * .9, i * 1.7, .1)}" fill="${col}" filter="url(#${u}s)"/>`; });
    return `<defs><filter id="${u}s" x="-10%" y="-10%" width="120%" height="130%"><feDropShadow dx="0" dy="10" stdDeviation="12" flood-color="#021018" flood-opacity=".55"/></filter></defs><rect width="1600" height="500" fill="#0A2633"/>${g}`; }],
  ["stars", "Constellation", (u) => { const pts = [[220, 330], [330, 250], [450, 290], [540, 180], [660, 210], [1040, 140], [1130, 220], [1260, 190], [1330, 300], [1220, 360]];
    return `<defs><radialGradient id="${u}a" cx=".5" cy=".4" r=".8"><stop offset="0" stop-color="#131A4A"/><stop offset="1" stop-color="#04051A"/></radialGradient>${blur(u + "b", 60)}</defs>${fill(u + "a")}
    <g filter="url(#${u}b)"><ellipse cx="520" cy="240" rx="300" ry="110" fill="#4338CA" opacity=".5"/><ellipse cx="1180" cy="260" rx="280" ry="120" fill="#7E22CE" opacity=".45"/></g>${stars(rng(21), 170)}
    <path d="M220 330L330 250 450 290 540 180 660 210M1040 140L1130 220 1260 190 1330 300 1220 360 1130 220" fill="none" stroke="#C7D2FE" stroke-width="1.3" opacity=".55"/>${pts.map(([x, y]) => `<circle cx="${x}" cy="${y}" r="4" fill="#fff"/><circle cx="${x}" cy="${y}" r="9" fill="#fff" opacity=".12"/>`).join("")}`; }],
  ["blueprint", "Blueprint", (u) => `<defs><pattern id="${u}g" width="25" height="25" patternUnits="userSpaceOnUse"><path d="M25 0H0V25" fill="none" stroke="#BFDBFE" stroke-opacity=".1"/></pattern><pattern id="${u}G" width="100" height="100" patternUnits="userSpaceOnUse"><path d="M100 0H0V100" fill="none" stroke="#BFDBFE" stroke-opacity=".2"/></pattern>${lg(u + "a", [[0, "#143F7E"], [1, "#0A2247"]], 1, 1)}</defs>${fill(u + "a")}${fill(u + "g")}${fill(u + "G")}
    <g fill="none" stroke="#DBEAFE" stroke-width="1.6" opacity=".8"><rect x="1180" y="90" width="170" height="320" rx="22"/><rect x="1194" y="124" width="142" height="238" rx="4"/><path d="M1245 107h40M1208 150h90M1208 172h60"/><circle cx="1265" cy="386" r="10"/>
    <rect x="1208" y="196" width="114" height="60" rx="6"/><rect x="1208" y="270" width="52" height="40" rx="6"/><rect x="1270" y="270" width="52" height="40" rx="6"/>
    <rect x="600" y="120" width="460" height="270" rx="10"/><path d="M600 156h460M776 290h260M776 316h200M776 342h230"/><circle cx="620" cy="138" r="5"/><circle cx="638" cy="138" r="5"/><circle cx="656" cy="138" r="5"/>
    <rect x="624" y="180" width="130" height="186" rx="6"/><rect x="776" y="180" width="260" height="84" rx="6"/><circle cx="300" cy="250" r="120"/><circle cx="300" cy="250" r="70"/>
    <path d="M150 250h300M300 100v300" stroke-dasharray="6 6"/><path d="M180 430h240M180 422v16M420 422v16"/></g>`],
  ["bloom", "Bloom", (u) => { let p = "", q = ""; for (let i = 0; i < 12; i++) { const a = i * Math.PI / 6; p += `<circle cx="${(1150 + Math.cos(a) * 130) | 0}" cy="${(250 + Math.sin(a) * 130) | 0}" r="150" fill="url(#${u}p)" opacity=".3"/>`; } for (let i = 0; i < 8; i++) { const a = i * Math.PI / 4; q += `<circle cx="${(360 + Math.cos(a) * 80) | 0}" cy="${(330 + Math.sin(a) * 80) | 0}" r="95" fill="url(#${u}q)" opacity=".3"/>`; }
    return `<defs>${lg(u + "a", [[0, "#1F0A2E"], [1, "#4A0F3D"]], 1, 1)}<radialGradient id="${u}p"><stop offset="0" stop-color="#FDBA74"/><stop offset="1" stop-color="#EC4899"/></radialGradient><radialGradient id="${u}q"><stop offset="0" stop-color="#F0ABFC"/><stop offset="1" stop-color="#7C3AED"/></radialGradient></defs>${fill(u + "a")}<g style="mix-blend-mode:screen">${p}${q}</g>`; }],
  ["forest", "Pine mist", (u) => { const r = rng(5), c = ["#3F8A77", "#2B6F60", "#1A5247", "#0E382F", "#07231E"]; let g = "";
    c.forEach((col, i) => { const base = 255 + i * 55; let d = `M0 ${H}L0 ${base}`; for (let x = -20; x < W + 60;) { const w = 15 + r() * 13 + i * 4, h = 55 + r() * 70 + i * 14; d += `L${x | 0} ${base}L${(x + w) | 0} ${(base - h) | 0}L${(x + 2 * w) | 0} ${base}`; x += 2 * w + r() * 8; }
      g += `<path d="${d}L${W} ${H}Z" fill="${col}"/><rect y="${base - 20}" width="${W}" height="80" fill="url(#${u}m)" opacity="${(.55 - i * .09).toFixed(2)}"/>`; });
    return `<defs>${lg(u + "a", [[0, "#0C2F2B"], [.6, "#3F8F7B"], [1, "#A9DCC5"]])}<linearGradient id="${u}m" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#D5F0E4" stop-opacity="0"/><stop offset=".5" stop-color="#D5F0E4" stop-opacity=".55"/><stop offset="1" stop-color="#D5F0E4" stop-opacity="0"/></linearGradient>${blur(u + "b", 30)}</defs>${fill(u + "a")}<circle cx="1120" cy="150" r="70" fill="#ECFDF5" opacity=".5" filter="url(#${u}b)"/>${g}`; }],
];
const COVER = Object.fromEntries(COVER_ART.map(([id, name, fn]) => [id, { name, fn }]));

/* ------------------------------------------------------------------ profile pictures, 48 × 48 */
const MO: [string, string][] = [["#A855F7", "#5424A8"], ["#22D3EE", "#2563EB"], ["#F472B6", "#BE185D"], ["#FBBF24", "#EA580C"], ["#34D399", "#047857"], ["#FB7185", "#9F1239"], ["#818CF8", "#3730A3"], ["#2DD4BF", "#0F766E"], ["#F59E0B", "#B45309"], ["#94A3B8", "#334155"], ["#E879F9", "#86198F"], ["#60A5FA", "#1E3A8A"]];
const EM: Record<string, [string, string, string, string]> = {
  clinic: ["Clinic", "#34D399", "#0F766E", '<path d="M9.5 4h5v5.5H20v5h-5.5V20h-5v-5.5H4v-5h5.5z"/>'],
  coffee: ["Café", "#FBBF24", "#B45309", '<path d="M4 9h13v5a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5zM17 10.5h1.2a2.4 2.4 0 0 1 0 4.8H17M8 3v2.5M12 3v2.5"/>'],
  finance: ["Finance", "#818CF8", "#3730A3", '<path d="M4 20h16M7 20v-5M12 20v-9M17 20V6"/>'],
  fitness: ["Fitness", "#FB7185", "#9F1239", '<path d="M3 9.5v5M6.5 6.5v11M17.5 6.5v11M21 9.5v5M6.5 12h11"/>'],
  shop: ["Shop", "#F472B6", "#BE185D", '<path d="M5 8h14l-1 12H6zM9 8V6.5a3 3 0 0 1 6 0V8"/>'],
  school: ["Education", "#60A5FA", "#1D4ED8", '<path d="M3 9l9-5 9 5-9 5zM7 11.5V16c1.5 1.5 3.2 2 5 2s3.5-.5 5-2v-4.5M21 9v6"/>'],
  building: ["Real estate", "#94A3B8", "#334155", '<path d="M5 21V4h9v17M14 9h5v12M3 21h18M8 8h3M8 12h3M8 16h3"/>'],
  food: ["Restaurant", "#FB923C", "#C2410C", '<path d="M7 3v18M4.5 3v4.5a2.5 2.5 0 0 0 5 0V3M17 21V3c-2.2 1.8-3.2 4.8-3.2 8.5H17"/>'],
  travel: ["Travel", "#22D3EE", "#0E7490", '<path d="M21 3L3 10.5l7 2.5 2.5 7zM10 13l11-10"/>'],
  code: ["Software", "#A855F7", "#5424A8", '<path d="M8 7l-5 5 5 5M16 7l5 5-5 5M13.5 5l-3 14"/>'],
  design: ["Design", "#E879F9", "#86198F", '<path d="M12 3l6.5 7.5L12 21 5.5 10.5zM12 3v8.5"/><circle cx="12" cy="13" r="1.6"/>'],
  legal: ["Legal", "#FCD34D", "#92400E", '<path d="M12 4v16M7.5 20h9M5 7h14M5 7l-2.5 6a2.6 2.6 0 0 0 5 0zM19 7l-2.5 6a2.6 2.6 0 0 0 5 0z"/>'],
  rocket: ["Startup", "#F87171", "#991B1B", '<path d="M12 3c3.2 2.2 5 6 5 10l-2 3H9l-2-3c0-4 1.8-7.8 5-10zM9.5 16L8 20.5M14.5 16l1.5 4.5M12 16v5"/><circle cx="12" cy="10" r="1.8"/>'],
  leaf: ["Wellness", "#86EFAC", "#166534", '<path d="M5 19C5 10 10 5 19 5c0 9-5 14-14 14zM5 19l9-9"/>'],
  camera: ["Media", "#C4B5FD", "#5B21B6", '<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/>'],
  music: ["Events", "#FDA4AF", "#BE123C", '<path d="M9 18V5l10-2v13"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="16.5" cy="16" r="2.5"/>'],
  home: ["Home services", "#FDBA74", "#9A3412", '<path d="M3 11.5l9-8 9 8M5.5 10v10h13V10M10 20v-6h4v6"/>'],
  truck: ["Logistics", "#7DD3FC", "#075985", '<path d="M2 6h11v10H2zM13 9.5h4.5L21.5 13v3H13"/><circle cx="6.5" cy="17.5" r="2"/><circle cx="17" cy="17.5" r="2"/>'],
  heart: ["Non-profit", "#FDA4AF", "#9D174D", '<path d="M12 20s-7.5-4.6-9-9.4A4.7 4.7 0 0 1 12 8a4.7 4.7 0 0 1 9 2.6c-1.5 4.8-9 9.4-9 9.4z"/>'],
  book: ["Publishing", "#A5B4FC", "#3730A3", '<path d="M5 4.5A1.5 1.5 0 0 1 6.5 3H19v15H6.5A1.5 1.5 0 0 0 5 19.5zM5 19.5A1.5 1.5 0 0 0 6.5 21H19M9 7.5h6"/>'],
  globe: ["Web", "#5EEAD4", "#115E59", '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3.2 3 14.8 0 18M12 3c-3 3.2-3 14.8 0 18"/>'],
  star: ["Hospitality", "#FDE68A", "#A16207", '<path d="M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1 5.9-5.2-2.8-5.2 2.8 1-5.9-4.3-4.1 5.9-.8z"/>'],
  bolt: ["Energy", "#FCD34D", "#B45309", '<path d="M13 2.5L4.5 14H11l-1 7.5L18.5 10H12z"/>'],
  chat: ["Agency", "#D8B4FE", "#6B21A8", '<path d="M4 5h16v11.5H10L5 20v-3.5H4zM8 9.5h8M8 12.5h5"/>'],
};
const SH: [string, string, string, (a: string, b: string) => string][] = [
  ["#1E1B4B", "#A855F7", "#F472B6", (a, b) => `<path d="M0 0h26a26 26 0 0 1-26 26z" fill="${a}"/><path d="M48 48H22a26 26 0 0 1 26-26z" fill="${b}"/>`],
  ["#0C4A6E", "#22D3EE", "#FDE68A", (a, b) => `<circle cx="19" cy="24" r="13" fill="${a}"/><circle cx="30" cy="24" r="13" fill="${b}" opacity=".88"/>`],
  ["#3B0764", "#F0ABFC", "#A855F7", (a, b) => `<path d="M24 24V5a19 19 0 0 1 19 19z" fill="${a}"/><path d="M24 24h19a19 19 0 0 1-19 19z" fill="${b}"/><path d="M24 24v19A19 19 0 0 1 5 24z" fill="${a}"/><path d="M24 24H5A19 19 0 0 1 24 5z" fill="${b}"/>`],
  ["#422006", "#FBBF24", "#FB923C", (a, b) => `<path d="M8 25a16 16 0 0 1 32 0z" fill="${a}"/><path d="M8 42a16 16 0 0 1 32 0z" fill="${b}"/>`],
  ["#052E2B", "#34D399", "#A7F3D0", (a, b) => `<path d="M0 48L48 0v48z" fill="${a}"/><circle cx="16" cy="16" r="8" fill="${b}"/>`],
  ["#1E1B4B", "#818CF8", "#C7D2FE", (a, b) => `<circle cx="24" cy="24" r="16" fill="none" stroke="${a}" stroke-width="5"/><circle cx="24" cy="24" r="7" fill="${b}"/>`],
  ["#4C0519", "#FB7185", "#FECDD3", (a, b) => `<circle cx="15" cy="15" r="7" fill="${a}"/><circle cx="33" cy="15" r="7" fill="${b}"/><circle cx="15" cy="33" r="7" fill="${b}"/><circle cx="33" cy="33" r="7" fill="${a}"/>`],
  ["#083344", "#2DD4BF", "#67E8F9", (a, b) => `<path d="M-2 18c8-8 17 8 26 0s17 8 26 0" fill="none" stroke="${a}" stroke-width="5"/><path d="M-2 32c8-8 17 8 26 0s17 8 26 0" fill="none" stroke="${b}" stroke-width="5"/>`],
  ["#2E1065", "#C084FC", "#F5D0FE", (a, b) => `<path d="M7 38a17 17 0 0 1 34 0" fill="none" stroke="${a}" stroke-width="6"/><path d="M16 38a8 8 0 0 1 16 0" fill="none" stroke="${b}" stroke-width="6"/>`],
  ["#172554", "#60A5FA", "#FDE68A", (a, b) => `<path d="M24 6l18 18-18 18L6 24z" fill="${a}"/><circle cx="24" cy="24" r="6" fill="${b}"/>`],
  ["#14532D", "#86EFAC", "#FDE047", (a, b) => `<rect x="8" y="26" width="8" height="14" rx="2" fill="${a}"/><rect x="20" y="17" width="8" height="23" rx="2" fill="${b}"/><rect x="32" y="8" width="8" height="32" rx="2" fill="${a}"/>`],
  ["#431407", "#FDBA74", "#F87171", (a, b) => `<path d="M24 24V5h19z" fill="${a}"/><path d="M24 24h19v19z" fill="${b}"/><path d="M24 24v19H5z" fill="${a}"/><path d="M24 24H5V5z" fill="${b}"/>`],
];

/* ------------------------------------------------------------------ what the pages use */
export const COVERS: { id: string; name: string }[] = COVER_ART.map(([id, name]) => ({ id, name }));
export const hasCover = (id: string) => id in COVER;
export const PICTURE_SETS: { name: string; hint: string; ids: string[] }[] = [
  { name: "Monograms", hint: "the board's first letter on a colour", ids: MO.map((_, i) => `mo:${i}`) },
  { name: "Emblems", hint: "one per kind of client", ids: Object.keys(EM).map((k) => `em:${k}`) },
  { name: "Shapes", hint: "abstract marks", ids: SH.map((_, i) => `sh:${i}`) },
];
const letter = (name: string) => (name.trim()[0] || "?").toUpperCase().replace(/[<>&"']/g, "?");

/** The SVG for a built-in picture ("mo:3", "em:clinic", "sh:5"), or null when the name is unknown. */
function picture(id: string, name: string, u: string): string | null {
  const [k, v] = id.split(":");
  if (k === "mo" && MO[+v]) {
    const [a, b] = MO[+v];
    return `<defs>${lg(u, [[0, a], [1, b]], 1, 1)}</defs><rect width="48" height="48" fill="url(#${u})"/><circle cx="8" cy="6" r="22" fill="#fff" opacity=".14"/><circle cx="44" cy="46" r="14" opacity=".12"/><text x="24" y="25.5" text-anchor="middle" dominant-baseline="central" font-family="Geist,Segoe UI,sans-serif" font-weight="600" font-size="25" fill="#fff">${letter(name)}</text>`;
  }
  if (k === "em" && EM[v]) {
    const [, a, b, g] = EM[v];
    return `<defs>${lg(u, [[0, a], [1, b]], 1, 1)}</defs><rect width="48" height="48" fill="url(#${u})"/><circle cx="10" cy="4" r="24" fill="#fff" opacity=".13"/><g transform="translate(10.8 10.8) scale(1.1)" fill="none" stroke="#fff" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${g}</g>`;
  }
  if (k === "sh" && SH[+v]) {
    const [bg, a, b, f] = SH[+v];
    return `<rect width="48" height="48" fill="${bg}"/>${f(a, b)}`;
  }
  return null;
}
export const hasPicture = (id: string) => picture(id, "A", "x") !== null;

/** A built-in cover, filling its parent (which needs position: relative and overflow: hidden). */
export function CoverArt({ id }: { id: string }) {
  const html = useMemo(() => (COVER[id] ?? COVER.aurora).fn(`c${++uid}`), [id]);
  return <svg className="art" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMid slice" aria-hidden="true" dangerouslySetInnerHTML={{ __html: html }} />;
}

/** A built-in profile picture, filling its parent. */
export function PictureArt({ id, name }: { id: string; name: string }) {
  const html = useMemo(() => picture(id, name, `p${++uid}`) ?? "", [id, name]);
  return <svg className="art" viewBox="0 0 48 48" aria-hidden="true" dangerouslySetInnerHTML={{ __html: html }} />;
}
