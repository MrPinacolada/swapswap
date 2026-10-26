/**
 * Ждём примерку входа (`08-wave1-spec.md` §2.4): сокет `look:tryon_*` — основной сигнал, опрос
 * `GET /onboarding/state` — страховка (`poll_after_ms`: 3 с первые 30 с, потом 8 с; в фоне не
 * опрашиваем; стоп на конечном статусе или через 5 мин от старта попытки). Сбой с правом на повтор —
 * просим сервер повторить (`POST /onboarding/tryon`), грант заново не берётся.
 */
import { useEffect, useRef } from 'react';
import { AppState } from 'react-native';

import { startOnboardingTryon } from '../../api/onboarding';
import { useAuth } from '../../store/auth';
import { useOnboarding2 } from '../../store/onboarding2';
import type { OnboardingTryon } from '../../types/onboarding';
import { nativeVideo } from '../../lib/nativeVideo';
import { onWsMessage } from '../../ws/socket';

const WATCH_MS = 5 * 60_000;

/** Кадр готов, видео ещё снимается: вход ждёт его (владелец 26.10: видео — эффект входа). Без
 *  нативного модуля видео не показать — тогда не ждём. */
export function videoPending(t: OnboardingTryon | null | undefined): boolean {
  return (
    t != null &&
    t.status === 'ready' &&
    nativeVideo != null &&
    (t.video_status === 'queued' || t.video_status === 'rendering')
  );
}

export function isTerminal(t: OnboardingTryon | null | undefined): boolean {
  if (t == null) return true;
  if (t.status === 'ready' || t.status === 'partial' || t.status === 'consent_missing') return true;
  return t.status === 'failed' && !t.can_retry;
}

export function useTryonWatch(): void {
  const state = useOnboarding2((s) => s.state);
  const refresh = useOnboarding2((s) => s.refresh);
  const tryon = state?.tryon ?? null;
  const lookId = tryon?.look_id ?? null;
  const pollAfter = state?.poll_after_ms ?? null;
  const retriedFor = useRef<number | null>(null);

  // Сокет: любое событие примерки этого образа — перечитать состояние.
  useEffect(() => {
    if (lookId == null) return;
    return onWsMessage((msg) => {
      const ours = Number(msg.look_id) === lookId;
      if (typeof msg.type === 'string' && (msg.type.startsWith('look:tryon_') || msg.type === 'look:video_ready') && ours) {
        void refresh();
      }
    });
  }, [lookId, refresh]);

  // Опрос-страховка: только на переднем плане и не дольше 5 минут от старта этой попытки. Окно —
  // от момента, как попытку увидели здесь, а не от `state.started_at`: то — начало всего входа, и
  // после долгой колоды опроса не было вовсе (сверка 25.10). Возврат из фона перечитывает всегда.
  const watchFrom = useRef<{ key: string; at: number } | null>(null);
  useEffect(() => {
    const video = videoPending(tryon);
    if (pollAfter == null || (isTerminal(tryon) && !video)) return;
    // Видео снимается после кадра: у него своё окно опроса.
    const key = `${lookId}:${tryon?.attempts ?? 0}:${video ? 'video' : 'frame'}`;
    if (watchFrom.current?.key !== key) watchFrom.current = { key, at: Date.now() };
    const sub = AppState.addEventListener('change', (s) => {
      if (s === 'active') void refresh();
    });
    let timer: ReturnType<typeof setTimeout> | null = null;
    if (Date.now() - watchFrom.current.at <= WATCH_MS) {
      const arm = () => {
        if (timer) clearTimeout(timer);
        timer = setTimeout(() => {
          if (AppState.currentState === 'active') void refresh();
          else arm();
        }, pollAfter);
      };
      arm();
    }
    return () => {
      if (timer) clearTimeout(timer);
      sub.remove();
    };
  }, [pollAfter, tryon, lookId, refresh]);

  // Сбой с правом на повтор: один запрос на каждую попытку.
  useEffect(() => {
    if (tryon?.status !== 'failed' || !tryon.can_retry) return;
    if (retriedFor.current === tryon.attempts) return;
    retriedFor.current = tryon.attempts;
    startOnboardingTryon()
      .then(() => refresh())
      .catch(() => undefined);
  }, [tryon?.status, tryon?.can_retry, tryon?.attempts, refresh]);

  // Отозвано согласие посреди примерки — к экрану согласий.
  useEffect(() => {
    if (tryon?.status === 'consent_missing') useAuth.getState().setConsentRequired(true);
  }, [tryon?.status]);
}
