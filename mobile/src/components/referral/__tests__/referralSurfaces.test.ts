/**
 * D-132, две поверхности приглашения: карточка «Позови своих» в профиле и шторка «Тебя
 * пригласила N».
 *
 * Этот jest компонентов не рендерит (см. `jest.config.js` — не jest-expo), поэтому свойства формы
 * заперты ассертами ПО ИСХОДНИКУ — приём из `components/feed/__tests__/feedCard.test.ts`. Логика
 * (что уходит в мессенджер, что уходит на бэк) проверена поведением в
 * `lib/__tests__/referral.test.ts`; здесь — что разметка зовёт именно её и ничего мимо.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const read = (relative: string): string => {
  const text = readFileSync(join(__dirname, relative), 'utf8');
  // Промах по пути (файл переименовали) обязан упасть, а не тихо пройти пустой строкой.
  expect(text.length).toBeGreaterThan(0);
  return text;
};

const CARD = read('../../profile/ReferralCard.tsx');
const HOST = read('../ReferralConfirmHost.tsx');

/** Текст из JSX без переносов и отступов вёрстки. */
const squash = (s: string): string => s.replace(/\s+/g, ' ').trim();

/**
 * Всё, что человек реально читает: тексты `<Text>`, лейблы кнопок и подписи для скринридера.
 * Комментарии кода сюда НЕ попадают — запреты владельца на формулировки касаются копирайта, а не
 * того, как код объясняет сам себя (в комментариях по всей мобилке живёт «сосед навигатора»).
 */
const visibleCopy = (src: string): string =>
  [
    ...[...src.matchAll(/<Text style={styles\.\w+}>([\s\S]*?)<\/Text>/g)].map((m) => m[1] ?? ''),
    ...[...src.matchAll(/(?:label|accessibilityLabel)=["{`]([^"`}]*)["`}]/g)].map((m) => m[1] ?? ''),
  ]
    .map(squash)
    .join(' ');

describe('карточка «Позови своих»', () => {
  it('несёт утверждённый владельцем текст дословно', () => {
    const copy = visibleCopy(CARD);
    expect(copy).toContain('Позови своих');
    expect(copy).toContain('В любом шкафу лежит то, что давно не носится.');
    expect(copy).toContain('Подруге поможешь расхламиться, себе добавишь баллов.');
    expect(CARD).toMatch(/label="Скинуть подруге"/);
  });

  it('обходит все запреты владельца на формулировки', () => {
    // Список РОС: 2026-08-13 запрещены «соседи», 2026-09-02 — и сами замены «рядом» / «в твоём
    // районе», которые тогда были объявлены разрешёнными. Поэтому здесь запрещена вся группа.
    const copy = visibleCopy(CARD).toLowerCase();
    expect(copy.length).toBeGreaterThan(0);
    expect(copy).not.toContain('сосед');
    expect(copy).not.toMatch(/\bрядом\b/);
    expect(copy).not.toContain('райо');
    // Смысловой запрет того же дня: нельзя намекать, что знакомые отдают лучше чужих («то есть
    // все незнакомые отдают фигню?»). Сравнительные и частотные слова возвращают эту рамку.
    expect(copy).not.toMatch(/\bчаще\b|\bстоящ|\bлучше\b/);
  });

  it('кладёт текст и ссылку ЦЕЛИКОМ в message и не передаёт url', () => {
    // Передашь оба — iOS у части activity-таргетов роняет `message`, Android игнорирует `url`.
    // Ломается молча, поэтому замок стоит на самом вызове.
    expect(CARD).toMatch(/Share\.share\(\{ message \}\)/);
    expect(CARD).not.toMatch(/\burl:/);
  });

  it('не разбирает результат шторки шеринга', () => {
    // Тост «отправлено» врал бы в половине случаев (Android отдаёт `sharedAction` и на закрытие).
    expect(CARD).not.toMatch(/sharedAction|dismissedAction|\.action\b/);
    // Единственный успешный исход молчит: тосты остаются только у запасного пути и у отказа.
    expect(CARD).toMatch(/outcome === 'copied'/);
    expect(CARD).toMatch(/outcome === 'failed'/);
    expect(CARD).not.toMatch(/outcome === 'opened'/);
  });

  it('буфер обмена — только запасной путь, отдельной кнопки нет', () => {
    expect(CARD).toMatch(/copy: \(text\) => Clipboard\.setString\(text\)/);
    expect(CARD).not.toMatch(/label="[^"]*[Сс]копировать/);
  });

  it('тянет ссылку и счётчик сразу, но умеет добрать ссылку по тапу', () => {
    // Решение изменилось 2026-09-02 вместе со счётчиком: карточка показывает живые данные, и без
    // запроса на монтировании она врала бы молчанием. Запасной путь по тапу обязан остаться —
    // иначе упавший запрос на входе делает кнопку мёртвой навсегда.
    expect(CARD).toMatch(/useEffect\(/);
    expect(CARD).toMatch(/link != null \? Promise\.resolve\(link\)/);
    expect(CARD).toMatch(/getMyReferralLink\(\)\.then/);
  });

  it('исчезает целиком, если ручка ответила 403 (забаненный владелец ссылки)', () => {
    // Бэк перевёл `/referrals/me` на `ActiveUser` после security-ревью: забаненный раздавал
    // ссылку, и по ней месяц копились хэши чужих номеров ради мёртвой связи. Оставить кнопку,
    // которая гарантированно упадёт тостом, хуже, чем убрать карточку.
    expect(CARD).toMatch(/e instanceof ApiClientError && e\.status === 403/);
    expect(CARD).toMatch(/if \(hidden\) return null;/);
    // Прочие ошибки карточку НЕ прячут — иначе упавшая сеть уносит вход в фичу насовсем.
    expect(CARD).not.toMatch(/catch[\s\S]{0,120}setHidden\(true\);\s*\}\s*\)/);
  });

  it('тапабельна только кнопка, а не вся карточка', () => {
    expect(CARD).not.toMatch(/<Pressable/);
  });

  it('кнопка графитовая: ни зелёного «отдаю», ни розы «беру»', () => {
    // Цвет здесь несёт смысл: приглашение не «отдаю» и не «беру», значит это действие, а не
    // семантика. Вариант по умолчанию у `Button` — графитовый `primary`.
    expect(CARD).not.toMatch(/variant="give"|color\.give|color\.accent|color\.primary\b/);
  });

  it('берёт только существующие токены, новых не заводит', () => {
    expect(CARD).toMatch(/backgroundColor: color\.surface/);
    expect(CARD).toMatch(/borderColor: color\.line/);
    expect(CARD).toMatch(/borderRadius: radius\.lg/);
    expect(CARD).toMatch(/padding: 18/);
    // Ни теней, ни иконок, ни анимаций — карточка тихая по плану `impeccable`.
    expect(CARD).not.toMatch(/shadow\.|Ionicons|Animated|withTiming/);
  });

  it('проставляет кнопке роль и лейбл (примитив их сам не ставит)', () => {
    expect(CARD).toMatch(/accessibilityRole="button"/);
    expect(CARD).toMatch(/accessibilityLabel="Скинуть подруге приглашение в SWAP"/);
  });
});

