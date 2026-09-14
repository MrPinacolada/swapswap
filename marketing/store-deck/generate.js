// Генератор .pptx дека для магазинов. Запуск: node generate.js content.json out.pptx
// Опирается на pptxgenjs (см. ~/.claude/skills/mfm-pitch-deck-generator/references/pptxgenjs.md).
// Все размеры в дюймах, слайд 10 × 5.625. Цвета без «#», тени только через фабрику.
// Иконки — Ionicons из приложения, отрендеренные ./icons.sh в img/icons/<name>.<hex>.png.

const pptxgen = require("pptxgenjs");
const fs = require("fs");
const path = require("path");

const contentPath = process.argv[2];
const outputPath = process.argv[3];
if (!contentPath || !outputPath) {
  console.error("usage: node generate.js content.json out.pptx");
  process.exit(1);
}
const content = JSON.parse(fs.readFileSync(contentPath, "utf-8"));
const baseDir = path.dirname(path.resolve(contentPath));
const { theme: T, slides: S } = content;

const pres = new pptxgen();
pres.layout = "LAYOUT_16x9";
pres.author = "SWAP";
pres.company = "SWAP";
pres.title = "SWAP для магазинов";
pres.lang = "ru-RU";

const W = 10;
const H = 5.625;
const M = 0.7;
const CW = W - 2 * M; // 8.6
const FOOTER_Y = 5.45;
const SAFE_BOTTOM = 5.3;
const FB = T.char_factor || 1.32;
const FH = T.char_factor_header || FB;
const ICON = 0.42;

const makeShadow = () => ({ type: "outer", color: "2C2A26", blur: 8, offset: 2, angle: 135, opacity: 0.1 });

// ── метрики текста ─────────────────────────────────────────────────────────────
function estimateLines(text, fontSize, boxW, factor = FB) {
  const cpl = Math.max(8, Math.floor(boxW * (96 / fontSize) * factor));
  return String(text).split("\n").reduce((n, line) => n + Math.max(1, Math.ceil(line.length / cpl)), 0);
}
function lineH(fontSize) {
  if (fontSize <= 9) return 0.17;
  if (fontSize <= 10) return 0.19;
  if (fontSize <= 11) return 0.205;
  if (fontSize <= 12) return 0.225;
  if (fontSize <= 13) return 0.245;
  if (fontSize <= 14) return 0.265;
  if (fontSize <= 16) return 0.3;
  if (fontSize <= 18) return 0.33;
  if (fontSize <= 20) return 0.37;
  if (fontSize <= 24) return 0.42;
  if (fontSize <= 28) return 0.48;
  if (fontSize <= 32) return 0.54;
  if (fontSize <= 36) return 0.6;
  return 0.85;
}
function textH(text, fontSize, boxW, factor = FB) {
  return estimateLines(text, fontSize, boxW, factor) * lineH(fontSize);
}
function fitSize(text, startSize, boxW, maxH, minSize = 9, factor = FB) {
  let s = startSize;
  while (s > minSize && textH(text, s, boxW, factor) > maxH) s -= 0.5;
  return s;
}
function runsOf(text, opts = {}) {
  const parts = String(text).split("\n");
  return parts.map((p, i) => ({ text: p, options: { ...opts, breakLine: i < parts.length - 1 } }));
}
function titledRuns(item, titleSize, textSize, { titleColor = T.ink, textColor = T.ink, gapAfterTitle = 4, gapAfterText = 0 } = {}) {
  const parts = String(item.text).split("\n");
  return [
    { text: item.title, options: { bold: true, fontSize: titleSize, color: titleColor, breakLine: true, paraSpaceAfter: gapAfterTitle } },
    ...parts.map((p, i) => ({ text: p, options: { fontSize: textSize, color: textColor, breakLine: true, paraSpaceAfter: i < parts.length - 1 ? 4 : gapAfterText } })),
  ];
}
function titledH(item, w, titleSize, textSize) {
  return textH(item.title, titleSize, w) + 0.06 + textH(item.text, textSize, w);
}

// ── иконки ─────────────────────────────────────────────────────────────────────
function iconPath(name, color) {
  if (!name) return null;
  const p = path.resolve(baseDir, "img/icons", `${name}.${color || T.primary}.png`);
  if (!fs.existsSync(p)) { console.warn(`⚠️  нет иконки ${name}.${color || T.primary}.png — запусти ./icons.sh`); return null; }
  return p;
}
function icon(slide, name, color, x, y, size = ICON) {
  const p = iconPath(name, color);
  if (p) slide.addImage({ path: p, x, y, w: size, h: size });
  return !!p;
}

