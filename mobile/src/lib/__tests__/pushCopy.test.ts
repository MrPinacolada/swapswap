/**
 * Тексты пушей. Здесь проверяются не формулировки (это вкус), а инварианты, каждый из которых
 * уже один раз стоил живой ошибки или прямо запрещён владельцем.
 */
import { readFileSync } from 'fs';
import { join } from 'path';

import {
  isKnownPushEvent,
  knownPushEvents,
  pushChannelFor,
  pushCopyFor,
  PUSH_CHANNEL,
  type PushEventType,
} from '../pushCopy';

const SOURCE = readFileSync(join(__dirname, '..', 'pushCopy.ts'), 'utf8');
const CHANNELS_SOURCE = readFileSync(join(__dirname, '..', 'pushChannels.ts'), 'utf8');

/** Полный список событий — заморожен вместе с бэком (`push_copy`). Дублируется здесь намеренно:
 *  тест обязан падать при МОЛЧАЛИВОМ выпадении события из реестра, а не переписываться вместе с ним.
 *  Событий Даром (`deal:*`, `item:*`) нет: Даром выпилен (25.10). */
const RELEASE_1: PushEventType[] = [
  'feedback:replied',
  'event:updated',
  'event:cancelled',
  // Пуши по сохранённому в Shop (05.10).
  'shop:price_drop',
  'shop:look',
  'shop:gone',
  'look:tryon_done',
  'look:tryon_partial',
  'look:tryon_failed',
  'billing:credited',
  // SWAP 2.0, волна 1 (§5.7): утренний образ и образ недели.
  'today:ready',
  'today:week',
  'today:ready_things',
  // Волна 3: фоновая примерка вещи и пуши о вкусе.
  'look:tryon_saved_ready',
  'shop:taste_drop',
  'shop:taste_new',
  // Волна 4: ответ Нити.
  'stylist:answered',
  // Волна 5: коллаж мудборда.
  'mood:ready',
  'mood:failed',
  // Волна 6: доступ на 30 дней (зеркало `push_copy_2_0.WAVE_6`).
  'access:granted',
  'access:ending',
  'access:ended',
  'access:revoked',
  'tg:linked',
  // День релиза 2.0: разовый пуш о закрытии Даром.
  'release:darom_items',
  'release:darom_closed',
  // SPEC-2, шаг 9: «снова доступно» и молчащим (зеркало `push_copy_2_0.NUDGE`).
  'stylist:back',
  'tryon:back',
  'stylist:nudge',
  'today:nudge',
  'stylist:nudge_item',
];

describe('реестр текстов', () => {
  it('покрывает каждое событие релиза 1', () => {
    for (const e of RELEASE_1) {
      expect(isKnownPushEvent(e)).toBe(true);
    }
  });

  it('не содержит лишних событий (словарь заморожен вместе с бэком)', () => {
    expect(knownPushEvents().sort()).toEqual([...RELEASE_1].sort());
  });

  it('на неизвестное событие отдаёт fallback и НЕ бросает', () => {
    const copy = pushCopyFor('deal:accepted');
    expect(copy.title).toBe('SWAP');
    // Fallback уезжает в канал без тумблера — иначе «бэк впереди клиента» превращается в тишину.
    expect(copy.channel).toBe(PUSH_CHANNEL.deal);
  });

  it('fallback не утверждает, что дело именно в вещах', () => {
    // Сюда падает что угодно, включая уже доставленные пуши Даром.
    expect(pushCopyFor('нечто').body).not.toMatch(/вещ/i);
  });
});

