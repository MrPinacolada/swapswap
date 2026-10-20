import { Pressable, StyleSheet, Text } from 'react-native';

import { safeNavigate } from '../../lib/safeNavigate';
import { useSafeNavigation } from '../../navigation/useSafeNavigation';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import type { LegalSlug } from '../../types/legal';

interface Props {
  slug: LegalSlug;
  label: string;
}

/** A tappable legal-doc link — underlined rose text, opens the reader (LegalDocScreen).
 * Standalone meaning in the label (no «тут»/«здесь») so screen readers announce it in context.
 *
 * ПОЧЕМУ НЕ `useNavigation()` (инцидент 02.09.2026, прод, Android). Ссылка — самый переносимый
 * лист в приложении: её роняют в согласия, в шторки, в модалки, куда угодно, где надо сослаться
 * на документ. Внутри `BottomSheetModal` навигационного контекста НЕТ (содержимое шторки
 * телепортируется порталом наружу навигатора — разбор в `lib/safeNavigate.ts`), и `useNavigation`
 * там не «возвращает пусто», а бросает прямо в рендере. 02.09 такая ссылка стояла в праймере
 * уведомлений: человек опубликовал вещь, поднялась шторка — и корневой ErrorBoundary снял ВСЁ
 * дерево, четыре перезапуска подряд, сессия кончилась. Открыть юрдокумент — не та задача, ради
 * которой можно потерять экран: берём навигацию безопасно, при отсутствии контекста идём через
 * общий `navigationRef`, а если и его нет — говорим об этом тостом и живём дальше. */
export function LegalLink({ slug, label }: Props) {
  const nav = useSafeNavigation();
  const open = () => {
    if (safeNavigate(nav, 'LegalDoc', { slug })) return;
    // Молчаливый мёртвый тап хуже отказа: человек жмёт «Политика конфиденциальности» ПЕРЕД тем,
    // как согласиться, и должен понимать, что документ не открылся.
    useToast.getState().show('Не получилось открыть документ. Попробуй ещё раз.');
  };
  return (
    <Pressable hitSlop={6} onPress={open} accessibilityRole="link" accessibilityLabel={label}>
      {({ pressed }) => <Text style={[styles.link, pressed ? styles.pressed : null]}>{label}</Text>}
    </Pressable>
  );
}

/** Ссылка внутри фразы (вход 2.0, холст `Login`: «Согласна на <обработку персональных данных>»).
 *  Вложенный `Text` с `onPress`: тап по ссылке открывает документ, а не переключает галку. */
export function LegalInline({ slug, label }: Props) {
  const nav = useSafeNavigation();
  const open = () => {
    if (safeNavigate(nav, 'LegalDoc', { slug })) return;
    useToast.getState().show('Не получилось открыть документ. Попробуй ещё раз.');
  };
  return (
    <Text onPress={open} accessibilityRole="link" style={styles.inline}>
      {label}
    </Text>
  );
}

const styles = StyleSheet.create({
  inline: { color: color.primaryDeep, textDecorationLine: 'underline' },
  link: {
    fontFamily: font.semibold,
    fontSize: 13,
    lineHeight: 19,
    color: color.primary,
    textDecorationLine: 'underline',
  },
  pressed: { color: color.primaryDeep },
});
