// Export des graphiques de la fiche en image PNG (Charts.jsx, Metrics.jsx).
// Les graphiques SVG prennent leurs couleurs dans styles.css (classes et variables CSS) : on recopie le style
// calculé de chaque élément sur un clone, pour que l'image ressemble à l'écran, puis on le dessine sur un
// canevas à l'échelle 2 (net à l'impression). Titre et sous-titre (modèle, version) sont écrits au-dessus.

const STYLE_PROPS = ["fill", "fill-opacity", "stroke", "stroke-width", "stroke-dasharray", "stroke-linejoin",
  "opacity", "font-size", "font-family", "font-weight"];
const SCALE = 2;
const HEAD = 46;          // hauteur réservée au titre, en pixels de l'image avant mise à l'échelle

const cssColor = (name, fallback) =>
  getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;

const fileName = (s) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^\w.-]+/g, "-")
  .replace(/-+/g, "-").replace(/^-|-$/g, "").toLowerCase();

function save(canvas, name) {
  canvas.toBlob((blob) => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${fileName(name)}.png`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  }, "image/png");
}

function canvasWithTitle(width, height, title, subtitle, foot = 0) {
  const canvas = document.createElement("canvas");
  canvas.width = width * SCALE;
  canvas.height = (height + HEAD + foot) * SCALE;
  const ctx = canvas.getContext("2d");
  ctx.scale(SCALE, SCALE);
  ctx.fillStyle = cssColor("--panel", "#fbfcfc");
  ctx.fillRect(0, 0, width, height + HEAD + foot);
  ctx.fillStyle = cssColor("--ink", "#16222a");
  ctx.font = "600 14px 'Segoe UI', system-ui, sans-serif";
  ctx.fillText(title, 12, 20);
  ctx.fillStyle = cssColor("--muted", "#5b6b74");
  ctx.font = "11px 'Segoe UI', system-ui, sans-serif";
  ctx.fillText(subtitle, 12, 37);
  return { canvas, ctx };
}

// Graphique SVG affiché → PNG. `svg` : l'élément <svg> ; `legend` : [{label, color}] écrite sous le graphique.
export const seriesColor = (i) => cssColor(`--s${(i % 8) + 1}`, "#257de0");

export function svgToPng(svg, title, subtitle, legend = []) {
  const vb = svg.viewBox.baseVal;
  const width = vb.width, height = vb.height;
  const clone = svg.cloneNode(true);
  const src = svg.querySelectorAll("*"), dst = clone.querySelectorAll("*");
  src.forEach((el, i) => {
    const cs = getComputedStyle(el);
    dst[i].setAttribute("style", STYLE_PROPS.map((p) => `${p}:${cs.getPropertyValue(p)}`).join(";"));
  });
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  clone.setAttribute("width", width);
  clone.setAttribute("height", height);
  clone.querySelectorAll(".tip").forEach((t) => t.remove());   // pas d'infobulle de survol dans l'image
  const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(clone)], { type: "image/svg+xml" }));
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const foot = legend.length ? 8 + legend.length * 16 : 0;
      const { canvas, ctx } = canvasWithTitle(width, height, title, subtitle, foot);
      ctx.drawImage(img, 0, HEAD, width, height);
      ctx.font = "11px 'Segoe UI', system-ui, sans-serif";
      legend.forEach((item, i) => {
        const y = HEAD + height + 12 + i * 16;
        ctx.fillStyle = item.color;
        ctx.fillRect(14, y - 5, 16, 3);
        ctx.fillStyle = cssColor("--ink", "#16222a");
        ctx.fillText(item.label, 36, y);
      });
      URL.revokeObjectURL(url);
      save(canvas, `${subtitle} ${title}`);
      resolve();
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("Image impossible à produire.")); };
    img.src = url;
  });
}

// Matrice de confusion (tableau HTML à l'écran) → PNG dessiné directement à partir des chiffres.
export function confusionToPng(cm, subtitle) {
  const n = cm.labels.length;
  const cell = n > 8 ? 44 : 62, left = 110, top = 46, pad = 12;
  const width = Math.max(320, left + n * cell + pad), height = top + n * cell + 34;
  const { canvas, ctx } = canvasWithTitle(width, height, "Matrice de confusion (jeu de test)", subtitle);
  const accent = cssColor("--accent", "#0e7c66"), ink = cssColor("--ink", "#16222a");
  const muted = cssColor("--muted", "#5b6b74"), inkOnAccent = cssColor("--accent-ink", "#ffffff");
  const y0 = HEAD + top, short = (s) => (s.length > 12 ? s.slice(0, 11) + "…" : s);
  ctx.font = "11px 'Segoe UI', system-ui, sans-serif";
  ctx.fillStyle = muted;
  ctx.textAlign = "center";
  ctx.fillText("classe prédite", left + (n * cell) / 2, HEAD + 12);
  cm.labels.forEach((l, j) => ctx.fillText(short(l), left + j * cell + cell / 2, y0 - 10));
  ctx.save();
  ctx.translate(14, y0 + (n * cell) / 2);
  ctx.rotate(-Math.PI / 2);
  ctx.fillText("classe réelle", 0, 0);
  ctx.restore();
  cm.values.forEach((row, i) => {
    const total = row.reduce((a, b) => a + b, 0);
    ctx.textAlign = "right";
    ctx.fillStyle = muted;
    ctx.font = "11px 'Segoe UI', system-ui, sans-serif";
    ctx.fillText(short(cm.labels[i]), left - 8, y0 + i * cell + cell / 2 + 4);
    row.forEach((v, j) => {
      const share = total ? v / total : 0, x = left + j * cell, y = y0 + i * cell;
      ctx.globalAlpha = Math.max(share, 0.04);
      ctx.fillStyle = accent;
      ctx.fillRect(x + 1, y + 1, cell - 2, cell - 2);
      ctx.globalAlpha = 1;
      ctx.textAlign = "center";
      ctx.fillStyle = share > 0.55 ? inkOnAccent : ink;
      ctx.font = `${i === j ? 600 : 400} 13px 'Segoe UI', system-ui, sans-serif`;
      ctx.fillText(String(v), x + cell / 2, y + cell / 2);
      ctx.font = "10px 'Segoe UI', system-ui, sans-serif";
      ctx.fillText(`${Math.round(share * 100)} %`, x + cell / 2, y + cell / 2 + 14);
    });
  });
  ctx.textAlign = "left";
  ctx.fillStyle = muted;
  ctx.font = "10px 'Segoe UI', system-ui, sans-serif";
  ctx.fillText("Couleur : part de la vraie classe (ligne).", left, y0 + n * cell + 20);
  save(canvas, `${subtitle} matrice de confusion`);
}
