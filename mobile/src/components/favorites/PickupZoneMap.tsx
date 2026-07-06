import { StyleSheet, Text, View } from 'react-native';
import { Circle, Yamap } from 'react-native-yamap-plus';

import { color, font, radius } from '../../theme';

interface Props {
  approxLat: number;
  approxLon: number;
  radiusM: number;
}

/**
 * B-55: the receiver-side «примерно здесь» zone. Isolated in its own module because it statically
 * imports `react-native-yamap-plus` (which crashes Expo Go on import) — callers must `require()` it
 * lazily behind MAPS_ENABLED (see src/lib/maps.ts). The centre here is the SERVER-obfuscated point
 * (shifted off the true address), so this map never reveals the giver's exact spot.
 */
export function PickupZoneMap({ approxLat, approxLon, radiusM }: Props) {
  return (
    <View style={styles.wrap}>
      <View style={styles.map}>
        <Yamap
          style={StyleSheet.absoluteFill}
          interactiveDisabled
          initialRegion={{ lat: approxLat, lon: approxLon, zoom: 14.5 }}
        >
          <Circle
            center={{ lat: approxLat, lon: approxLon }}
            radius={radiusM}
            fillColor="rgba(168,66,95,0.14)"
            strokeColor={color.accentDeep}
            strokeWidth={2}
          />
        </Yamap>
      </View>
      <Text style={styles.caption}>Примерно здесь · точный адрес договоритесь в чате</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: 6 },
  map: {
    height: 160,
    borderRadius: radius.lg,
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
  },
  caption: { fontFamily: font.regular, fontSize: 13, color: color.muted },
});