// ── общие элементы ─────────────────────────────────────────────────────────────
function chrome(slide, { dark = false } = {}) {
  const c = dark ? T.on_deep_accent : T.primary_deep;
  slide.addShape(pres.shapes.RECTANGLE, { x: 0, y: FOOTER_Y, w: W, h: H - FOOTER_Y, fill: { color: c }, line: { color: c, width: 0 } });
  slide.addText("swapswap.ru", {
    x: W - M - 2, y: FOOTER_Y, w: 2, h: H - FOOTER_Y, align: "right", valign: "middle", margin: 0,
    fontSize: 7.5, fontFace: T.font_body, color: dark ? T.ink : T.paper, charSpacing: 1,
  });
}
function label(slide, text, { dark = false } = {}) {
  slide.addText(text, {
    x: M, y: 0.3, w: 5, h: 0.25, margin: 0,
    fontSize: 9, bold: true, charSpacing: 3, fontFace: T.font_body, color: dark ? T.on_deep_accent : T.primary,
  });
}
function headline(slide, text, { y = 0.75, maxSize = 28, color = T.ink, w = CW, x = M, align = "left" } = {}) {
  let size = maxSize;
  if (text.length > 60) size = Math.min(maxSize, 22);
  else if (text.length > 44) size = Math.min(maxSize, 24);
  else if (text.length > 30) size = Math.min(maxSize, 26);
  const h = Math.max(lineH(size), textH(text, size, w, FH)) + 0.1;
  slide.addText(text, { x, y, w, h, margin: 0, align, valign: "top", fontSize: size, bold: true, fontFace: T.font_header, color });
  return y + h;
}
function card(slide, x, y, w, h, { fill = T.surface, accent = null, accentSide = "left", shadow = true } = {}) {
  slide.addShape(pres.shapes.RECTANGLE, { x, y, w, h, fill: { color: fill }, line: { color: fill, width: 0 }, ...(shadow ? { shadow: makeShadow() } : {}) });
  if (accent) {
    if (accentSide === "left") slide.addShape(pres.shapes.RECTANGLE, { x, y, w: 0.07, h, fill: { color: accent }, line: { color: accent, width: 0 } });
    else slide.addShape(pres.shapes.RECTANGLE, { x, y, w, h: 0.06, fill: { color: accent }, line: { color: accent, width: 0 } });
  }
}
function text(slide, txt, x, y, w, size, { color = T.ink, bold = false, italic = false, align = "left", h = null, paraSpace = 4, factor = FB } = {}) {
  const hh = h ?? textH(txt, size, w, factor) + 0.05;
  slide.addText(runsOf(txt, { paraSpaceAfter: paraSpace }), { x, y, w, h: hh, margin: 0, align, valign: "top", fontSize: size, fontFace: T.font_body, color, bold, italic });
  return y + hh;
}
// Карточка с иконкой сверху: [иконка] / заголовок / текст. Иконка занимает ICON + 0.12 по высоте.
function iconCard(slide, item, x, y, w, h, { titleSize = 13, textSize = 11.5, accent = null, accentSide = "top", pad = 0.2, dark = false, iconColor = null, fill = null, iconSize = ICON } = {}) {
  card(slide, x, y, w, h, { fill: fill ?? (dark ? "3A3238" : T.surface), accent, accentSide, shadow: !dark });
  const tx = x + pad + (accentSide === "left" && accent ? 0.05 : 0);
  const tw = w - 2 * pad - (accentSide === "left" && accent ? 0.05 : 0);
  let ty = y + pad;
  if (item.icon) {
    icon(slide, item.icon, iconColor || item.icon_color || (dark ? T.on_deep_accent : T.primary), tx, ty, iconSize);
    ty += iconSize + 0.1;
  }
  slide.addText(
    titledRuns(item, titleSize, textSize, { titleColor: dark ? T.on_deep_accent : T.ink, textColor: dark ? T.on_deep : T.ink, gapAfterTitle: 6 }),
    { x: tx, y: ty, w: tw, h: y + h - pad - ty, margin: 0, valign: "top", fontFace: T.font_body }
  );
}
function iconCardH(item, w, titleSize, textSize, pad = 0.2, iconSize = ICON) {
  return 2 * pad + (item.icon ? iconSize + 0.1 : 0) + titledH(item, w - 2 * pad, titleSize, textSize) + 0.08;
}
// Подбор кеглей под доступную высоту карточки: уменьшаем текст (и чуть заголовок), пока не влезет.
function fitCards(items, w, avail, titleSize, textSize, pad, iconSize = ICON, minText = 9.5) {
  let ts = titleSize, xs = textSize;
  const need = () => Math.max(...items.map((it) => iconCardH(it, w, ts, xs, pad, iconSize)));
  while (need() > avail && xs > minText) { xs -= 0.5; ts = Math.max(11, ts - 0.25); }
  return { titleSize: ts, textSize: xs, need: need() };
}
function assertFits(name, bottom) {
  if (bottom > SAFE_BOTTOM + 0.001) console.warn(`⚠️  ${name}: нижняя кромка ${bottom.toFixed(2)} > ${SAFE_BOTTOM}`);
}

