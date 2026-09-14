import { createIconSet } from '@expo/vector-icons';

/**
 * Иконки Phosphor, вес regular: штрих 1.5pt на 24pt.
 *
 * ЛИЦЕНЗИЯ: Phosphor Icons, пакет @phosphor-icons/web 2.1.2, MIT, Copyright (c) 2020-2021
 * Phosphor Icons. Текст и происхождение: ../assets/Phosphor.LICENSE.txt, реестр:
 * mobile/THIRD_PARTY_NOTICES.md. Гейт license-engineer 2026-09-14: approve с условием, что
 * уведомление едет в name-таблице самого TTF (скрипт сабсета это делает). Имя «Phosphor» в
 * маркетинге и описаниях в сторах не использовать: MIT товарный знак не передаёт.
 *
 * Одна коллекция на весь таб-бар (owner 2026-09-14: «иконки пересмотреть, чтобы все были из
 * одной коллекции»): до этого бар собирался из Ionicons и MaterialCommunityIcons, и диагноз
 * «приложение читается как ИИ» (2026-09-12, рычаг 6) назвал глифы @expo/vector-icons тем, что
 * вайбкодер узнаёт как дефолт Expo.
 *
 * Шрифт это САБСЕТ: из Phosphor.ttf (477 КБ, 1530 глифов) вырезан 71 глиф (22 КБ), см.
 * `scripts/phosphor-subset.py`. Карта глифов ниже обязана совпадать с сабсетом: имя, которого нет
 * в шрифте, отрисуется пустым квадратом. Добавляя иконку, добавь её и в скрипт, и сюда.
 *
 * Грузится в App.tsx через `useFonts` вместе с Unbounded/Golos, поэтому к первому кадру уже на
 * месте; третий аргумент createIconSet страхует на случай использования до загрузки.
 */
export const PHOSPHOR_GLYPHS = {
  cards: 0xe0f8,
  heart: 0xe2a8,
  'coat-hanger': 0xe7fe,
  user: 0xe4c2,
  plus: 0xe3d4,
  't-shirt': 0xe670,
  x: 0xe4f6,
  check: 0xe182,
  'caret-left': 0xe138,
  'caret-right': 0xe13a,
  'caret-down': 0xe136,
  'caret-up': 0xe13c,
  'arrow-left': 0xe058,
  'arrow-right': 0xe06c,
  'dots-three': 0xe1fe,
  'dots-three-vertical': 0xe208,
  'sliders-horizontal': 0xe434,
  funnel: 0xe266,
  'magnifying-glass': 0xe30c,
  camera: 0xe10e,
  image: 0xe2ca,
  images: 0xe836,
  'share-network': 0xe408,
  info: 0xe2ce,
  'chat-circle': 0xe168,
  bell: 0xe0ce,
  'map-pin': 0xe316,
  gift: 0xe276,
  sparkle: 0xe6a2,
  tag: 0xe478,
  trash: 0xe4a6,
  'pencil-simple': 0xe3b4,
  'arrow-counter-clockwise': 0xe038,
  'bookmark-simple': 0xe0ea,
  house: 0xe2c2,
  storefront: 0xe470,
  handbag: 0xe29c,
  dress: 0xea7e,
  hoodie: 0xecd0,
  pants: 0xec88,
  sneaker: 0xe80c,
  scissors: 0xeae0,
  ruler: 0xe6b8,
  'shopping-bag': 0xe416,
  'user-circle': 0xe4c4,
  'squares-four': 0xe464,
  stack: 0xe466,
  eye: 0xe220,
  'eye-slash': 0xe224,
  lock: 0xe2fa,
  'warning-circle': 0xe4e2,
  question: 0xe3e8,
  star: 0xe46a,
  copy: 0xe1ca,
  link: 0xe2e2,
  phone: 0xe3b8,
  'envelope-simple': 0xe218,
  'paper-plane-tilt': 0xe398,
  'arrow-up-right': 0xe092,
  lightning: 0xe2de,
  sun: 0xe472,
  moon: 0xe330,
  clock: 0xe19a,
  calendar: 0xe108,
  minus: 0xe32a,
  'arrows-left-right': 0xe0a0,
  'arrows-clockwise': 0xe094,
  swap: 0xe83c,
  'hand-heart': 0xe810,
  smiley: 0xe436,
  baby: 0xe774,
} as const;

export type PhosphorName = keyof typeof PHOSPHOR_GLYPHS;

export const PHOSPHOR_FONT = require('../assets/Phosphor.ttf');

export const Phosphor = createIconSet(PHOSPHOR_GLYPHS, 'Phosphor', PHOSPHOR_FONT);
