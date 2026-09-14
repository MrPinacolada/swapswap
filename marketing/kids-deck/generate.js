// Генератор .pptx дека для детских организаций (частные сады, детские центры, Монтессори-клубы).
// Запуск: node generate.js content.json out.pptx
// Наследует раскладки магазинного дека (../store-deck/generate.js), но порядок слайдов и раскладка
// каждого берутся из content.json: `order` — список ключей, у слайда может стоять `layout`
// (по умолчанию раскладка выводится из ключа, см. DEFAULT_LAYOUT). Так один и тот же генератор
// собирает дек с сеткой «Правила» и без слайда оплаты, не трогая код.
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
pres.title = content.deck_title || "SWAP Kids";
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
const PHONE_ASPECT = 390 / 844; // запасная пропорция, если у картинки не прочитался заголовок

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
  // Каждый абзац после первого несёт paraSpaceAfter (4pt ≈ 0.06"), иначе многоабзацная карточка
  // считается короче, чем рисуется, и последняя строка ложится на нижнюю кромку.
  const paras = String(item.text).split("\n").length - 1;
  return textH(item.title, titleSize, w) + 0.06 + textH(item.text, textSize, w) + paras * 0.06 + 0.05;
}

// ── картинки ───────────────────────────────────────────────────────────────────
// Пропорция PNG из заголовка IHDR: скриншоты приложения приходят разной высоты (со статус-баром и
// без), а растягивать экран под чужую пропорцию нельзя — видно на скруглениях карточки.
function imgAspect(p) {
  try {
    const fd = fs.openSync(p, "r");
    const buf = Buffer.alloc(24);
    fs.readSync(fd, buf, 0, 24, 0);
    fs.closeSync(fd);
    if (buf.toString("ascii", 1, 4) === "PNG") return buf.readUInt32BE(16) / buf.readUInt32BE(20);
  } catch (e) { /* падаем на запасную пропорцию */ }
  return PHONE_ASPECT;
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
// Необязательная вводная строка под заголовком: возвращает Y, ниже которого начинается контент.
function intro(slide, hb, txt) {
  return txt && txt.trim() ? text(slide, txt, M, hb + 0.12, CW, 12.5, { color: T.muted }) + 0.22 : hb + 0.25;
}

// ── раскладки ──────────────────────────────────────────────────────────────────
const LAYOUTS = {};

// Титул (тёмный, текст слева, экран приложения справа)
LAYOUTS.title = (d) => {
  const s = pres.addSlide();
  s.background = { color: T.ink };
  s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: W, h: 0.08, fill: { color: T.primary }, line: { color: T.primary, width: 0 } });
  const imgP = d.image ? path.resolve(baseDir, d.image) : null;
  const hasImg = imgP && fs.existsSync(imgP);
  const textW = hasImg ? 5.6 : CW;
  s.addText(d.headline, {
    x: M, y: 0.75, w: textW, h: 0.9, margin: 0, align: "left", valign: "middle",
    fontSize: 44, bold: true, fontFace: T.font_header, color: T.on_deep, charSpacing: 4,
  });
  const subSize = fitSize(d.subtitle, 17, textW, 1.2, 13, FH);
  const subH = textH(d.subtitle, subSize, textW, FH) + 0.1;
  s.addText(d.subtitle, { x: M, y: 1.75, w: textW, h: subH, margin: 0, align: "left", valign: "top", fontSize: subSize, bold: true, fontFace: T.font_header, color: T.on_deep_accent });
  const lineY = 1.75 + subH + 0.18;
  s.addShape(pres.shapes.RECTANGLE, { x: M, y: lineY, w: 1.2, h: 0.04, fill: { color: T.on_deep_accent }, line: { color: T.on_deep_accent, width: 0 } });
  const lineSize = fitSize(d.line, 13.5, textW, 0.9, 11.5);
  const lb = text(s, d.line, M, lineY + 0.2, textW, lineSize, { color: T.on_deep });
  s.addText(d.meta, { x: M, y: Math.max(lb + 0.3, 4.55), w: textW, h: 0.3, margin: 0, align: "left", fontSize: 10, fontFace: T.font_body, color: T.on_deep_muted, charSpacing: 0.5 });
  if (hasImg) {
    const ih = 4.75, iw = ih * imgAspect(imgP);
    const ix = W - M - iw, iy = 0.45;
    s.addShape(pres.shapes.RECTANGLE, { x: ix - 0.06, y: iy - 0.06, w: iw + 0.12, h: ih + 0.12, fill: { color: "3A3238" }, line: { color: "4A4148", width: 0.75 }, shadow: makeShadow() });
    s.addImage({ path: imgP, x: ix, y: iy, w: iw, h: ih });
  }
  chrome(s, { dark: true });
};

