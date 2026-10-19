/**
 * Зеркало цепочки примерки образа (D-98, SWAP 2.0 волна 0 §2.1): порядок шагов и кап.
 *
 * Сервер авторитетен: лишнее он режет 422 `look_tryon_too_many`, а шаги присылает сам. Клиент по
 * этим константам строит превью шагов и подсказку «сними лишнее» ДО тапа. Разъезд с бэком уже
 * случался: волна 0 вынесла обувь и опустила кап до 3, а мобилка неделю обещала 4 вещи с обувью.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { TRYON_CHAIN_MAX, TRYON_CHAIN_ORDER } from '../wardrobe';

const BACKEND = join(__dirname, '../../../../backend/app');

describe('цепочка примерки = бэк', () => {
  it('порядок шагов = look_tryon._CHAIN_ORDER', () => {
    const py = readFileSync(join(BACKEND, 'services/look_tryon.py'), 'utf8');
    const block = py.match(/_CHAIN_ORDER: tuple\[LookSlot, \.\.\.\] = \(([^)]*)\)/);
    expect(block).not.toBeNull();
    const slots = [...(block?.[1] ?? '').matchAll(/LookSlot\.([A-Z]+)/g)].map((m) => m[1]);
    expect(slots).toEqual([...TRYON_CHAIN_ORDER]);
    expect(TRYON_CHAIN_ORDER).not.toContain('FOOTWEAR');
  });

  it('кап = wardrobe_tryon_chain_max_garments', () => {
    const py = readFileSync(join(BACKEND, 'core/config.py'), 'utf8');
    const m = py.match(/wardrobe_tryon_chain_max_garments: int = (\d+)/);
    expect(m).not.toBeNull();
    expect(TRYON_CHAIN_MAX).toBe(Number(m?.[1]));
  });
});