// ── 1. Титул (тёмный, текст слева, экран приложения справа) ────────────────────
{
  const s = pres.addSlide();
  s.background = { color: T.ink };
  s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: W, h: 0.08, fill: { color: T.primary }, line: { color: T.primary, width: 0 } });
  const imgP = S.title.image ? path.resolve(baseDir, S.title.image) : null;
  const hasImg = imgP && fs.existsSync(imgP);
  const textW = hasImg ? 5.6 : CW;
  // Двухстрочный вордмарк SWAP/SWAP из marketing/brand.py (draw_wordmark), готовый PNG.
  const logoP = S.title.logo ? path.resolve(baseDir, S.title.logo) : null;
  const logoSize = 1.35; // высота локапа; ширина по соотношению сторон PNG (2.371)
  if (logoP && fs.existsSync(logoP)) {
    s.addImage({ path: logoP, x: M - 0.08, y: 0.7, w: logoSize * 2.371, h: logoSize });
  } else {
    s.addText(S.title.headline, { x: M, y: 0.75, w: textW, h: logoSize, margin: 0, align: "left", valign: "middle", fontSize: 40, bold: true, fontFace: T.font_header, color: T.on_deep });
  }
  const subSize = fitSize(S.title.subtitle, 17, textW, 1.2, 13, FH);
  const subH = textH(S.title.subtitle, subSize, textW, FH) + 0.1;
  const subY = 0.7 + logoSize + 0.35;
  s.addText(S.title.subtitle, { x: M, y: subY, w: textW, h: subH, margin: 0, align: "left", valign: "top", fontSize: subSize, bold: true, fontFace: T.font_header, color: T.on_deep_accent });
  const lineY = subY + subH + 0.18;
  s.addShape(pres.shapes.RECTANGLE, { x: M, y: lineY, w: 1.2, h: 0.04, fill: { color: T.on_deep_accent }, line: { color: T.on_deep_accent, width: 0 } });
  const lineSize = fitSize(S.title.line, 13.5, textW, 0.9, 11.5);
  const lb = text(s, S.title.line, M, lineY + 0.2, textW, lineSize, { color: T.on_deep });
  s.addText(S.title.meta, { x: M, y: Math.max(lb + 0.3, 4.55), w: textW, h: 0.3, margin: 0, align: "left", fontSize: 10, fontFace: T.font_body, color: T.on_deep_muted, charSpacing: 0.5 });
  if (hasImg) {
    const ratio = S.title.image_ratio || 390 / 844; // ширина/высота кадра
    const ih = 4.75, iw = ih * ratio;
    const ix = W - M - iw, iy = 0.45;
    s.addShape(pres.shapes.RECTANGLE, { x: ix - 0.06, y: iy - 0.06, w: iw + 0.12, h: ih + 0.12, fill: { color: "3A3238" }, line: { color: "4A4148", width: 0.75 }, shadow: makeShadow() });
    s.addImage({ path: imgP, x: ix, y: iy, w: iw, h: ih });
  }
  chrome(s, { dark: true });
}

