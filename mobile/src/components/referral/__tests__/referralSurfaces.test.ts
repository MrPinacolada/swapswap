/**
 * D-132, шторка «Тебя пригласила N». Кнопка «Позвать подругу» профиля 2.0 — в
 * `screens/profile/__tests__/profile2.test.ts`.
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
