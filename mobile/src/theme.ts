/**
 * SWAP design tokens for React Native — hand-mirror of /DESIGN.md (+ frontend-landing
 * tokens.css). No shared package: when tokens.css changes, update this file in the SAME PR.
 * RN has no CSS vars / clamp() / color-mix() — tints are precomputed, scale is fixed.
 */
import { Platform } from 'react-native';
import type { TextStyle, ViewStyle } from 'react-native';

export const color = {
  bg: '#f4ebef', // пудрово-розовая бумага (НЕ крем)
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
  accent: '#d2718e', // роза «беру»
  accentDeep: '#a8425f',
  accentTint: '#f3dde4', // ≈ accent 20% — precomputed
  onAccent: '#272128',
  line: '#e6d6dc',
  onDeep: '#f4efe4',
  onDeepMuted: '#d6b9c4',
  onDeepAccent: '#f5c6a6',
  btnBg: '#232323', // primary-кнопка (графит, не бренд)
  btnBgHover: '#383838',
  white: '#ffffff',
} as const;

export const radius = { sm: 12, md: 16, lg: 20, xl: 24, btn: 13, pill: 999, block: 32 } as const;

export const space = { xs: 4, sm: 8, md: 16, lg: 24, xl: 40, gutter: 20 } as const;

export const dur = { d1: 180, d2: 320, d3: 520 } as const;
/** ease-out-expo (matches landing --ease-out). Use as Reanimated `Easing.bezier(...easeOut)`. */
export const easeOut = [0.16, 1, 0.3, 1] as const;

/** Font families — load via expo-font before use; until then RN falls back to system. */
export const font = { display: 'Unbounded', body: 'GolosText' } as const;

/** Fixed type scale for mobile (the web clamp() collapses to these). */
export const type = {
  display: { fontFamily: font.display, fontWeight: '800', letterSpacing: -1.5 } as TextStyle,
  h2: {
    fontFamily: font.body,
    fontWeight: '700',
    fontSize: 24,
    lineHeight: 28,
    letterSpacing: -0.4,
    color: color.ink,
  } as TextStyle,
  h3: { fontFamily: font.body, fontWeight: '600', fontSize: 18, lineHeight: 24, color: color.ink } as TextStyle,
  body: { fontFamily: font.body, fontWeight: '400', fontSize: 16, lineHeight: 24, color: color.ink } as TextStyle,
  label: { fontFamily: font.body, fontWeight: '600', fontSize: 13 } as TextStyle,
  micro: { fontFamily: font.body, fontWeight: '400', fontSize: 13, color: color.muted } as TextStyle,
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

export const theme = { color, radius, space, dur, easeOut, font, type, shadow } as const;
export type Theme = typeof theme;
