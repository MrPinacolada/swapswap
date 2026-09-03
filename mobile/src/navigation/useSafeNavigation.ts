import { NavigationContainerRefContext, NavigationContext } from '@react-navigation/native';
import { useContext } from 'react';

import { pickNavigator, type Navigator } from '../lib/safeNavigate';
import { navigationRef } from './ref';

/**
 * `useNavigation()`, который не бросает.
 *
 * Читаем ровно те два контекста, по отсутствию которых react-navigation кидает исключение
 * (`useNavigation` внутри устроен так же), и, если оба пусты, падаем на общий `navigationRef` —
 * тот самый, которым уже пользуются соседи навигатора в App.tsx. Не нашлось ничего — вернём
 * `null`: вызывающий решит, что делать, но экран останется живым.
 *
 * Зачем это нужно и когда контекста не бывает — см. `lib/safeNavigate.ts`.
 */
export function useSafeNavigation(): Navigator | null {
  // Порядок важен: ближайший навигатор знает про текущий стек (у него правильный `goBack`), реф
  // умеет только корневые действия.
  const local = useContext(NavigationContext);
  const root = useContext(NavigationContainerRefContext);
  return pickNavigator([
    { nav: local },
    { nav: root },
    { nav: navigationRef, ready: navigationRef.isReady() },
  ]);
}
