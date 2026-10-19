/**
 * Ждём примерку входа (`08-wave1-spec.md` §2.4): сокет `look:tryon_*` — основной сигнал, опрос
 * `GET /onboarding/state` — страховка (`poll_after_ms`: 3 с первые 30 с, потом 8 с; в фоне не
 * опрашиваем; стоп на конечном статусе или через 5 мин от `started_at`). Сбой с правом на повтор —
 * просим сервер повторить (`POST /onboarding/tryon`), грант заново не берётся.
 */
import { useEffect, useRef } from 'react';
import { AppState } from 'react-native';

import { startOnboardingTryon } from '../../api/onboarding';
import { useAuth } from '../../store/auth';
import { useOnboarding2 } from '../../store/onboarding2';
import type { OnboardingTryon } from '../../types/onboarding';
import { onWsMessage } from '../../ws/socket';

const WATCH_MS = 5 * 60_000;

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
      if (typeof msg.type === 'string' && msg.type.startsWith('look:tryon_') && Number(msg.look_id) === lookId) {
        void refresh();
      }
    });
  }, [lookId, refresh]);

  // Опрос-страховка: только на переднем плане и не дольше 5 минут от старта примерки.
  useEffect(() => {
    if (pollAfter == null || isTerminal(tryon)) return;
    const started = state?.started_at ? Date.parse(state.started_at) : Date.now();
    if (Date.now() - started > WATCH_MS) return;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const arm = () => {
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => {
        if (AppState.currentState === 'active') void refresh();
        else arm();
      }, pollAfter);
    };
    arm();
    const sub = AppState.addEventListener('change', (s) => {
      if (s === 'active') void refresh();
    });
    return () => {
      if (timer) clearTimeout(timer);
      sub.remove();
    };
  }, [pollAfter, tryon, state?.started_at, refresh]);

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
