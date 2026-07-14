import { Component, type ErrorInfo, type ReactNode } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { reportClient } from '../../lib/clientLog';
import { color, font, space } from '../../theme';
import { Button } from './Button';

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
}

/**
 * QS-L18 (B-65): top-level safety net. An uncaught render throw unmounts the whole RN tree (blank
 * app) with no recovery in a production build. This catches it and shows an on-brand fallback with a
 * retry that clears the error state (a re-render often recovers once the offending state has moved).
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // Bug #1: render-краши долетают до бэка (POST /client-logs) — прод-APK иначе нем.
    reportClient(
      'error',
      `RENDER ${error.name}: ${error.message}\n${info.componentStack ?? ''}`,
    );
  }

  private reset = (): void => this.setState({ hasError: false });

  render(): ReactNode {
    if (!this.state.hasError) return this.props.children;
    return (
      <View style={styles.root}>
        <Text style={styles.title}>Что-то пошло не так</Text>
        <Text style={styles.body}>Попробуй ещё раз — вещи никуда не денутся.</Text>
        <Button label="Перезапустить" onPress={this.reset} style={styles.cta} />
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
