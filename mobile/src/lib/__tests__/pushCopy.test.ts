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

/** Полный список событий релиза 1 — заморожен контрактом стройки §3. Дублируется здесь намеренно:
 *  тест обязан падать при МОЛЧАЛИВОМ выпадении события из реестра, а не переписываться вместе с ним. */
const RELEASE_1: PushEventType[] = [
  'deal:requested',
  'deal:accepted',
  'deal:declined',
  'deal:giver_confirmed',
  'deal:completed',
  'deal:cancelled',
  'deal:reminder',
  'deal:request_expiring',
  'deal:resolved',
  'deal:post_dispute_resolved',
  'deal:message',
  'feedback:replied',
  'item:moderated:active',
  'item:moderated:rejected',
  'item:moderated:needs_review',
  'item:watched',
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
    const copy = pushCopyFor('deal:teleported');
    expect(copy.title).toBe('SWAP');
    // Fallback уезжает в канал без тумблера — иначе «бэк впереди клиента» превращается в тишину.
    expect(copy.channel).toBe(PUSH_CHANNEL.deal);
  });

  it('fallback не утверждает, что дело именно в вещах', () => {
    // Сюда падает что угодно, включая ответ поддержки и события сделки.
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

  it('в «Сделках» и «Сообщениях» нет эмодзи', () => {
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

  it('«Баллы вернулись» больше не обещается при отмене', () => {
    // Неверно ВСЕГДА для отдающей (холда не было) и для обеих при отмене на стадии REQUESTED —
    // самой частой ветке: холд ставится только при принятии (D-18).
    expect(pushCopyFor('deal:cancelled').body).not.toMatch(/балл/i);
  });

  it('«выбери получателя» ушло вместе со схемой до D-18', () => {
    expect(pushCopyFor('deal:requested').body).not.toMatch(/выбери получателя/i);
  });

  it('текст завершения сделки верен обеим сторонам (роли в payload нет)', () => {
    const { title, body } = pushCopyFor('deal:completed');
    // Прежний текст благодарил за «не дала вещи пылиться» — получательница читала благодарность
    // за чужую вещь.
    expect(`${title} ${body}`).not.toMatch(/пылить|спасибо/i);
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

  it('сделки и чат — разные каналы (иначе болтливый чат не заглушить без потери «тебя выбрали»)', () => {
    expect(pushChannelFor('deal:message')).not.toBe(pushChannelFor('deal:accepted'));
  });
});

describe('шторка перед системным диалогом: ОДИН текст на обе роли', () => {
  const SHEET = readFileSync(
    join(__dirname, '../../components/push/PushPrePrompt.tsx'),
    'utf8',
  );

  it('несёт утверждённый владельцем текст дословно', () => {
    expect(SHEET).toContain("const title = 'Позовём, когда будут новости';");
    expect(SHEET).toContain(
      'Заявку могут подтвердить не сразу, а твою вещь захотят забрать в любой момент',
    );
    expect(SHEET).toContain('Пришлём уведомление, чтобы ты не проверяла вручную.');
  });

  it('не ветвится по роли — иначе половина людей увидит текст не про себя', () => {
    // На iOS системный диалог показывается ровно ОДИН раз за установку: промах ролью стоит
    // не «неудачной формулировки», а единственной попытки объясниться (owner 2026-09-02).
    expect(SHEET).not.toMatch(/role === 'giver'/);
    expect(SHEET).not.toMatch(/PrimerRole/);
    // Старые тексты не должны вернуться ни в каком виде.
    expect(SHEET).not.toContain('Не пропусти заявку');
    expect(SHEET).not.toContain('Позовём, когда ответят');
    expect(SHEET).not.toContain('Хозяйка вещи отвечает не сразу');
  });
});