describe('запреты владельца и правила копирайта', () => {
  it('во ВСЁМ файле нет слова «сосед» (прямой запрет 2026-08-13)', () => {
    // Грепается исходник целиком, а не только строки реестра: запрет касается и комментариев,
    // из которых текст однажды скопируют.
    expect(SOURCE.toLowerCase()).not.toMatch(/сосед/);
  });

  it('заголовок ≤30 символов, тело ≤90', () => {
    for (const e of RELEASE_1) {
      const { title, body } = pushCopyFor(e);
      expect(title.length).toBeLessThanOrEqual(30);
      expect(body.length).toBeLessThanOrEqual(90);
      expect(title.length).toBeGreaterThan(0);
      expect(body.length).toBeGreaterThan(0);
    }
  });

  it('в «Важном» и «Сообщениях» нет эмодзи', () => {
    const emoji = /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]/u;
    for (const e of RELEASE_1) {
      const copy = pushCopyFor(e);
      if (copy.channel !== PUSH_CHANNEL.deal && copy.channel !== PUSH_CHANNEL.chat) continue;
      expect(`${copy.title} ${copy.body}`).not.toMatch(emoji);
    }
  });

  it('«SWAP» в заголовке — только у fallback', () => {
    for (const e of RELEASE_1) {
      expect(pushCopyFor(e).title).not.toMatch(/SWAP/);
    }
  });

  it('нет денежной лексики про баллы (D-14)', () => {
    for (const e of RELEASE_1) {
      const { title, body } = pushCopyFor(e);
      expect(`${title} ${body}`).not.toMatch(/сгор(ают|ел|ит)\s+балл|на счету|кошел/i);
    }
  });

  it('ни слова про Даром, сделки и баллы', () => {
    // Исключение одно: разовый пуш дня релиза сообщает ровно о закрытии Даром. Сделок, баллов и
    // свопа нет и в нём.
    for (const e of RELEASE_1) {
      const { title, body } = pushCopyFor(e);
      const text = `${title} ${body}`;
      if (e.startsWith('release:')) expect(text).not.toMatch(/сделк|балл|своп/i);
      else expect(text).not.toMatch(/даром|сделк|балл|заявк|своп/i);
    }
  });

  it('примерка не говорит ни о цене, ни о фигуре, ни о покупке', () => {
    for (const e of ['look:tryon_done', 'look:tryon_partial', 'look:tryon_failed', 'billing:credited'] as const) {
      const { title, body } = pushCopyFor(e);
      expect(`${title} ${body}`).not.toMatch(/₽|руб|цен|купи|тариф|скидк|размер|фигур|посадк/i);
    }
  });
});

describe('каналы', () => {
  it('каждое событие уезжает в один из четырёх каналов релиза 1', () => {
    const allowed = new Set<string>(Object.values(PUSH_CHANNEL));
    expect(allowed.size).toBe(4);
    for (const e of RELEASE_1) {
      expect(allowed.has(pushChannelFor(e))).toBe(true);
    }
  });

  it('канала discovery («Подборки») не существует ни в реестре, ни в наборе каналов', () => {
    // Категория едет релизом 2 и требует отдельного согласия (реклама, ст. 18 ФЗ-38). Создать
    // канал заранее = повесить человеку тумблер от неработающей фичи, а importance канала после
    // создания уже не меняется.
    expect(SOURCE).not.toMatch(/discovery/);
    expect(CHANNELS_SOURCE).not.toMatch(/id: *['"]discovery/);
  });
});

describe('шторка перед системным диалогом: один повод — одно обещание', () => {
  const SHEET = readFileSync(
    join(__dirname, '../../components/push/PushPrePrompt.tsx'),
    'utf8',
  );

  it('несёт тексты холстов `PushAsk` и `PushAskMood` дословно', () => {
    expect(SHEET).toContain("'Пришлю, когда образ будет готов'");
    expect(SHEET).toContain("'Один пуш, когда примерка закончится. Ночью не пишу, тихие часы с 22 до 9.'");
    expect(SHEET).toContain("'Пришлю, когда мудборды будут готовы'");
    expect(SHEET).toContain("'Один пуш, когда нарисую все три. Приложение можно закрыть.'");
  });

  it('тексты Даром не вернутся ни в каком виде', () => {
    expect(SHEET).not.toMatch(/PrimerRole|role === 'giver'/);
    expect(SHEET).not.toContain('Позовём, когда будут новости');
    expect(SHEET).not.toContain('Заявку могут подтвердить');
    expect(SHEET).not.toContain('Хозяйка вещи');
  });
});