describe('шторка «N зовёт тебя в SWAP»', () => {
  it('берёт копию из lib (там она под тестом) и даёт ровно две кнопки ответа', () => {
    expect(HOST).toMatch(/<Text style={styles\.h1}>\{referralPromptTitle\(name\)\}<\/Text>/);
    expect(HOST).toMatch(/<Text style={styles\.sub}>\{referralPromptBody\(name\)\}<\/Text>/);
    expect(HOST).toMatch(/label="Да, всё верно"/);
    expect(HOST).toMatch(/label="Это не я"/);
  });

  it('показывается по НАЛИЧИЮ заявки, а не по наличию имени', () => {
    // Иначе приглашения от людей без имени в профиле терялись бы молча: бэк отдаёт тело с
    // `referrer_name: null` именно на этот случай, а спросить второй раз неоткуда.
    expect(HOST).toMatch(/if \(!hasPendingReferral\(p\)\) return;/);
    expect(HOST).toMatch(/present\(pendingReferrerName\(p\)\)/);
  });

  it('в лейблах кнопок нет ни баллов, ни соседей', () => {
    const copy = visibleCopy(HOST);
    expect(copy.length).toBeGreaterThan(0);
    expect(copy.toLowerCase()).not.toMatch(/балл|бонус|начисл|награда|сосед/);
  });

  it('на бэк ходит РОВНО из двух мест, и оба за решением referralCallFor', () => {
    // Считаем вызовы, а не упоминания: импорт в счёт не идёт.
    expect(HOST.match(/confirmReferral\(\)/g)).toHaveLength(1);
    expect(HOST.match(/declineReferral\(\)/g)).toHaveLength(1);
    expect(HOST).toMatch(/const call = referralCallFor\(exit\)/);
    expect(HOST).toMatch(/if \(call == null\) \{/);
    expect(HOST).toMatch(
      /const request = call === 'confirm' \? confirmReferral\(\) : declineReferral\(\)/,
    );
  });

  it('молчание не значит согласие: каждый путь закрытия идёт через тот же finish', () => {
    // Крестик, тап по затемнению и системная «назад» — три способа уйти, не ответив. Все три
    // обязаны попасть в `finish`, где `referralCallFor` вернёт null и в сеть никто не пойдёт.
    expect(HOST).toMatch(/onRequestClose=\{\(\) => finish\('hardware_back'\)\}/);
    expect(HOST).toMatch(/onPress=\{\(\) => finish\('backdrop'\)\}/);
    expect(HOST).toMatch(/onPress=\{\(\) => finish\('close'\)\}/);
    expect(HOST).toMatch(/onPress=\{\(\) => finish\('confirm'\)\}/);
    expect(HOST).toMatch(/onPress=\{\(\) => finish\('decline'\)\}/);
  });

  it('ничего не отправляет по фону, таймеру или размонтированию', () => {
    // Автоответа не существует ни в каком виде: ни AppState, ни таймера, ни отправки из cleanup.
    expect(HOST).not.toMatch(/AppState|setTimeout|setInterval/);
    expect(HOST).not.toMatch(/return \(\) => \{[\s\S]*?(confirmReferral|declineReferral)/);
  });

  it('выход из аккаунта снимает вопрос молча', () => {
    expect(HOST).toMatch(/if \(!signedIn\) \{/);
    const signedOutBranch = /if \(!signedIn\) \{([\s\S]*?)\n {4}\}/.exec(HOST)?.[1] ?? '';
    expect(signedOutBranch.length).toBeGreaterThan(0);
    expect(signedOutBranch).not.toMatch(/confirmReferral|declineReferral/);
    expect(signedOutBranch).toMatch(/hide\(\)/);
  });

  it('уступает занятому полноэкранному месту и дожидается его', () => {
    expect(HOST).toMatch(/if \(!fullScreenBusy\(\)\)/);
    expect(HOST).toMatch(/waiting\.current = onFullScreenFree\(\(\) => show\(who\)\)/);
  });
});
