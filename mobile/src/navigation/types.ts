import type { Deal } from '../types/deal';

export type RootStackParamList = {
  Phone: undefined;
  Code: { phone: string; devCode: string | null };
  Tabs: undefined;
  DealChat: { deal: Deal };
};

export type TabParamList = {
  Feed: undefined;
  Favorites: undefined;
  Upload: undefined;
  MyItems: undefined;
  Profile: undefined;
};
