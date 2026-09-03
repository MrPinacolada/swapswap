import { Component, type ErrorInfo, type ReactNode } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import * as Updates from 'expo-updates';

import { reportClient } from '../../lib/clientLog';
import { type CrashLoop, NO_CRASHES, isCrashLoop, noteCrash } from '../../lib/crashLoop';
import { color, font, space } from '../../theme';
import { Button } from './Button';

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  loop: CrashLoop;
  /** Полный перезапуск JS не поднялся (Expo Go, отключённые обновления). Тогда честнее сказать
   *  человеку закрыть приложение руками, чем оставить кнопку, которая ничего не делает. */
  reloadFailed: boolean;
}

/**
 * QS-L18 (B-65): top-level safety net. An uncaught render throw unmounts the whole RN tree (blank
 * app) with no recovery in a production build. This catches it and shows an on-brand fallback with a
 * retry that clears the error state (a re-render often recovers once the offending state has moved).
 *
 * ЗАЩИТА ОТ ПЕТЛИ (инцидент 02.09.2026). «Перезапустить» пересобирает поддерево, но модульное
 * состояние переживает перезапуск — и если краш родом из него, следующий круг приходит через
 * секунду. В логах прода это выглядело как четыре полных старта приложения за пять секунд (все
 * запросы заново, четыре повисших WS) и пять одинаковых ошибок подряд. После трёх крашей в минуту
 * простой повтор больше не предлагаем: остаётся полная перезагрузка JS, которая сбрасывает и
 * модули тоже. Счётчик — в `lib/crashLoop.ts`, там же тесты.
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, loop: NO_CRASHES, reloadFailed: false };

  static getDerivedStateFromError(): Partial<State> {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // Bug #1: render-краши долетают до бэка (POST /client-logs) — прод-APK иначе нем.
    reportClient(
      'error',
      `RENDER ${error.name}: ${error.message}\n${info.componentStack ?? ''}`,
    );
    this.setState((s) => ({ loop: noteCrash(s.loop, Date.now()) }));
  }

  private reset = (): void => this.setState({ hasError: false, reloadFailed: false });

  /** Полный перезапуск JS: единственное, что сбрасывает модульное состояние (сторы, очереди,
   *  сокеты) — то есть ровно то, из-за чего повтор попадает в петлю. */
  private reload = (): void => {
    Updates.reloadAsync().catch(() => this.setState({ reloadFailed: true }));
  };

  render(): ReactNode {
    if (!this.state.hasError) return this.props.children;
    const looping = isCrashLoop(this.state.loop);
    return (
      <View style={styles.root}>
        <Text style={styles.title}>Что-то пошло не так</Text>
        <Text style={styles.body}>
          {looping
            ? 'Приложение падает на одном и том же месте. Перезагрузим его целиком — вещи и баллы никуда не денутся.'
            : 'Попробуй ещё раз — вещи никуда не денутся.'}
        </Text>
        {looping ? (
          <>
            <Button label="Перезагрузить приложение" onPress={this.reload} style={styles.cta} />
            {this.state.reloadFailed ? (
              <Text style={styles.body}>Не вышло. Закрой приложение и открой заново.</Text>
            ) : null}
          </>
        ) : (
          <Button label="Перезапустить" onPress={this.reset} style={styles.cta} />
        )}
      </View>
    );
  }
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: color.bg,
    paddingHorizontal: space.gutter,
    gap: 12,
  },
  title: { fontFamily: font.display, fontSize: 26, color: color.ink, textAlign: 'center' },
  body: { fontFamily: font.regular, fontSize: 15, color: color.muted, textAlign: 'center' },
  cta: { marginTop: 12, alignSelf: 'stretch' },
});
