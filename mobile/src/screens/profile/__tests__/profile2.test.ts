/**
 * Профиль 2.0 (волна 7). Проверяются не формулировки (это вкус), а инварианты: в сборке 2.0 нет
 * Даром, на iOS нет слов про оплату, приглашение без награды и без Даром, «Данные и приватность»
 * показывают ровно пять целей.
 */
import { readFileSync } from 'fs';
import { join } from 'path';

import { referralShareMessage, REFERRAL_SHARE_TEXT_2, runReferralShare } from '../../../lib/referral';

const read = (rel: string): string => readFileSync(join(__dirname, '..', '..', '..', rel), 'utf8');
const PROFILE = read('screens/profile/Profile2Screen.tsx');
const PRIVACY = read('screens/profile/Privacy2Screen.tsx');
const PAY_ANDROID = read('lib/payments/index.ts');
const PAY_IOS = read('lib/payments/index.ios.ts');

describe('профиль 2.0 без Даром', () => {
  it('ни баллов, ни сделок, ни вещей Даром на экране', () => {
    const code = PROFILE.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/.*$/gm, '')
      // Ответ 409 «есть живая сделка» блокирует удаление до дня закрытия Даром (волна 8).
      .replace("'Сначала заверши активные сделки.'", '');
    expect(code).not.toMatch(/балл|сделк|даром|отдаёшь/i);
  });

  it('удаление аккаунта — одна шторка: опасная кнопка и тихая отмена', () => {
    expect(PROFILE).toContain('primaryLabel="Удалить аккаунт"');
    expect(PROFILE).toContain('cancelLabel="Не удалять"');
    expect(PROFILE).toMatch(/quietCancel/);
    expect(PROFILE).toContain('Сначала запросить копию данных ›');
  });
});

describe('срок доступа в шторке удаления', () => {
  it('на Android — с возвратом денег по запросу', () => {
    expect(PAY_ANDROID).toMatch(/deleteAccess[\s\S]*вернуть деньги можно, написав нам/);
  });

  it('на iOS — без слов про оплату и деньги (Apple 3.1.1)', () => {
    const ios = PAY_IOS.slice(PAY_IOS.indexOf('deleteAccess'));
    expect(ios).toMatch(/Срок доступа/);
    expect(ios.slice(0, 400)).not.toMatch(/деньг|оплат|₽|руб|верн/i);
  });
});

describe('«Данные и приватность»', () => {
  it('пять целей, у каждой — что изменится', () => {
    for (const title of [
      'Примерка на моём фото',
      'Сервисы за рубежом',
      'Моё фото в коллаже',
      'Геолокация',
      'Telegram',
    ]) {
      expect(PRIVACY).toContain(`title="${title}"`);
    }
  });

  it('сервисы за рубежом названы по получателям', () => {
    expect(PRIVACY).toMatch(/Anthropic/);
    expect(PRIVACY).toMatch(/fashn\.ai/);
    expect(PRIVACY).toMatch(/Google и Apple/);
  });

  it('потери — только с подтверждением, «Оставить» текстом', () => {
    expect(PRIVACY).toContain('title="Удалить фото и выключить примерку?"');
    expect(PRIVACY).toContain('title="Выключить сервисы за рубежом?"');
    expect(PRIVACY.match(/quietCancel/g)?.length).toBe(2);
  });
});

describe('приглашение в 2.0', () => {
  it('без Даром и без награды', () => {
    expect(REFERRAL_SHARE_TEXT_2).not.toMatch(/даром|балл|бонус|отда/i);
    expect(referralShareMessage('https://swapswap.ru/i/x', REFERRAL_SHARE_TEXT_2)).toBe(
      `${REFERRAL_SHARE_TEXT_2}\nhttps://swapswap.ru/i/x`,
    );
  });

  it('`runReferralShare` отправляет переданный текст', async () => {
    const share = jest.fn().mockResolvedValue(undefined);
    await runReferralShare({
      getLink: () => Promise.resolve('https://swapswap.ru/i/y'),
      share,
      copy: jest.fn(),
      text: REFERRAL_SHARE_TEXT_2,
    });
    expect(share).toHaveBeenCalledWith(`${REFERRAL_SHARE_TEXT_2}\nhttps://swapswap.ru/i/y`);
  });
});
