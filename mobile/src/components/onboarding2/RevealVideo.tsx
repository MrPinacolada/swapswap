/**
 * Видео образа поверх кадра, на раскрытии и на «Сегодня» (`08-wave1-spec.md` §2.5): без звука, не
 * мешает чужому звуку, играет по кругу (владелец 29.10: один проигрыш и стоп-кадр выглядел как зависшее видео). При
 * reduce motion само не стартует. Рендерится
 * только при `nativeVideo != null` — хук плеера живёт внутри, чтобы порядок хуков экрана не зависел
 * от сборки.
 */
import { useEffect } from 'react';
import { AppState, StyleSheet } from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';

import { nativeVideo } from '../../lib/nativeVideo';

export function RevealVideo({ url }: { url: string }) {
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
    // Уход приложения в фон ставит плеер на паузу, а обратно сам он не стартует: после «Поделиться»
    // или выхода в другое приложение видео оставалось стоять (владелец 04.11).
    const sub = AppState.addEventListener('change', (state) => {
      if (state === 'active') player.play();
    });
    return () => sub.remove();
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
