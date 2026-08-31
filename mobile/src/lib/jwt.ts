/**
 * Локальное чтение `exp` из JWT — БЕЗ проверки подписи (B-79).
 *
 * Это не безопасность, а клиентская эвристика «имеет ли смысл идти в сеть с этим токеном».
 * Подпись проверяет только бэк, и любое решение, принятое здесь, он всё равно перепроверит:
 * худшее, что может сделать испорченный `exp`, — заставить нас лишний раз сходить за рефрешем
 * (или не сходить и получить честный 401, как раньше). Никакого доступа этот разбор не выдаёт.
 *
 * Зачем вообще: access живёт 30 минут (`access_token_ttl_min`), а приложение возвращают из
 * фона через часы. Без локальной проверки клиент узнаёт о протухании единственным способом —
 * выстрелив пакетом запросов и собрав пакет 401 (B-79: 45 таких ответов за сутки), после чего
 * начинается танец с рефрешем, который в трёх случаях из двадцати уезжал в ДВА рефреша подряд.
 *
 * Своя раскодировка base64url вместо `atob`: глобальный `atob` есть не во всех сборках Hermes,
 * а полифилл ради тридцати байт payload'а — лишняя зависимость в бандле, который едет по OTA.
 */

const B64_ALPHABET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';

/**
 * Насколько заранее считать токен протухшим. Покрывает расхождение часов телефона и сервера
 * плюс время полёта запроса: токен, которому осталось меньше минуты, почти наверняка встретит
 * `exp` уже на стороне бэка, и идти с ним — это гарантированный 401 и лишний раунд-трип.
 */
export const TOKEN_EXPIRY_SKEW_MS = 60_000;

/** base64url → строка байт (latin1). `null`, если встретился символ не из алфавита. */
function decodeBase64Url(part: string): string | null {
  let acc = 0;
  let bits = 0;
  let out = '';
  for (let i = 0; i < part.length; i++) {
    const ch = part.charAt(i);
    if (ch === '=') break; // padding — дальше данных нет
    const v = ch === '-' ? 62 : ch === '_' ? 63 : B64_ALPHABET.indexOf(ch);
    if (v < 0) return null;
    acc = (acc << 6) | v;
    bits += 6;
    if (bits >= 8) {
      bits -= 8;
      out += String.fromCharCode((acc >> bits) & 0xff);
    }
  }
  return out;
}

/**
 * Момент истечения токена в миллисекундах эпохи, или `null` — «не знаем».
 *
 * `null` — важный ответ, а не ошибка: на нём вызывающий обязан вести себя ровно как до B-79
 * (идти в сеть и разбираться по 401). Мы не гадаем про токены, которые не смогли прочитать.
 */
export function accessTokenExpiresAt(token: string | null | undefined): number | null {
  if (!token) return null;
  const parts = token.split('.');
  if (parts.length !== 3) return null;
  const json = decodeBase64Url(parts[1] ?? ''); // ?? — только ради noUncheckedIndexedAccess
  if (json == null) return null;
  try {
    // payload может содержать не-ASCII (имена), но нам нужно одно числовое поле, а UTF-8
    // continuation-байты в latin1 остаются валидным содержимым JSON-строки — разбор не ломается.
    const exp: unknown = (JSON.parse(json) as { exp?: unknown }).exp;
    return typeof exp === 'number' && Number.isFinite(exp) ? exp * 1000 : null;
  } catch {
    return null;
  }
}

/**
 * Протух ли токен (или протухнет в ближайшую минуту). Неизвестный `exp` → `false`:
 * «не знаем» не повод будить рефреш.
 */
export function isTokenExpiring(
  token: string | null | undefined,
  now: number = Date.now(),
  skewMs: number = TOKEN_EXPIRY_SKEW_MS,
): boolean {
  const expiresAt = accessTokenExpiresAt(token);
  return expiresAt != null && now >= expiresAt - skewMs;
}