// ── 2. Предложение (светлый, две колонки с иконками) ───────────────────────────
{
  const s = pres.addSlide();
  s.background = { color: T.paper };
  label(s, S.offer.label);
  const hb = headline(s, S.offer.headline);
  const y0 = hb + 0.25;
  const gap = 0.3, pad = 0.24;
  const cw = (CW - gap) / 2;
  const hasFooter = !!(S.offer.footer && S.offer.footer.trim());
  const avail = SAFE_BOTTOM - y0 - (hasFooter ? 0.5 : 0);
  const { titleSize, textSize, need } = fitCards(S.offer.cols, cw, avail, 15, 12, pad);
  const cardH = Math.min(need, avail);
  S.offer.cols.forEach((c, i) => iconCard(s, c, M + i * (cw + gap), y0, cw, cardH, { titleSize, textSize, accent: i === 0 ? T.primary : T.give, accentSide: "left", pad }));
  let bottom = y0 + cardH;
  if (hasFooter) { bottom = text(s, S.offer.footer, M, y0 + cardH + 0.18, CW, 12, { bold: true }); }
  assertFits("offer", bottom);
  chrome(s);
}

// ── 3. Что получает магазин (сетка 3 × 2 с иконками) ───────────────────────────
{
  const s = pres.addSlide();
  s.background = { color: T.paper };
  label(s, S.benefits.label);
  const hb = headline(s, S.benefits.headline);
  const y0 = hb + 0.2;
  const cols = 3, gap = 0.18, pad = 0.16, iconSize = 0.36;
  const cw = (CW - gap * (cols - 1)) / cols;
  const items = S.benefits.items;
  const rows = Math.ceil(items.length / cols);
  const avail = (SAFE_BOTTOM - y0 - gap * (rows - 1)) / rows;
  const { titleSize, textSize, need } = fitCards(items, cw, avail, 12.5, 10.5, pad, iconSize);
  const cardH = Math.min(need, avail);
  items.forEach((it, i) => {
    const r = Math.floor(i / cols), c = i % cols;
    iconCard(s, it, M + c * (cw + gap), y0 + r * (cardH + gap), cw, cardH, { titleSize, textSize, pad, iconSize });
  });
  assertFits("benefits", y0 + rows * cardH + (rows - 1) * gap);
  chrome(s);
}

// ── 3б. Удержание: три механики + два реальных экрана справа ────────────────────
{
  const s = pres.addSlide();
  s.background = { color: T.paper };
  label(s, S.retention.label);
  const hb = headline(s, S.retention.headline);
  const ib = text(s, S.retention.intro, M, hb + 0.12, CW, 12.5, { color: T.muted });
  const y0 = ib + 0.22;
  const shots = (S.retention.shots || []).filter((sh) => fs.existsSync(path.resolve(baseDir, sh.file)));
  const ratio = S.retention.shot_ratio || 1170 / 2532;
  const shotH = SAFE_BOTTOM - 0.28 - y0;
  const shotW = shotH * ratio;
  const shotGap = 0.18;
  const shotsW = shots.length ? shots.length * shotW + (shots.length - 1) * shotGap : 0;
  const colsW = CW - (shots.length ? shotsW + 0.35 : 0);
  const n = S.retention.cols.length;
  const gap = 0.16, pad = 0.16;
  const cw = (colsW - gap * (n - 1)) / n;
  const avail = SAFE_BOTTOM - y0;
  const { titleSize, textSize, need } = fitCards(S.retention.cols, cw, avail, 12.5, 10, pad, 0.34, 9);
  const cardH = Math.min(Math.max(need, shots.length ? shotH + 0.28 : 0), avail);
  const accents = [T.give, T.primary, T.accent];
  S.retention.cols.forEach((c, i) => iconCard(s, c, M + i * (cw + gap), y0, cw, cardH, { titleSize, textSize, accent: accents[i % accents.length], accentSide: "top", pad, iconSize: 0.34 }));
  shots.forEach((sh, i) => {
    const x = M + colsW + 0.35 + i * (shotW + shotGap);
    s.addShape(pres.shapes.RECTANGLE, { x: x - 0.04, y: y0 - 0.04, w: shotW + 0.08, h: shotH + 0.08, fill: { color: T.surface_sunk }, line: { color: T.line, width: 0.75 }, shadow: makeShadow() });
    s.addImage({ path: path.resolve(baseDir, sh.file), x, y: y0, w: shotW, h: shotH });
    if (sh.caption) s.addText(sh.caption, { x: x - 0.1, y: y0 + shotH + 0.06, w: shotW + 0.2, h: 0.2, margin: 0, align: "center", fontSize: 8.5, color: T.muted, fontFace: T.font_body });
  });
  assertFits("retention", y0 + Math.max(cardH, shotH + 0.28));
  chrome(s);
}

