import type { Deal } from '../types/deal';
import type { LegalSlug } from '../types/legal';

export type RootStackParamList = {
  Consent: undefined;
  Phone: undefined;
  Code: { phone: string; devCode: string | null };
  LegalDoc: { slug: LegalSlug };
  Onboarding: undefined;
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