// Две колонки с иконками и боковым акцентом (offer)
LAYOUTS.two_cols = (d) => {
  const s = pres.addSlide();
  s.background = { color: T.paper };
  label(s, d.label);
  const hb = headline(s, d.headline);
  const y0 = intro(s, hb, d.intro);
  const gap = 0.3, pad = 0.24;
  const cw = (CW - gap) / 2;
  const hasFooter = !!(d.footer && d.footer.trim());
  const avail = SAFE_BOTTOM - y0 - (hasFooter ? 0.5 : 0);
  const { titleSize, textSize, need } = fitCards(d.cols, cw, avail, 15, 12, pad);
  const cardH = Math.min(need, avail);
  const accents = [T.primary, T.give];
  d.cols.forEach((c, i) => iconCard(s, c, M + i * (cw + gap), y0, cw, cardH, { titleSize, textSize, accent: accents[i % 2], accentSide: "left", pad }));
  let bottom = y0 + cardH;
  if (hasFooter) { bottom = text(s, d.footer, M, y0 + cardH + 0.18, CW, 12, { bold: true }); }
  assertFits(d.label, bottom);
  chrome(s);
};

// Сетка 3 × N карточек с иконками (benefits, rules)
LAYOUTS.grid = (d) => {
  const s = pres.addSlide();
  s.background = { color: T.paper };
  label(s, d.label);
  const hb = headline(s, d.headline);
  const y0 = d.intro ? intro(s, hb, d.intro) : hb + 0.2;
  const cols = 3, gap = 0.18, pad = 0.16, iconSize = 0.36;
  const cw = (CW - gap * (cols - 1)) / cols;
  const items = d.items;
  const rows = Math.ceil(items.length / cols);
  const avail = (SAFE_BOTTOM - y0 - gap * (rows - 1)) / rows;
  const { titleSize, textSize, need } = fitCards(items, cw, avail, 12.5, 10.5, pad, iconSize);
  const cardH = Math.min(need, avail);
  items.forEach((it, i) => {
    const r = Math.floor(i / cols), c = i % cols;
    iconCard(s, it, M + c * (cw + gap), y0 + r * (cardH + gap), cw, cardH, { titleSize, textSize, pad, iconSize });
  });
  assertFits(d.label, y0 + rows * cardH + (rows - 1) * gap);
  chrome(s);
};

// Три колонки с верхним акцентом (retention / «что приносят»)
LAYOUTS.three_cols = (d) => {
  const s = pres.addSlide();
  s.background = { color: T.paper };
  label(s, d.label);
  const hb = headline(s, d.headline);
  const y0 = intro(s, hb, d.intro);
  const n = d.cols.length;
  const gap = 0.22, pad = 0.2;
  const cw = (CW - gap * (n - 1)) / n;
  const avail = SAFE_BOTTOM - y0;
  const { titleSize, textSize, need } = fitCards(d.cols, cw, avail, 13.5, 11, pad, 0.38);
  const cardH = Math.min(need, avail);
  const accents = [T.give, T.primary, T.accent];
  d.cols.forEach((c, i) => iconCard(s, c, M + i * (cw + gap), y0, cw, cardH, { titleSize, textSize, accent: accents[i % accents.length], accentSide: "top", pad, iconSize: 0.38 }));
  assertFits(d.label, y0 + cardH);
  chrome(s);
};

// Тёмный слайд с тремя карточками (scale)
LAYOUTS.dark_three = (d) => {
  const s = pres.addSlide();
  s.background = { color: T.btn };
  label(s, d.label, { dark: true });
  const hb = headline(s, d.headline, { color: T.on_deep });
  const y0 = hb + 0.3;
  const cols = d.cols.length, gap = 0.22, pad = 0.22;
  const cw = (CW - gap * (cols - 1)) / cols;
  const { titleSize, textSize, need } = fitCards(d.cols, cw, SAFE_BOTTOM - y0, 14, 11.5, pad);
  const cardH = Math.min(need, SAFE_BOTTOM - y0);
  d.cols.forEach((it, i) => iconCard(s, it, M + i * (cw + gap), y0, cw, cardH, { titleSize, textSize, pad, dark: true }));
  assertFits(d.label, y0 + cardH);
  chrome(s, { dark: true });
};

