/**
 * Навигация, которой нельзя дать уронить экран.
 *
 * ЗАЧЕМ. `useNavigation()` из react-navigation не возвращает `undefined` — он БРОСАЕТ
 * («Couldn't find a navigation object»), если ни `NavigationContext`, ни
 * `NavigationContainerRefContext` до компонента не дотянулись. Брошено это прямо в рендере, то
 * есть падает не действие, а весь экран, а с ним — через корневой ErrorBoundary — и всё дерево.
 *
 * Когда контекста может не быть (инцидент 02.09.2026, прод, Android). Всё, что нарисовано внутри
 * `BottomSheetModal` из @gorhom/bottom-sheet, физически рендерится НЕ там, где написано:
 * `@gorhom/portal` не React-портал, он перекладывает элемент в состояние хоста, а хост живёт в
 * `BottomSheetModalProvider`. В App.tsx этот провайдер стоит НАД `NavigationContainer` — значит
 * содержимое любой шторки рендерится СНАРУЖИ навигатора и навигационных контекстов не видит.
 * Хук, вызванный в самой шторке (а не в компоненте вокруг неё), из-за этого гарантированно
 * бросает. Второй такой же случай — соседи навигатора в App.tsx (хосты церемоний): для них в
 * проекте уже есть `navigation/ref.ts`.
 *
 * Здесь — чистая часть решения (выбор навигатора и безопасный вызов), хук поверх неё —
 * `navigation/useSafeNavigation.ts`.
 */

/** Всё, что умеет `navigate`. Намеренно шире, чем типы react-navigation: сюда одинаково приходят
 *  и объект из контекста, и `navigationRef`, и заглушка из теста. */
export interface Navigator {
  navigate: (...args: never[]) => void;
}

/** Кандидат в навигаторы: сам объект + (для рефа) готовность. */
export interface NavigatorCandidate {
  nav: unknown;
  /** `navigationRef` до attach к контейнеру отвечает `isReady() === false`, и звать его
   *  бессмысленно. Для контекстных навигаторов не задаётся — они готовы по факту наличия. */
  ready?: boolean;
}

function usable(candidate: NavigatorCandidate): Navigator | null {
  if (candidate.ready === false) return null;
  const nav = candidate.nav;
  if (!nav || typeof nav !== 'object') return null;
  const navigate = (nav as { navigate?: unknown }).navigate;
  return typeof navigate === 'function' ? (nav as Navigator) : null;
}

/**
 * Первый кандидат, которым реально можно навигировать. `null` — навигации сейчас нет вообще;
 * это НЕ повод бросать: экран, на котором человек стоит, дороже несостоявшегося перехода.
 */
export function pickNavigator(candidates: readonly NavigatorCandidate[]): Navigator | null {
  for (const candidate of candidates) {
    const nav = usable(candidate);
    if (nav) return nav;
  }
  return null;
}

/**
 * Переход, который не имеет права выбросить. `true` — ушли, `false` — навигации не нашлось или
 * она отказала. Возврат нужен вызывающему, чтобы при желании показать альтернативу (тост,
 * ссылку), а не чтобы молча проглотить.
 */
export function safeNavigate(
  nav: Navigator | null | undefined,
  name: string,
  params?: Record<string, unknown>,
): boolean {
  if (!nav) return false;
  try {
    (nav.navigate as (n: string, p?: Record<string, unknown>) => void)(name, params);
    return true;
  } catch {
    // Маршрута нет в текущей ветке навигатора, контейнер уже размонтирован, гонка на выходе с
    // экрана — любая из этих причин стоит несработавшего тапа, но не потерянной сессии.
    return false;
  }
}
