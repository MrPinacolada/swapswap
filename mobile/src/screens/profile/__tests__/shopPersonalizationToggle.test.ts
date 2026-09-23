/**
 * D-0.49 (юрист §5 п.3): выключатель «не подстраивать ленту магазинов под меня» в профиле.
 *
 * Тест читает ИСХОДНИК (приём `shopWardrobeSurface.test.ts`): компонентного рендера в этом jest
 * нет, а ломается здесь ровно то, что тесты типов не ловят. Знак тумблера: на сервере лежит
 * opt-out, человеку показываем «подстраивать», и перепутанная инверсия молча включит opt-out
 * всем, кто тронет тумблер. Место строки: сразу после «Показывать профиль», той же грамматикой,
 * а не отдельным блоком со своим дизайном. Имя поля в PATCH: опечатка в нём даёт 200 от сервера
 * (лишние ключи он игнорирует) и тумблер, который ничего не сохраняет.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const SRC = join(__dirname, '..', '..', '..');
const read = (rel: string): string => readFileSync(join(SRC, rel), 'utf8');

/** Без комментариев: в них живут те же слова, и совпадение по ним ничего не доказывает. */
const stripComments = (s: string): string =>
  s.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1');

const SCREEN = stripComments(read('screens/profile/ProfileScreen.tsx'));
const STORE = stripComments(read('store/profile.ts'));
const USERS_API = stripComments(read('api/users.ts'));
const USER_TYPE = stripComments(read('types/user.ts'));
const LEGAL = stripComments(read('types/legal.ts'));

const TITLE = 'Подстраивать магазины под меня';
const HINT = 'Лента магазинов учитывает, что ты сохраняешь и смотришь';

describe('тумблер «Подстраивать магазины под меня» (D-0.49)', () => {
  it('стоит сразу после «Показывать профиль» и до Telegram', () => {
    const order = ['Показывать профиль', TITLE, 'Уведомления в Telegram'];
    let at = -1;
    for (const anchor of order) {
      const next = SCREEN.indexOf(anchor);
      expect(next).toBeGreaterThan(at);
      at = next;
    }
    // Между двумя тумблерами один разделитель настроек и ни одной чужой строки-ссылки.
    const between = SCREEN.slice(SCREEN.indexOf('Показывать профиль'), SCREEN.indexOf(TITLE));
    expect([...between.matchAll(/styles\.dividerSet/g)]).toHaveLength(1);
    expect(between).not.toMatch(/<Pressable/);
  });

  it('та же грамматика строки настроек, что у соседа: мут-глиф, тайтл, подсказка, Switch', () => {
    const row = SCREEN.slice(
      SCREEN.indexOf('<Ionicons name="sparkles-outline"'),
      SCREEN.indexOf('onValueChange={onToggleShopPersonalization}'),
    );
    expect(row.length).toBeGreaterThan(0);
    expect(row).toMatch(/color=\{color\.muted\}/);
    expect(row).toMatch(/styles\.setToggleBody/);
    expect(row).toMatch(new RegExp(`styles\\.setTitleTight\\}>${TITLE}<`));
    expect(row).toMatch(new RegExp(`styles\\.setHint\\}>${HINT}<`));
    // Цвета Switch те же, что у «Показывать профиль»: своей палитры у строки нет.
    const switches = [...SCREEN.matchAll(/trackColor=\{\{ true: color\.primary, false: color\.line \}\}/g)];
    expect(switches.length).toBeGreaterThanOrEqual(2);
  });

  it('значение инвертировано: на сервере opt-out, человеку показываем «подстраивать»', () => {
    expect(SCREEN).toMatch(/value=\{!shopPersonalizationOptOut\}/);
    expect(SCREEN).toMatch(/onValueChange=\{onToggleShopPersonalization\}/);
    // Обработчик шлёт именно `shop_personalization_opt_out` с обратным знаком и, как сосед,
    // применяет свежего User целиком: включённый opt-out стирает профиль на сервере.
    expect(SCREEN).toMatch(
      /updateProfile\(\{ shop_personalization_opt_out: !enabled \}\)\s*\.then\(applyUser\)/,
    );
  });

  it('копия без длинного тире и запрещённых слов, на «ты»', () => {
    for (const s of [TITLE, HINT]) {
      expect(s).not.toMatch(/—/);
      expect(s).not.toMatch(/сосед|рядом|райо|матч/i);
    }
    // `\b` в JS видит границы только у латиницы, для кириллицы граница это пробел или край.
    expect(HINT).toMatch(/(^|\s)ты(\s|$)/);
  });
});

describe('зеркало контракта D-0.49', () => {
  it('UserRead и ProfilePatch знают поле', () => {
    expect(USER_TYPE).toMatch(/shop_personalization_opt_out: boolean;/);
    expect(USERS_API).toMatch(/shop_personalization_opt_out\?: boolean;/);
  });

  it('стор читает поле fail-safe: только явный true включает opt-out', () => {
    // Старый бэк поля не шлёт, серверный default false: undefined обязан читаться как
    // «подстраивать», иначе после отката бэка тумблер у всех встанет в «выключено».
    expect(STORE).toMatch(/shopPersonalizationOptOut: me\.shop_personalization_opt_out === true/);
    expect(STORE).toMatch(/shopPersonalizationOptOut: false,/);
  });

  it('слаг «recsys» (ст. 10.2-2 149-ФЗ) есть в LegalSlug', () => {
    expect(LEGAL).toMatch(/LegalSlug = [^;]*'recsys'/);
  });
});