// Текст + два экрана приложения (card)
LAYOUTS.screens = (d) => {
  const s = pres.addSlide();
  s.background = { color: T.paper };
  label(s, d.label);
  const hb = headline(s, d.headline);
  const y0 = hb + 0.25;
  const imgH = SAFE_BOTTOM - 0.3 - y0;
  const imgs = (d.images || []).slice(0, 2).map((rel) => path.resolve(baseDir, rel));
  const aspects = imgs.map((p) => (fs.existsSync(p) ? imgAspect(p) : PHONE_ASPECT));
  const imgGap = 0.25;
  const totalW = aspects.reduce((a, r) => a + imgH * r, 0) + imgGap * Math.max(0, imgs.length - 1);
  const imgX0 = W - M - totalW;
  const textW = imgX0 - M - 0.4;
  const tSize = fitSize(d.body, 13, textW - 0.45, imgH - 0.9, 11);
  const tH = textH(d.body, tSize, textW - 0.45) + 0.45;
  card(s, M, y0, textW, tH, { accent: T.primary });
  text(s, d.body, M + 0.27, y0 + 0.2, textW - 0.45, tSize, { paraSpace: 8 });
  if (d.caption) text(s, d.caption, M, y0 + tH + 0.18, textW, 9.5, { color: T.muted, italic: true });
  let x = imgX0;
  imgs.forEach((p, i) => {
    const imgW = imgH * aspects[i];
    if (fs.existsSync(p)) {
      s.addShape(pres.shapes.RECTANGLE, { x: x - 0.04, y: y0 - 0.04, w: imgW + 0.08, h: imgH + 0.08, fill: { color: T.surface_sunk }, line: { color: T.line, width: 0.75 }, shadow: makeShadow() });
      s.addImage({ path: p, x, y: y0, w: imgW, h: imgH });
    }
    const cap = (d.image_captions || [])[i];
    if (cap) s.addText(cap, { x, y: y0 + imgH + 0.06, w: imgW, h: 0.2, margin: 0, align: "center", fontSize: 9, color: T.muted, fontFace: T.font_body });
    x += imgW + imgGap;
  });
  assertFits(d.label, y0 + imgH + 0.26);
  chrome(s);
};

// Три шага со стрелками и номерами (integration / «как проходит»)
LAYOUTS.steps = (d) => {
  const s = pres.addSlide();
  s.background = { color: T.paper };
  label(s, d.label);
  const hb = headline(s, d.headline);
  const y0 = intro(s, hb, d.intro);
  const n = d.steps.length;
  const arrowW = 0.34, gap = 0.16;
  const cw = (CW - (n - 1) * (arrowW + 2 * gap)) / n;
  const pad = 0.2;
  let titleSize = 13, textSize = 11;
  const footerSize = 11;
  const hasFooter = !!(d.footer && d.footer.trim());
  const footerH = hasFooter ? textH(d.footer, footerSize, CW) + 0.05 : 0;
  const NUM = 0.5;
  const steps = d.steps.map((it) => ({ title: it.title, text: it.text }));
  const need = () => Math.max(...steps.map((it) => 2 * pad + NUM + 0.12 + titledH(it, cw - 2 * pad, titleSize, textSize) + 0.08)) + 0.1;
  const avail = SAFE_BOTTOM - y0 - (hasFooter ? 0.2 + footerH : 0);
  while (need() > avail && textSize > 9.5) { textSize -= 0.5; titleSize = Math.max(11.5, titleSize - 0.25); }
  const cardH = Math.min(need(), avail);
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
  let bottom = y0 + cardH;
  if (hasFooter) {
    const fy = y0 + cardH + 0.2;
    text(s, d.footer, M, fy, CW, footerSize, { bold: true, color: T.primary_deep });
    bottom = fy + footerH;
  }
  assertFits(d.label, bottom);
  chrome(s);
};

