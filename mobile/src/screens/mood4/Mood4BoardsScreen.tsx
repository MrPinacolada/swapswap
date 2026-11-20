/**
 * «Мои мудборды» во вкладке «Стиль» (SPEC мудборда v4, шаг 7): последняя тройка, «Ещё три
 * направления» (текст 2 теста 4, в лимите), «Изменить ответы». Пока рисуется — то же ожидание.
 */
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';

import type { RootStackParamList } from '../../navigation/types';
import { BoardsView } from './BoardsView';

export function Mood4BoardsScreen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  return <BoardsView mode="tab" onBack={() => nav.goBack()} onEdit={() => nav.navigate('Mood')} />;
}
