import { TAB_BAR_FLOATING } from '../lib/tabBar';
import { TabNavigatorClassic } from './TabNavigatorClassic';
import { TabNavigatorFloating } from './TabNavigatorFloating';

/** Две раскладки нижнего бара под одним именем: какую рисовать, решает `lib/tabBar.ts`. */
export function TabNavigator() {
  return TAB_BAR_FLOATING ? <TabNavigatorFloating /> : <TabNavigatorClassic />;
}
