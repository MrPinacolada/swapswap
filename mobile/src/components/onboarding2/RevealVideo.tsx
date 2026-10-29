/**
 * Видео первого образа поверх кадра (`08-wave1-spec.md` §2.5): без звука, не мешает чужому звуку,
 * играет по кругу (владелец 29.10: один проигрыш и стоп-кадр выглядел как зависшее видео). При
 * reduce motion само не стартует. Рендерится
 * только при `nativeVideo != null` — хук плеера живёт внутри, чтобы порядок хуков экрана не зависел
 * от сборки.
 */
import { useEffect } from 'react';
import { StyleSheet } from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';

import { nativeVideo } from '../../lib/nativeVideo';

export function RevealVideo({ url, onPlay }: { url: string; onPlay?: () => void }) {
  const video = nativeVideo!;
  const reduce = useReducedMotion();
  const player = video.useVideoPlayer(url, (p) => {
    p.muted = true;
    p.loop = true;
    p.audioMixingMode = 'mixWithOthers';
  });
  useEffect(() => {
    if (reduce) return;
    player.play();
    onPlay?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [player, reduce]);
  return (
    <video.VideoView
      player={player}
      style={StyleSheet.absoluteFill}
      contentFit="cover"
      nativeControls={false}
      allowsPictureInPicture={false}
    />
  );
}