// Два блока с иконками и верхним акцентом + подпись (payment / «роли»)
LAYOUTS.two_modes = (d) => {
  const s = pres.addSlide();
  s.background = { color: T.paper };
  label(s, d.label);
  const hb = headline(s, d.headline);
  const y0 = intro(s, hb, d.intro);
  const gap = 0.3, pad = 0.24;
  const mw = (CW - gap) / 2;
  const titleSize = 15;
  let ts = 12.5;
  const footerSize = 11;
  const hasFooter = !!(d.footer && d.footer.trim());
  const footerH = hasFooter ? textH(d.footer, footerSize, CW) + 0.05 : 0;
  const need = (sz) => Math.max(...d.modes.map((m) => iconCardH(m, mw, titleSize, sz, pad))) + 0.1;
  const reserve = hasFooter ? 0.22 + footerH : 0;
  while (need(ts) + reserve > SAFE_BOTTOM - y0 && ts > 10) ts -= 0.5;
  const mH = Math.min(need(ts), SAFE_BOTTOM - y0 - reserve);
  d.modes.forEach((m, i) => iconCard(s, m, M + i * (mw + gap), y0, mw, mH, { titleSize, textSize: ts, pad, accent: i === 0 ? T.give : T.primary, accentSide: "top" }));
  let bottom = y0 + mH;
  if (hasFooter) {
    const fy = y0 + mH + 0.22;
    text(s, d.footer, M, fy, CW, footerSize);
    bottom = fy + footerH;
  }
  assertFits(d.label, bottom);
  chrome(s);
};

// QR-коды на сторы
LAYOUTS.qr = (d) => {
  const s = pres.addSlide();
  s.background = { color: T.paper };
  label(s, d.label);
  const hb = headline(s, d.headline);
  const ib = text(s, d.intro, M, hb + 0.12, CW, 12.5, { color: T.muted });
  const y0 = ib + 0.25;
  const footerSize = 11;
  const footerH = textH(d.footer, footerSize, CW) + 0.05;
  const gap = 0.5;
  const n = d.qrs.length;
  const cw = (CW - gap * (n - 1)) / n;
  const cardH = SAFE_BOTTOM - y0 - 0.22 - footerH;
  const qrSize = Math.min(cardH - 1.1, 2.1);
  d.qrs.forEach((q, i) => {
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
  text(s, d.footer, M, fy, CW, footerSize);
  assertFits(d.label, fy + footerH);
  chrome(s);
};

// Следующий шаг (тёмный, бренд-роза, кликабельные плашки-ссылки)
LAYOUTS.cta = (d) => {
  const s = pres.addSlide();
  s.background = { color: T.primary_deep };
  label(s, d.label, { dark: true });
  icon(s, d.icon, d.icon_color || T.on_deep_accent, W - M - 1.1, 0.75, 1.1);
  const hb = headline(s, d.headline, { y: 0.85, maxSize: 32, color: T.on_deep, w: CW - 1.5 });
  s.addShape(pres.shapes.RECTANGLE, { x: M, y: hb + 0.08, w: 1.2, h: 0.05, fill: { color: T.on_deep_accent }, line: { color: T.on_deep_accent, width: 0 } });
  const bSize = fitSize(d.body, 16, CW, 1.5, 13);
  const bb = text(s, d.body, M, hb + 0.35, CW, bSize, { color: T.on_deep, paraSpace: 6 });
  const links = d.links || [];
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
  // Юридическая строка — под плашками, а не на фиксированной высоте: при длинном body плашки
  // съезжают вниз и текст ложился на них.
  const legalY = Math.max(4.75, ly + lh + 0.14);
  const legalB = text(s, d.legal, M, legalY, CW, 9, { color: T.on_deep_muted, italic: true });
  assertFits(d.label, legalB);
  chrome(s, { dark: true });
};

// Вопросы: две колонки × N
LAYOUTS.faq = (d) => {
  const s = pres.addSlide();
  s.background = { color: T.paper };
  label(s, d.label);
  const hb = headline(s, d.headline);
  const y0 = hb + 0.25;
  const cols = 2, gap = 0.4;
  const cw = (CW - gap) / cols;
  const items = d.items;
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
  assertFits(d.label, y0 + rows * bh + (rows - 1) * 0.16);
  chrome(s);
};

// ── сборка по порядку из content.json ──────────────────────────────────────────
// Раскладка по умолчанию — из ключа слайда (совместимо с ключами магазинного content.json).
const DEFAULT_LAYOUT = {
  title: "title", offer: "two_cols", benefits: "grid", rules: "grid", retention: "three_cols",
  scale: "dark_three", card: "screens", integration: "steps", payment: "two_modes",
  download: "qr", next: "cta", faq: "faq",
};
const order = content.order || Object.keys(S);
for (const key of order) {
  const d = S[key];
  if (!d) { console.warn(`⚠️  в slides нет ключа «${key}» из order`); continue; }
  const layout = d.layout || DEFAULT_LAYOUT[key];
  if (!LAYOUTS[layout]) { console.warn(`⚠️  слайд «${key}»: неизвестная раскладка «${layout}»`); continue; }
  LAYOUTS[layout](d);
}

pres.writeFile({ fileName: outputPath }).then((f) => console.log("written:", f));