// ── 4. Аудитория (тёмный, три карточки с иконками) ─────────────────────────────
{
  const s = pres.addSlide();
  s.background = { color: T.btn };
  label(s, S.scale.label, { dark: true });
  const hb = headline(s, S.scale.headline, { color: T.on_deep });
  const y0 = hb + 0.3;
  const cols = 3, gap = 0.22, pad = 0.22;
  const cw = (CW - gap * (cols - 1)) / cols;
  const { titleSize, textSize, need } = fitCards(S.scale.cols, cw, SAFE_BOTTOM - y0, 14, 11.5, pad);
  const cardH = Math.min(need, SAFE_BOTTOM - y0);
  S.scale.cols.forEach((it, i) => iconCard(s, it, M + i * (cw + gap), y0, cw, cardH, { titleSize, textSize, pad, dark: true }));
  assertFits("scale", y0 + cardH);
  chrome(s, { dark: true });
}

// ── 5. Карточка товара (светлый, текст + два экрана) ───────────────────────────
{
  const s = pres.addSlide();
  s.background = { color: T.paper };
  label(s, S.card.label);
  const hb = headline(s, S.card.headline);
  const y0 = hb + 0.25;
  const imgH = SAFE_BOTTOM - 0.3 - y0;
  // у кадров разные пропорции (реальный скрин 1170×2532, макет 390×844): ширина по каждому файлу
  const imgs = (S.card.images || []).slice(0, 2).map((rel, i) => ({
    rel, p: path.resolve(baseDir, rel),
    w: imgH * ((S.card.image_ratios || [])[i] || 390 / 844),
    cap: (S.card.image_captions || [])[i],
  }));
  const imgGap = 0.25;
  const imgsW = imgs.reduce((a, im) => a + im.w, 0) + imgGap * (imgs.length - 1);
  const imgX0 = W - M - imgsW;
  const textW = imgX0 - M - 0.4;
  const tSize = fitSize(S.card.body, 13, textW - 0.45, imgH - 0.9, 11);
  const tH = textH(S.card.body, tSize, textW - 0.45) + 0.45;
  card(s, M, y0, textW, tH, { accent: T.primary });
  text(s, S.card.body, M + 0.27, y0 + 0.2, textW - 0.45, tSize, { paraSpace: 8 });
  text(s, S.card.caption, M, y0 + tH + 0.18, textW, 9.5, { color: T.muted, italic: true });
  let x = imgX0;
  imgs.forEach((im) => {
    if (fs.existsSync(im.p)) {
      s.addShape(pres.shapes.RECTANGLE, { x: x - 0.04, y: y0 - 0.04, w: im.w + 0.08, h: imgH + 0.08, fill: { color: T.surface_sunk }, line: { color: T.line, width: 0.75 }, shadow: makeShadow() });
      s.addImage({ path: im.p, x, y: y0, w: im.w, h: imgH });
    }
    if (im.cap) s.addText(im.cap, { x: x - 0.1, y: y0 + imgH + 0.06, w: im.w + 0.2, h: 0.2, margin: 0, align: "center", fontSize: 9, color: T.muted, fontFace: T.font_body });
    x += im.w + imgGap;
  });
  assertFits("card", y0 + imgH + 0.26);
  chrome(s);
}

