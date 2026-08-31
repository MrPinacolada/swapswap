/**
 * Локальное чтение `exp` из access-токена (B-79).
 *
 * Разбор нужен для одного решения: идти ли в сеть с этим токеном или сперва обновить его. Цена
 * ошибки несимметрична, и тесты держат именно эту асимметрию — «не смогли прочитать» обязано
 * означать «ведём себя как раньше», а не «считаем протухшим» (иначе чужой формат токена вызовет
 * рефреш на каждый запрос).
 */
import { TOKEN_EXPIRY_SKEW_MS, accessTokenExpiresAt, isTokenExpiring } from '../jwt';

const b64url = (s: string): string =>
  Buffer.from(s, 'utf8')
    .toString('base64')
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '');

/** Токен той же формы, что выдаёт бэк: три сегмента, payload с `sub`/`exp`. Подпись фиктивная —
 * её здесь никто не проверяет, в этом весь смысл разбора. */
const jwt = (payload: Record<string, unknown>): string =>
  `${b64url(JSON.stringify({ alg: 'HS256', typ: 'JWT' }))}.${b64url(JSON.stringify(payload))}.sig`;

const NOW = 1_800_000_000_000; // фиксированный «сейчас», чтобы тесты не зависели от часов машины

it('читает exp живого токена и переводит его в миллисекунды', () => {
  const exp = Math.floor(NOW / 1000) + 1800; // ровно access_token_ttl_min = 30 минут
  expect(accessTokenExpiresAt(jwt({ sub: '42', exp }))).toBe(exp * 1000);
});

it('переживает не-ASCII в payload — там лежат имена, а нам нужно одно число', () => {
  const exp = Math.floor(NOW / 1000) + 60;
  expect(accessTokenExpiresAt(jwt({ sub: '42', name: 'Вероника', exp }))).toBe(exp * 1000);
});

it('«не знаем» для всего, что не разобралось — это ответ, а не ошибка', () => {
  expect(accessTokenExpiresAt(null)).toBeNull();
  expect(accessTokenExpiresAt('')).toBeNull();
  expect(accessTokenExpiresAt('не-джвт')).toBeNull(); // нет трёх сегментов
  expect(accessTokenExpiresAt('a.b.c')).toBeNull(); // payload не JSON
  expect(accessTokenExpiresAt(`h.${b64url('{"sub":"1"}')}.s`)).toBeNull(); // нет exp
  expect(accessTokenExpiresAt(`h.${b64url('{"exp":"скоро"}')}.s`)).toBeNull(); // exp не число
  expect(accessTokenExpiresAt('h.!!!!.s')).toBeNull(); // символ не из алфавита base64url
});

describe('isTokenExpiring', () => {
  const at = (secondsFromNow: number): string =>
    jwt({ sub: '1', exp: Math.floor(NOW / 1000) + secondsFromNow });

  it('живой токен не будит рефреш', () => {
    expect(isTokenExpiring(at(1800), NOW)).toBe(false);
  });

  it('истёкший — будит', () => {
    expect(isTokenExpiring(at(-1), NOW)).toBe(true);
  });

  it('истекающий внутри перекоса — тоже: с ним запрос почти наверняка встретит 401 на бэке', () => {
    expect(isTokenExpiring(at(TOKEN_EXPIRY_SKEW_MS / 1000 - 1), NOW)).toBe(true);
    expect(isTokenExpiring(at(TOKEN_EXPIRY_SKEW_MS / 1000 + 1), NOW)).toBe(false);
  });

  it('нечитаемый токен НЕ считается протухшим — иначе рефреш на каждый запрос', () => {
    expect(isTokenExpiring('чужой-формат', NOW)).toBe(false);
    expect(isTokenExpiring(null, NOW)).toBe(false);
  });
});
