/**
 * SWAP design tokens for React Native — hand-mirror of /DESIGN.md (+ frontend-landing
 * tokens.css). No shared package: when tokens.css changes, update this file in the SAME PR.
 * RN has no CSS vars / clamp() / color-mix() — tints are precomputed, scale is fixed.
 */
import { Platform } from 'react-native';
import type { TextStyle, ViewStyle } from 'react-native';

export const color = {
  bg: '#f4ebef', // пудрово-розовая бумага (НЕ крем)
  // Фон НАТИВНОГО сплэша. Зеркалит `expo-splash-screen.backgroundColor` из app.json и обязан
  // меняться ВМЕСТЕ с ним: значение впекается в сборку, JS его оттуда не читает. Нужен ровно
  // одному месту — оверлею применения OTA (`components/update/OtaReloadHost`), который рисует
  // тот же кадр, что и сплэш, и на стыке перезагрузки обязан совпасть с ним пиксель в пиксель.
  // Со сборки 0.1.2 равен `bg`: сплэш перестал выпадать из палитры (иконка и JS-сплэш на `bg`),
  // и цепочка «нативный сплэш → оверлей → JS-сплэш» стала одноцветной.
  splashBg: '#f4ebef',
  // Фон сплэша линий ДО 0.1.2 (сборки 0.1.0 и 0.1.1, D-148). Один OTA-бандл едет всем линиям, а
  // оверлей обязан повторять кадр СВОЕЙ сборки — иначе на старых линиях шов вернётся ровно там,
  // где его убирали. Ветвление по runtimeVersion живёт в `OtaReloadHost`. Снять вместе с
  // токеном, когда линии 0.1.0/0.1.1 перестанут получать OTA.
  splashBgLegacy: '#F7E0DE',
  surface: '#fdf7f9',
  surfaceSunk: '#ece0e5',
  ink: '#272128',
  muted: '#6b5e64',
  primary: '#a84563',
  primaryDeep: '#9b3a57', // drenched-блок «Баллы», лого
  primarySoft: '#d29bab',
  give: '#4a6b54', // зелёный — ТОЛЬКО «отдаю»
  giveDeep: '#2f5e4e',
  giveTint: '#e3e9e3', // ≈ color-mix(give 15%) — precomputed
  // «беру»-роза: медиум #d2718e — take-элементы, границы, точки. B-44 (owner): текст в ЗАЛИТЫХ
  // роз-чипах — белый; чтобы держать контраст, такие чипы заливаются primaryDeep (#9b3a57, ≥6.5:1),
  // не медиум-accent. accentTint (светлая) остаётся с accentDeep-текстом.
  accent: '#d2718e', // роза «беру» (исходная)
  accentDeep: '#a8425f', // глубокая роза для accent-ТЕКСТА (на светлом/accentTint)
  accentTint: '#f3dde4', // ≈ accent 20% — precomputed
  onAccent: '#ffffff', // B-44: белый текст на залитых роз-чипах (фон primaryDeep)
  line: '#e6d6dc',
  onDeep: '#f4efe4',
  onDeepMuted: '#d6b9c4',
  onDeepAccent: '#f5c6a6',
  btnBg: '#232323', // primary-кнопка (графит, не бренд)
  btnBgHover: '#383838',
  white: '#ffffff',
  danger: '#b23a48', // зеркало --danger из tokens.css (деструктивные действия: блокировка D-63)
  // Фон полноэкранных фото-поверхностей (кроппер аватара, просмотр кадра из чата). ЧИСТЫЙ
  // чёрный, а не бренд-ink: любой тонированный фон подкрашивает восприятие цвета самой вещи,
  // а на этих экранах кадр — единственное, что должно быть видно. В палитре бренда его нет
  // сознательно — это утилитарная поверхность, не бренд-поверхность.
  photoBackdrop: '#000000',
} as const;

export const radius = { sm: 12, md: 16, lg: 20, xl: 24, btn: 13, pill: 999, block: 32 } as const;

export const space = { xs: 4, sm: 8, md: 16, lg: 24, xl: 40, gutter: 20 } as const;

/**
 * Семантическая шкала слоёв. DESIGN.md её описывает, а мобильное зеркало до сих пор не имело —
 * отсюда россыпь сырых zIndex по восьми файлам и три жильца в одной верхней полосе без хозяина.
 * Верх экрана делят трое, и порядок между ними — решение, а не случайность: статус связи важнее
 * обучающей подсказки, но транзиентный тост (ответ на ДЕЙСТВИЕ человека) важнее фонового статуса.
 */
export const z = { deck: 5, dock: 15, dockTop: 20, hint: 40, connectivity: 45, toast: 50 } as const;

export const dur = { d1: 180, d2: 320, d3: 520 } as const;
/** ease-out-expo (matches landing --ease-out). Use as Reanimated `Easing.bezier(...easeOut)`. */
export const easeOut = [0.16, 1, 0.3, 1] as const;

/** Font families (loaded by App via @expo-google-fonts). RN encodes weight in the FILE,
 * so each weight is its own family — set fontFamily, not fontWeight. */
export const font = {
  display: 'Unbounded_800ExtraBold', // wordmark / mega numbers
  regular: 'GolosText_400Regular',
  medium: 'GolosText_500Medium',
  semibold: 'GolosText_600SemiBold',
  bold: 'GolosText_700Bold',
} as const;

/** Fixed type scale for mobile (the web clamp() collapses to these). */
export const type = {
  display: { fontFamily: font.display, letterSpacing: -1 } as TextStyle,
  // Screen titles in the wide geometric display — the graphic spine of the app (Unbounded ships Cyrillic).
  screen: { fontFamily: font.display, fontSize: 21, lineHeight: 26, letterSpacing: -0.6, color: color.ink } as TextStyle,
  h2: { fontFamily: font.bold, fontSize: 24, lineHeight: 28, letterSpacing: -0.4, color: color.ink } as TextStyle,
  h3: { fontFamily: font.semibold, fontSize: 18, lineHeight: 24, color: color.ink } as TextStyle,
  body: { fontFamily: font.regular, fontSize: 16, lineHeight: 24, color: color.ink } as TextStyle,
  label: { fontFamily: font.semibold, fontSize: 13 } as TextStyle,
  micro: { fontFamily: font.regular, fontSize: 13, color: color.muted } as TextStyle,
} as const;

/** Soft rose-tinted elevation (DESIGN.md). iOS shadow* + Android elevation. */
export const shadow = {
  card: Platform.select<ViewStyle>({
    ios: {
      shadowColor: '#7c3350',
      shadowOpacity: 0.18,
      shadowRadius: 16,
      shadowOffset: { width: 0, height: 8 },
    },
    android: { elevation: 3 },
    default: {},
  }),
  float: Platform.select<ViewStyle>({
    ios: {
      shadowColor: '#7c3350',
      shadowOpacity: 0.28,
      shadowRadius: 28,
      shadowOffset: { width: 0, height: 14 },
    },
    android: { elevation: 12 },
    default: {},
  }),
} as const;

export const theme = { color, radius, space, z, dur, easeOut, font, type, shadow } as const;
export type Theme = typeof theme;