// ── 7. Подключение (светлый: вводная + три шага со стрелками + подпись) ────────
{
  const s = pres.addSlide();
  s.background = { color: T.paper };
  label(s, S.integration.label);
  const hb = headline(s, S.integration.headline);
  const ib = text(s, S.integration.intro, M, hb + 0.12, CW, 12.5, { color: T.muted });
  const y0 = ib + 0.22;
  const n = S.integration.steps.length;
  const arrowW = 0.34, gap = 0.16;
  const cw = (CW - (n - 1) * (arrowW + 2 * gap)) / n;
  const pad = 0.2, titleSize = 13, textSize = 11;
  const footerSize = 11;
  const footerH = textH(S.integration.footer, footerSize, CW) + 0.05;
  // шаги без иконок: крупный номер вместо пиктограммы
  const NUM = 0.5;
  const steps = S.integration.steps.map((it) => ({ title: it.title, text: it.text }));
  const need = Math.max(...steps.map((it) => 2 * pad + NUM + 0.12 + titledH(it, cw - 2 * pad, titleSize, textSize) + 0.08)) + 0.1;
  const cardH = Math.min(need, SAFE_BOTTOM - y0 - 0.2 - footerH);
  steps.forEach((it, i) => {
    const x = M + i * (cw + arrowW + 2 * gap);
    card(s, x, y0, cw, cardH, { accent: T.primary, accentSide: "top" });
    s.addShape(pres.shapes.OVAL, { x: x + pad, y: y0 + pad, w: NUM, h: NUM, fill: { color: T.primary }, line: { color: T.primary, width: 0 } });
    s.addText(String(i + 1), { x: x + pad, y: y0 + pad, w: NUM, h: NUM, margin: 0, align: "center", valign: "middle", fontSize: 16, bold: true, fontFace: T.font_header, color: T.surface });
    const ty = y0 + pad + NUM + 0.12;
    s.addText(titledRuns(it, titleSize, textSize, { gapAfterTitle: 6 }), { x: x + pad, y: ty, w: cw - 2 * pad, h: y0 + cardH - pad - ty, margin: 0, valign: "top", fontFace: T.font_body });
    if (i < n - 1) {
      const ax = x + cw + gap, ay = y0 + cardH / 2;
      s.addShape(pres.shapes.LINE, { x: ax, y: ay, w: arrowW, h: 0, line: { color: T.primary_soft, width: 2, endArrowType: "triangle" } });
    }
  });
  const fy = y0 + cardH + 0.2;
  text(s, S.integration.footer, M, fy, CW, footerSize, { bold: true, color: T.primary_deep });
  assertFits("integration", fy + footerH);
  chrome(s);
}

// ── 8. Оплата (светлый: вводная + два формата + подпись) ───────────────────────
{
  const s = pres.addSlide();
  s.background = { color: T.paper };
  label(s, S.payment.label);
  const hb = headline(s, S.payment.headline);
  const ib = text(s, S.payment.intro, M, hb + 0.12, CW, 12.5, { color: T.muted });
  const y0 = ib + 0.22;
  const gap = 0.3, pad = 0.24;
  const mw = (CW - gap) / 2;
  const titleSize = 15;
  let ts = 12.5;
  const footerSize = 11;
  const footerH = textH(S.payment.footer, footerSize, CW) + 0.05;
  const need = (sz) => Math.max(...S.payment.modes.map((m) => iconCardH(m, mw, titleSize, sz, pad))) + 0.1;
  while (need(ts) + 0.22 + footerH > SAFE_BOTTOM - y0 && ts > 10) ts -= 0.5;
  const mH = Math.min(need(ts), SAFE_BOTTOM - y0 - 0.22 - footerH);
  S.payment.modes.forEach((m, i) => iconCard(s, m, M + i * (mw + gap), y0, mw, mH, { titleSize, textSize: ts, pad, accent: i === 0 ? T.give : T.primary, accentSide: "top" }));
  const fy = y0 + mH + 0.22;
  text(s, S.payment.footer, M, fy, CW, footerSize);
  assertFits("payment", fy + footerH);
  chrome(s);
}

// ── 8б. QR-коды на сторы (светлый) ──────────────────────────────────────────────
{
  const s = pres.addSlide();
  s.background = { color: T.paper };
  label(s, S.download.label);
  const hb = headline(s, S.download.headline);
  const ib = text(s, S.download.intro, M, hb + 0.12, CW, 12.5, { color: T.muted });
  const y0 = ib + 0.25;
  const footerSize = 11;
  const footerH = textH(S.download.footer, footerSize, CW) + 0.05;
  const gap = 0.5;
  const n = S.download.qrs.length;
  const cw = (CW - gap * (n - 1)) / n;
  const cardH = SAFE_BOTTOM - y0 - 0.22 - footerH;
  const qrSize = Math.min(cardH - 1.1, 2.1);
  S.download.qrs.forEach((q, i) => {
    const x = M + i * (cw + gap);
    card(s, x, y0, cw, cardH, { fill: T.surface });
    const qp = path.resolve(baseDir, q.file);
    const qx = x + (cw - qrSize) / 2;
    if (fs.existsSync(qp)) s.addImage({ path: qp, x: qx, y: y0 + 0.25, w: qrSize, h: qrSize });
    s.addText(
      [
        { text: q.title, options: { bold: true, fontSize: 15, color: T.ink, breakLine: true, paraSpaceAfter: 2 } },
        { text: q.sub, options: { fontSize: 11.5, color: T.muted } },
      ],
      { x, y: y0 + 0.25 + qrSize + 0.12, w: cw, h: cardH - qrSize - 0.45, margin: 0, align: "center", valign: "top", fontFace: T.font_body }
    );
  });
  const fy = y0 + cardH + 0.22;
  text(s, S.download.footer, M, fy, CW, footerSize);
  assertFits("download", fy + footerH);
  chrome(s);
}

