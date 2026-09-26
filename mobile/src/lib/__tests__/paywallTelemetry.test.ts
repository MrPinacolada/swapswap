/**
 * D-160: `client:paywall` — одно «показан» на открытие, `cassa` честно, «закрыли без оплаты»
 * только при кассе с пакетами и без нажатого «Оплатить». Плюс проводка в обеих шторках.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { paywallSession } from '../paywallTelemetry';

// Настоящая отправка тянет API-клиент и AppState из RN; здесь её подменяет `send` в сессии.
jest.mock('../telemetry', () => ({ track: jest.fn() }));

type Sent = { type: string; props: Record<string, string | number | boolean> };

function session(wallet: 'tryon' | 'look' = 'tryon') {
  const sent: Sent[] = [];
  const s = paywallSession(wallet, (type, props) => sent.push({ type, props }));
  return { s, sent };
}

describe('paywallSession', () => {
  it('показ — один раз на открытие, с триггером и признаком кассы', () => {
    const { s, sent } = session();
    s.shown('open_zero', true);
    s.shown('after_last', true); // та же встреча со стеной — второй раз не считается
    expect(sent).toEqual([
      {
        type: 'client:paywall',
        props: { wallet: 'tryon', event: 'shown', trigger: 'open_zero', cassa: true },
      },
    ]);
    s.reset();
    s.shown('api_402', false);
    expect(sent[1]?.props).toEqual({
      wallet: 'tryon',
      event: 'shown',
      trigger: 'api_402',
      cassa: false,
    });
  });

  it('выбор пакета и закрытие без оплаты — только при кассе с пакетами', () => {
    const { s, sent } = session('look');
    s.shown('api_402', true);
    s.packSelected('look_5');
    s.closed();
    s.closed(); // повторный onDismiss того же открытия
    expect(sent.map((e) => e.props.event)).toEqual(['shown', 'pack_selected', 'closed']);
    expect(sent[1]?.props).toEqual({ wallet: 'look', event: 'pack_selected', pack: 'look_5' });
    expect(sent[2]?.props).toEqual({ wallet: 'look', event: 'closed' });
  });

  it('касса выключена или iOS: пакетов нет — ни выбора, ни «закрыли без оплаты»', () => {
    const { s, sent } = session();
    s.shown('open_zero', false);
    s.packSelected('tryon_10');
    s.closed();
    expect(sent.map((e) => e.props.event)).toEqual(['shown']);
  });

  it('нажали «Оплатить» — закрытие не считается уходом без оплаты', () => {
    const { s, sent } = session();
    s.shown('after_last', true);
    s.payTapped();
    s.closed();
    expect(sent.map((e) => e.props.event)).toEqual(['shown']);
  });

  it('закрыли, не увидев стену, — ничего', () => {
    const { s, sent } = session();
    s.closed();
    expect(sent).toEqual([]);
  });
});

describe('проводка в шторках', () => {
  const SRC = join(__dirname, '..', '..');
  const read = (p: string) => readFileSync(join(SRC, p), 'utf8');

  it.each([
    ['components/feed/TryOnSheet.tsx', 'tryon'],
    ['components/wardrobe/LookTryOnSheet.tsx', 'look'],
  ])('%s: сессия, сброс на открытии, показ, пакет, оплата, закрытие', (file, wallet) => {
    const src = read(file);
    expect(src).toContain(`paywallSession('${wallet}')`);
    expect(src).toMatch(/paywall\.reset\(\);/);
    expect(src).toMatch(/paywall\.shown\('api_402'/);
    expect(src).toMatch(/paywall\.packSelected\(p\.key\)/);
    expect(src).toMatch(/paywall\.payTapped\(\);/);
    expect(src).toMatch(/paywall\.closed\(\)/);
  });

  it('шторка вещи: стена и на входе, и после последней примерки', () => {
    const src = read('components/feed/TryOnSheet.tsx');
    expect(src).toMatch(/applyBalance\(known, 'open_zero'\)/);
    expect(src).toMatch(/applyBalance\(out\.remaining_today, 'after_last'\)/);
  });
});
