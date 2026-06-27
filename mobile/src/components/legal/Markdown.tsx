import { Fragment } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { color, font } from '../../theme';

/**
 * A deliberately small Markdown renderer for the legal docs (no new dependency, per the
 * package.json constraint). Handles the subset legal copy actually uses: ATX headings
 * (`#`/`##`/`###`), `- ` bullets, blank-line-separated paragraphs, and inline `**bold**`.
 * Anything else renders as plain text — safe degradation, never a crash.
 */

type Block =
  | { kind: 'h1' | 'h2' | 'h3' | 'p'; text: string }
  | { kind: 'li'; text: string };

function parse(md: string): Block[] {
  const blocks: Block[] = [];
  let para: string[] = [];

  const flush = () => {
    if (para.length > 0) {
      blocks.push({ kind: 'p', text: para.join(' ') });
      para = [];
    }
  };

  for (const raw of md.split('\n')) {
    const line = raw.trimEnd();
    if (line.trim() === '') {
      flush();
      continue;
    }
    if (line.startsWith('### ')) {
      flush();
      blocks.push({ kind: 'h3', text: line.slice(4) });
    } else if (line.startsWith('## ')) {
      flush();
      blocks.push({ kind: 'h2', text: line.slice(3) });
    } else if (line.startsWith('# ')) {
      flush();
      blocks.push({ kind: 'h1', text: line.slice(2) });
    } else if (line.startsWith('- ') || line.startsWith('* ')) {
      flush();
      blocks.push({ kind: 'li', text: line.slice(2) });
    } else {
      para.push(line.trim());
    }
  }
  flush();
  return blocks;
}

/** Splits a string on `**bold**` runs into styled <Text> segments. */
function Inline({ text }: { text: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g).filter((p) => p !== '');
  return (
    <>
      {parts.map((part, i) => {
        const bold = part.startsWith('**') && part.endsWith('**');
        return (
          <Text key={i} style={bold ? styles.bold : undefined}>
            {bold ? part.slice(2, -2) : part}
          </Text>
        );
      })}
    </>
  );
}

export function Markdown({ body }: { body: string }) {
  const blocks = parse(body);
  return (
    <View>
      {blocks.map((b, i) => {
        if (b.kind === 'li') {
          return (
            <View key={i} style={styles.liRow}>
              <Text style={styles.bullet}>•</Text>
              <Text style={styles.li}>
                <Inline text={b.text} />
              </Text>
            </View>
          );
        }
        const style =
          b.kind === 'h1' ? styles.h1 : b.kind === 'h2' ? styles.h2 : b.kind === 'h3' ? styles.h3 : styles.p;
        return (
          <Fragment key={i}>
            <Text style={style}>
              <Inline text={b.text} />
            </Text>
          </Fragment>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  h1: { fontFamily: font.bold, fontSize: 22, lineHeight: 28, color: color.ink, marginTop: 18, marginBottom: 8 },
  h2: { fontFamily: font.bold, fontSize: 18, lineHeight: 24, color: color.ink, marginTop: 16, marginBottom: 6 },
  h3: { fontFamily: font.semibold, fontSize: 16, lineHeight: 22, color: color.ink, marginTop: 12, marginBottom: 4 },
  p: { fontFamily: font.regular, fontSize: 15, lineHeight: 23, color: color.ink, marginBottom: 10 },
  bold: { fontFamily: font.semibold },
  liRow: { flexDirection: 'row', gap: 8, marginBottom: 6, paddingRight: 4 },
  bullet: { fontFamily: font.regular, fontSize: 15, lineHeight: 23, color: color.muted },
  li: { flex: 1, fontFamily: font.regular, fontSize: 15, lineHeight: 23, color: color.ink },
});
