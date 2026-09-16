import { FAVORITES_TRAY } from '../../lib/favoritesLayout';
import { FavoritesScreenClassic } from './FavoritesScreenClassic';
import { FavoritesTray } from './FavoritesTray';

/** Две раскладки «Избранного» под одним именем: какую рисовать, решает `lib/favoritesLayout.ts`
 * (тот же приём, что `TabNavigator` → Classic / Floating). Оба экрана импортируются всегда, чтобы
 * tsc и Metro собирали обе ветки, а не только включённую. */
export function FavoritesScreen() {
  return FAVORITES_TRAY ? <FavoritesTray /> : <FavoritesScreenClassic />;
}
