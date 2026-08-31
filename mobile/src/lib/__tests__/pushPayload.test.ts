/**
 * Разбор обезличенного конверта. Поле доезжает до JS тремя разными путями (FCM-конверт, APNs,
 * наш собственный локальный показ), и промах здесь означает не «текст чуть хуже», а «тап не ведёт
 * никуда» — то есть весь пуш впустую.
 */
import { pushEnvelopeFrom } from '../pushPayload';

describe('pushEnvelopeFrom', () => {
  it('читает конверт верхним уровнем (iOS/APNs и локальный показ)', () => {
    expect(pushEnvelopeFrom({ event_type: 'deal:accepted', entity_id: 42 })).toEqual({
      eventType: 'deal:accepted',
      entityId: 42,
    });
  });

  it('читает конверт из строки в `body` (так его кладёт FCM-конверт Expo)', () => {
    expect(
      pushEnvelopeFrom({
        title: 'Тебя выбрали',
        body: JSON.stringify({ event_type: 'deal:accepted', entity_id: 42 }),
      }),
    ).toEqual({ eventType: 'deal:accepted', entityId: 42 });
  });

  it('читает конверт из вложенного объекта `body`', () => {
    expect(pushEnvelopeFrom({ body: { event_type: 'item:watched', entity_id: 8 } })).toEqual({
      eventType: 'item:watched',
      entityId: 8,
    });
  });

  it('принимает entity_id строкой (FCM-конверт передаёт data как строки)', () => {
    expect(pushEnvelopeFrom({ event_type: 'deal:message', entity_id: '17' })).toEqual({
      eventType: 'deal:message',
      entityId: 17,
    });
  });

  it('0 означает «сущности нет» и превращается в null', () => {
    expect(pushEnvelopeFrom({ event_type: 'billing:credited', entity_id: 0 })).toEqual({
      eventType: 'billing:credited',
      entityId: null,
    });
  });

  it('мусор в entity_id не роняет разбор — теряется только id', () => {
    expect(pushEnvelopeFrom({ event_type: 'deal:accepted', entity_id: 'ой' })).toEqual({
      eventType: 'deal:accepted',
      entityId: null,
    });
  });

  it('не наш пуш → null (навигацию не трогаем вообще)', () => {
    expect(pushEnvelopeFrom(undefined)).toBeNull();
    expect(pushEnvelopeFrom(null)).toBeNull();
    expect(pushEnvelopeFrom({})).toBeNull();
    expect(pushEnvelopeFrom({ event_type: 42 })).toBeNull();
    expect(pushEnvelopeFrom({ body: 'не json' })).toBeNull();
    expect(pushEnvelopeFrom('строка')).toBeNull();
  });

  it('дробный id усекается, отрицательный отбрасывается', () => {
    expect(pushEnvelopeFrom({ event_type: 'x', entity_id: 4.9 })?.entityId).toBe(4);
    expect(pushEnvelopeFrom({ event_type: 'x', entity_id: -3 })?.entityId).toBeNull();
  });
});
