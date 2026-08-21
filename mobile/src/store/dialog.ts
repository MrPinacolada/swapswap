import { create } from 'zustand';

/**
 * Единственный диалог подтверждения на всё приложение — замена системного `Alert.alert`
 * (owner 2026-08-21: «нужно придумать один общий флоу для всех алертов который будет наш
 * а не системный»).
 *
 * Почему store + хост, а не компонент с ref. Три вызова живут в `lib/telegram.ts` и
 * `lib/tgCodeFallback.ts` — это обычные async-функции ВНЕ React-дерева, возвращающие
 * Promise<boolean>. Ref-driven `ui/ConfirmSheet` им недоступен в принципе. Store —
 * единственная форма, которую видно и из компонента, и из голой функции; ровно так же
 * устроен `store/toast.ts`.
 */

/**
 * · `default` — утвердительное действие. Залитая графитовая кнопка.
 * · `danger`  — необратимое действие (удалить, отключить, выйти). Контурная кнопка.
 * · `cancel`  — выход без последствий. Вес зависит от состава диалога, см. AppDialog.
 */
export type DialogTone = 'default' | 'danger' | 'cancel';

export interface DialogAction {
  /** Возвращается из `showDialog`. Для `confirm`/`notify` подставляется автоматически. */
  id: string;
  label: string;
  tone?: DialogTone;
}

export interface DialogRequest {
  title: string;
  body?: string;
  actions: DialogAction[];
}

interface DialogState {
  request: (DialogRequest & { key: number }) | null;
  settle: (id: string | null) => void;
  open: (req: DialogRequest, resolve: (id: string | null) => void) => void;
}

let seq = 0;
/** Живёт вне store: его не должен трогать никто, кроме `open`/`settle`. */
let pending: ((id: string | null) => void) | null = null;

export const useDialog = create<DialogState>((set) => ({
  request: null,
  open: (req, resolve) => {
    // Один слот. Второй диалог поверх первого закрывает первый как ОТМЕНУ (null), а не как
    // подтверждение: разрешить висящий промис «да» за спиной у человека — это и есть способ
    // удалить что-нибудь без спроса.
    pending?.(null);
    pending = resolve;
    seq += 1;
    set({ request: { ...req, key: seq } });
  },
  settle: (id) => {
    const done = pending;
    pending = null;
    set({ request: null });
    done?.(id);
  },
}));

/** Полная форма: сколько угодно действий, возвращает id нажатого либо null (отмена/бэкдроп). */
export function showDialog(req: DialogRequest): Promise<string | null> {
  return new Promise((resolve) => useDialog.getState().open(req, resolve));
}

/**
 * Подтверждение. `true` — человек согласился; `false` — отменил, закрыл бэкдропом или
 * системной кнопкой «назад».
 *
 * `danger: true` по умолчанию: подавляющее большинство подтверждений в приложении —
 * необратимые (удалить образ, удалить шкаф, отменить заявку, выйти). Кто зовёт про
 * безопасное действие, пишет `danger: false` явно.
 */
export function confirmDialog(opts: {
  title: string;
  body?: string;
  confirmLabel: string;
  cancelLabel?: string;
  danger?: boolean;
}): Promise<boolean> {
  return showDialog({
    title: opts.title,
    body: opts.body,
    actions: [
      { id: 'confirm', label: opts.confirmLabel, tone: opts.danger === false ? 'default' : 'danger' },
      { id: 'cancel', label: opts.cancelLabel ?? 'Отмена', tone: 'cancel' },
    ],
  }).then((id) => id === 'confirm');
}

/** Одно-кнопочное сообщение («Уже 5 фото», «Не получилось загрузить»). */
export function notifyDialog(opts: { title: string; body?: string; okLabel?: string }): Promise<void> {
  return showDialog({
    title: opts.title,
    body: opts.body,
    actions: [{ id: 'ok', label: opts.okLabel ?? 'Понятно' }],
  }).then(() => undefined);
}