// ── 9. Следующий шаг (тёмный, бренд-роза) ──────────────────────────────────────
{
  const s = pres.addSlide();
  s.background = { color: T.primary_deep };
  label(s, S.next.label, { dark: true });
  icon(s, S.next.icon, S.next.icon_color || T.on_deep_accent, W - M - 1.1, 0.75, 1.1);
  const hb = headline(s, S.next.headline, { y: 0.85, maxSize: 32, color: T.on_deep, w: CW - 1.5 });
  s.addShape(pres.shapes.RECTANGLE, { x: M, y: hb + 0.08, w: 1.2, h: 0.05, fill: { color: T.on_deep_accent }, line: { color: T.on_deep_accent, width: 0 } });
  const bSize = fitSize(S.next.body, 16, CW, 1.5, 13);
  const bb = text(s, S.next.body, M, hb + 0.35, CW, bSize, { color: T.on_deep, paraSpace: 6 });
  // контакты — кликабельные плашки-ссылки (гиперссылки переживают экспорт Keynote → PDF)
  const links = S.next.links || [];
  const ly = Math.max(bb + 0.35, 3.55);
  const lh = 0.5, lgap = 0.18;
  let lx = M;
  links.forEach((l) => {
    const lw = Math.max(1.6, l.label.length * 0.105 + 0.75);
    // Keynote перекрашивает гиперссылку в текстовом поле в синий с подчёркиванием, поэтому
    // подпись рисуем отдельно, а кликабельной делаем саму фигуру-плашку.
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: lx, y: ly, w: lw, h: lh, rectRadius: 0.12, fill: { color: "8A3350" }, line: { color: T.on_deep_accent, width: 1 }, hyperlink: { url: l.url, tooltip: l.url } });
    s.addText(l.label, { x: lx, y: ly, w: lw, h: lh, margin: 0, align: "center", valign: "middle", fontSize: 13, bold: true, fontFace: T.font_body, color: T.on_deep_accent });
    lx += lw + lgap;
  });
  text(s, S.next.legal, M, 4.75, CW, 9, { color: T.on_deep_muted, italic: true });
  chrome(s, { dark: true });
}

// ── 10. Вопросы (светлый, 2 колонки × 3) ───────────────────────────────────────
{
  const s = pres.addSlide();
  s.background = { color: T.paper };
  label(s, S.faq.label);
  const hb = headline(s, S.faq.headline);
  const y0 = hb + 0.25;
  const cols = 2, gap = 0.4;
  const cw = (CW - gap) / cols;
  const items = S.faq.items;
  const rows = Math.ceil(items.length / cols);
  let qs = 12, as = 10.5;
  const blockH = (q, a) => Math.max(...items.map((it) => titledH({ title: it.q, text: it.a }, cw - 0.18, q, a))) + 0.06;
  while (rows * blockH(qs, as) + (rows - 1) * 0.16 > SAFE_BOTTOM - y0 && as > 9) { as -= 0.5; qs = Math.max(10.5, qs - 0.5); }
  const bh = Math.min(blockH(qs, as), (SAFE_BOTTOM - y0 - (rows - 1) * 0.16) / rows);
  items.forEach((it, i) => {
    const r = Math.floor(i / cols), c = i % cols;
    const x = M + c * (cw + gap), y = y0 + r * (bh + 0.16);
    s.addShape(pres.shapes.RECTANGLE, { x, y: y + 0.02, w: 0.05, h: bh - 0.06, fill: { color: T.primary_soft }, line: { color: T.primary_soft, width: 0 } });
    s.addText(titledRuns({ title: it.q, text: it.a }, qs, as, { textColor: T.muted, gapAfterTitle: 3 }), { x: x + 0.18, y, w: cw - 0.18, h: bh, margin: 0, valign: "top", fontFace: T.font_body });
  });
  assertFits("faq", y0 + rows * bh + (rows - 1) * 0.16);
  chrome(s);
}

pres.writeFile({ fileName: outputPath }).then((f) => console.log("written:", f));
