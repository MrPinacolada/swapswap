import { confirmDialog, notifyDialog, showDialog, useDialog } from '../dialog';

/**
 * Стор общего диалога. Компонент-хост (AppDialog) тут не рендерится — jest в проекте только
 * для чистого TS (см. jest.config.js). Поэтому проверяем ровно то, что живёт в сторе: кто
 * что получает по нажатию, и как ведёт себя одиночный слот.
 */

/** Нажать кнопку так, как это делает хост. */
function press(id: string | null): void {
  useDialog.getState().settle(id);
}

function current() {
  const r = useDialog.getState().request;
  if (r == null) throw new Error('диалог не открыт');
  return r;
}

afterEach(() => {
  // Оставленный открытым диалог протёк бы в следующий тест: слот один на модуль.
  if (useDialog.getState().request != null) press(null);
});

describe('showDialog', () => {
  it('кладёт запрос в стор и возвращает id нажатой кнопки', async () => {
    const p = showDialog({
      title: 'Сохранить образ?',
      actions: [
        { id: 'discard', label: 'Не сохранять', tone: 'danger' },
        { id: 'save', label: 'Сохранить' },
        { id: 'stay', label: 'Отмена', tone: 'cancel' },
      ],
    });
    expect(current().title).toBe('Сохранить образ?');
    expect(current().actions).toHaveLength(3);
    press('save');
    await expect(p).resolves.toBe('save');
    expect(useDialog.getState().request).toBeNull();
  });

  it('отдаёт null, когда диалог закрыт бэкдропом или кнопкой «назад»', async () => {
    const p = showDialog({ title: 'Что-нибудь', actions: [{ id: 'ok', label: 'Ок' }] });
    press(null);
    await expect(p).resolves.toBeNull();
  });
});

describe('confirmDialog', () => {
  it('true только на подтверждение', async () => {
    const p = confirmDialog({ title: 'Удалить образ?', confirmLabel: 'Удалить' });
    press('confirm');
    await expect(p).resolves.toBe(true);
  });

  it('false на отмену И на закрытие мимо кнопок', async () => {
    const viaCancel = confirmDialog({ title: 'Удалить?', confirmLabel: 'Удалить' });
    press('cancel');
    await expect(viaCancel).resolves.toBe(false);

    const viaBackdrop = confirmDialog({ title: 'Удалить?', confirmLabel: 'Удалить' });
    press(null);
    await expect(viaBackdrop).resolves.toBe(false);
  });

  it('по умолчанию действие деструктивное, а danger:false делает его утвердительным', async () => {
    const p1 = confirmDialog({ title: 'Удалить?', confirmLabel: 'Удалить' });
    expect(current().actions[0]?.tone).toBe('danger');
    press(null);
    await p1;

    const p2 = confirmDialog({ title: 'В профиль?', confirmLabel: 'В профиль', danger: false });
    expect(current().actions[0]?.tone).toBe('default');
    press(null);
    await p2;
  });

  it('подставляет «Отмена», пока не сказано иное', async () => {
    const p1 = confirmDialog({ title: 'X', confirmLabel: 'Да' });
    expect(current().actions[1]?.label).toBe('Отмена');
    press(null);
    await p1;

    const p2 = confirmDialog({ title: 'X', confirmLabel: 'Да', cancelLabel: 'Остаться' });
    expect(current().actions[1]?.label).toBe('Остаться');
    press(null);
    await p2;
  });
});

describe('notifyDialog', () => {
  it('одна кнопка, закрывается любым исходом', async () => {
    const p = notifyDialog({ title: 'Уже 5 фото', body: 'До 5 фото.' });
    expect(current().actions).toHaveLength(1);
    expect(current().actions[0]?.label).toBe('Понятно');
    press('ok');
    await expect(p).resolves.toBeUndefined();
  });
});

describe('одиночный слот', () => {
  it('второй диалог гасит первый КАК ОТМЕНУ, а не как подтверждение', async () => {
    // Инвариант безопасности: висящий промис нельзя разрешать в «да» — так удаляют без спроса.
    const first = confirmDialog({ title: 'Удалить шкаф?', confirmLabel: 'Удалить' });
    const second = confirmDialog({ title: 'Выйти из аккаунта?', confirmLabel: 'Выйти' });

    await expect(first).resolves.toBe(false);
    expect(current().title).toBe('Выйти из аккаунта?');

    press('confirm');
    await expect(second).resolves.toBe(true);
  });

  it('повторный settle не разрешает уже закрытый промис второй раз', async () => {
    const p = confirmDialog({ title: 'Удалить?', confirmLabel: 'Удалить' });
    press('confirm');
    await expect(p).resolves.toBe(true);
    // Хост может дёрнуть settle ещё раз (например, onRequestClose вдогонку) — это должно быть
    // безобидно, а не уронить приложение и не тронуть чужой промис.
    expect(() => press(null)).not.toThrow();
    expect(useDialog.getState().request).toBeNull();
  });
});
