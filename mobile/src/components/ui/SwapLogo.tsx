import { StyleSheet, Text, useWindowDimensions, View } from 'react-native';

import { color, font, space } from '../../theme';

// B-43: static «swap swap» wordmark — two stacked SWAPs (ink + deep-rose), Unbounded (font.display),
// same as the landing. Bottom word nudged right by 0.16em (landing's sw--b margin-left). Unbounded
// ExtraBold is wide, so each word auto-fits the width MINUS the stagger — the shifted bottom «P» can
// never clip. LH above the cap height → no vertical clip; tight vertical stack via negative marginTop.
const SIZE = 60;
const LH = 68; // line box above cap height — no vertical clip
const OVERLAP = -18; // pull the 2nd SWAP up for a tight stacked wordmark
const STAGGER = Math.round(SIZE * 0.16); // landing's sw--b margin-left: 0.16em

export function SwapLogo() {
  const { width } = useWindowDimensions();
  const boxW = Math.max(160, width - space.gutter * 2 - STAGGER - 2);
  return (
    <View style={styles.wrap} accessibilityRole="image" accessibilityLabel="SWAP">
      <Text
        numberOfLines={1}
        adjustsFontSizeToFit
        minimumFontScale={0.6}
        style={[styles.word, styles.a, { width: boxW }]}
      >
        SWAP
      </Text>
      <Text
        numberOfLines={1}
        adjustsFontSizeToFit
        minimumFontScale={0.6}
        style={[styles.word, styles.b, { width: boxW }]}
      >
        SWAP
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { alignItems: 'flex-start' },
  word: {
    fontFamily: font.display,
    fontSize: SIZE,
    lineHeight: LH,
    letterSpacing: -2.7,
    textTransform: 'uppercase',
    textAlign: 'center',
  },
  a: { color: color.ink },
  b: { color: color.accentDeep, marginTop: OVERLAP, marginLeft: STAGGER },
});
