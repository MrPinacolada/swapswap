/**
 * Гейт онбординга в `RootNavigator` (D-0.29). Правило — чистая функция `shouldShowOnboarding`
 * (lib/onboardingV2), а то, КАК навигатор её применяет, заперто ассертами по исходнику (приём
 * `shopFeedBar.test.ts`): без флага гейт ровно прежний (`hydrated && !seen`, экран прежний);
 * с флагом решает `onboarding_required` из профиля, сплэш ждёт `/users/me` ограниченное время,
 * а поздний ответ поднимает онбординг сам.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { shouldShowOnboarding } from '../../lib/onboardingV2';
import { SHOP_FEED } from '../../lib/shopFeed';

const NAV = readFileSync(join(__dirname, '..', 'RootNavigator.tsx'), 'utf8');
const FLAG = readFileSync(join(__dirname, '..', '..', 'lib', 'shopFeed.ts'), 'utf8');
const APP = readFileSync(join(__dirname, '..', '..', '..', 'App.tsx'), 'utf8');
const SYNC = readFileSync(join(__dirname, '..', '..', 'store', 'onboardingSync.ts'), 'utf8');

describe('флаг', () => {
  it('константа false в lib/shopFeed', () => {
    expect(SHOP_FEED).toBe(true); // поднят 28.09 (выкат Shop)
    expect(FLAG).toMatch(/^const SHOP_FEED_RELEASE = true;$/m);
  });
});

describe('без флага — как сегодня', () => {
  it('гейт по локальному seen: сервер и отметки v2 не участвуют', () => {
    for (const onboardingRequired of [null, true, false]) {
      for (const v2DoneUserId of [null, 7]) {
        expect(
          shouldShowOnboarding({
            shopFeed: false,
            hydrated: true,
            seen: false,
            onboardingRequired,
            userId: 7,
            v2DoneUserId,
          }),
        ).toBe(true);
        expect(
          shouldShowOnboarding({
            shopFeed: false,
            hydrated: true,
            seen: true,
            onboardingRequired,
            userId: 7,
            v2DoneUserId,
          }),
        ).toBe(false);
      }
    }
  });

  it('навигатор передаёт в гейт саму константу, а не литерал', () => {
    expect(NAV).toMatch(/shouldShowOnboarding\(\{\s*shopFeed: SHOP_FEED,/);
  });

  it('экран выбирается по флагу: прежний OnboardingScreen без него', () => {
    expect(NAV).toMatch(/component=\{SHOP_FEED \? OnboardingV2Screen : OnboardingScreen\}/);
    // Жест назад выключен в обоих случаях: уйти в середине нельзя.
    expect(NAV).toMatch(
      /name="Onboarding"\s*component=\{SHOP_FEED \? OnboardingV2Screen : OnboardingScreen\}\s*options=\{\{ gestureEnabled: false \}\}/,
    );
  });

  it('ожидание профиля на сплэше и подъём гейта — только за SHOP_FEED', () => {
    expect(NAV).toMatch(/const holdForProfile =\s*SHOP_FEED &&/);
    expect(NAV).toMatch(/if \(!SHOP_FEED \|\| !showOnboarding \|\| !navigationRef\.isReady\(\)\) return;/);
    // Мостик POST /onboarding/complete ставится из App.tsx и сам выходит без флага.
    expect(APP).toMatch(/^installOnboardingSync\(\);$/m);
    expect(SYNC).toMatch(/if \(!SHOP_FEED \|\| installed\) return;/);
  });
});

describe('с флагом — решает сервер', () => {
  it('гейт читает onboarding_required и id из профиля, отметку v2 из стора онбординга', () => {
    expect(NAV).toMatch(/const onboardingRequired = useProfile\(\(s\) => s\.onboardingRequired\)/);
    expect(NAV).toMatch(/const profileUserId = useProfile\(\(s\) => s\.userId\)/);
    expect(NAV).toMatch(/const v2DoneUserId = useOnboarding\(\(s\) => s\.v2DoneUserId\)/);
    expect(NAV).toMatch(/onboardingRequired,\s*userId: profileUserId,\s*v2DoneUserId,/);
  });

  it('сплэш держится, пока /users/me не ответил, но не дольше таймера и не после первого подтверждённого прохода', () => {
    // 2.0 держит сплэш своим условием (`holdForProfile2`): вход решает только сервер.
    expect(NAV).toMatch(/!authHydrated \|\| holdForProfile \|\| holdForProfile2 \?/);
    expect(NAV).toMatch(
      /!profileLoaded &&\s*!profileWaitOver &&\s*!v2Confirmed &&\s*v2DoneUserId == null/,
    );
    expect(NAV).toMatch(/setTimeout\(\(\) => setProfileWaitOver\(true\), ONBOARDING_PROFILE_WAIT_MS\)/);
    expect(NAV).toMatch(/void useProfile\.getState\(\)\.refresh\(\);/);
  });

  it('ответ, пришедший поверх табов, поднимает онбординг через resetRoot', () => {
    expect(NAV).toMatch(
      /navigationRef\.resetRoot\(\{ index: 0, routes: \[\{ name: 'Onboarding' \}\] \}\)/,
    );
  });
});
