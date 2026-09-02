/**
 * Автоприменение скачанного OTA-обновления.
 *
 * ПОЧЕМУ ЭТО ВООБЩЕ ТЕСТИРУЕТСЯ ТАК ПОДРОБНО. Ошибка здесь стоит не «моргнуло»: применение убивает
 * рантайм, а вместе с ним всё, что не доехало до сервера. Результат примерки живёт в модульной
 * переменной и оплачен деньгами; черновик чата и наполовину заполненная форма отдачи не сохраняются
 * нигде. Ни одна из этих потерь не даёт ошибки на экране — человек просто видит пустое поле и не
 * связывает это ни с чем. Поэтому «не применять» проверяется по каждому условию отдельно.
 *
 * Что заперто по ИСХОДНИКУ, а не вызовом: этот jest компонентов не рендерит (см. `jest.config.js`),
 * а два свойства оверлея пережить правку обязаны — сторож, независимый от промиса (при успехе
 * `reloadAsync()` не резолвится НИКОГДА), и единственная строка на экране.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  OTA_CHECK_INTERVAL_MS,
  shouldCheckForOtaUpdate,
  OTA_MIN_AWAY_MS,
  OTA_MIN_INTERVAL_MS,
  OTA_OVERLAY_TEXT,
  OTA_WATCHDOG_MS,
  shouldApplyOtaUpdate,
  tryOnBlocksReload,
} from '../otaReload';
import type { OtaGate, TryOnSnapshot } from '../otaReload';

const OK: OtaGate = {
  updatePending: true,
  foreground: true,
  awayMs: 5 * 60_000,
  busy: false,
  textFieldFocused: false,
  msSinceLastReload: null,
  attempted: false,
};

const src = (rel: string): string => {
  // Промах по пути (файл переименовали/убрали) обязан упасть, а не тихо пройти пустой строкой.
  const text = readFileSync(join(__dirname, '..', '..', '..', rel), 'utf8');
  expect(text.length).toBeGreaterThan(0);
  return text;
};

describe('shouldApplyOtaUpdate — применять или нет', () => {
  it('всё сошлось: обновление скачано, человека не было минуту, ничего не занято', () => {
    expect(shouldApplyOtaUpdate(OK)).toBe(true);
  });

  it('качать нечего — перезагружаться незачем', () => {
    expect(shouldApplyOtaUpdate({ ...OK, updatePending: false })).toBe(false);
  });

  it('пауза короче минуты — это «отвлёкся», а не «пришёл заново»', () => {
    // Ровно та граница, ради которой триггер вообще привязан к возвращению из фона: лента
    // формально свободна почти всегда, и перезагрузка посреди листания читается как падение.
    expect(shouldApplyOtaUpdate({ ...OK, awayMs: OTA_MIN_AWAY_MS - 1 })).toBe(false);
    expect(shouldApplyOtaUpdate({ ...OK, awayMs: OTA_MIN_AWAY_MS })).toBe(true);
  });

  it('приложение не на переднем плане — перезагрузка ушла бы в чёрный экран', () => {
    // Человек вернулся бы на холодный старт вообще без объяснения: ни поля, ни строки он не видел.
    expect(shouldApplyOtaUpdate({ ...OK, foreground: false })).toBe(false);
  });

  it('занято — молчим (чужой полноэкранный, примерка, черновик, летящий аплоад)', () => {
    expect(shouldApplyOtaUpdate({ ...OK, busy: true })).toBe(false);
  });

  it('сфокусировано текстовое поле — человек на середине ввода', () => {
    // Даже если в поле пусто и черновик занятостью не считается: клавиатура на экране означает,
    // что печатать собираются прямо сейчас.
    expect(shouldApplyOtaUpdate({ ...OK, textFieldFocused: true })).toBe(false);
  });

  it('потолок шесть часов: несколько выкатов схлопываются в ОДНУ перезагрузку', () => {
    expect(shouldApplyOtaUpdate({ ...OK, msSinceLastReload: 0 })).toBe(false);
    expect(
      shouldApplyOtaUpdate({ ...OK, msSinceLastReload: OTA_MIN_INTERVAL_MS - 1 }),
    ).toBe(false);
    expect(shouldApplyOtaUpdate({ ...OK, msSinceLastReload: OTA_MIN_INTERVAL_MS })).toBe(true);
    expect(OTA_MIN_INTERVAL_MS).toBe(6 * 60 * 60 * 1000);
  });

  it('попытка в этом запуске израсходована — второй раз не пробуем', () => {
    // Отказ `reloadAsync` систематический (нет разрешения, обновление отозвано) — без этой
    // отметки поле поднималось бы на каждом возвращении из фона весь день.
    expect(shouldApplyOtaUpdate({ ...OK, attempted: true })).toBe(false);
  });
});

describe('tryOnBlocksReload — примерка держит перезагрузку', () => {
  const IDLE: TryOnSnapshot = {
    open: true,
    stage: 'idle',
    hasResult: false,
    noCredits: false,
    buying: false,
    awaitingExternalReturn: false,
  };

  it('шторка закрыта — не мешает ничем', () => {
    expect(tryOnBlocksReload({ ...IDLE, open: false, hasResult: true })).toBe(false);
  });

  it('открыта, пуста и ничего не ждёт — единственное свободное состояние', () => {
    expect(tryOnBlocksReload(IDLE)).toBe(false);
  });

  it('идёт расчёт — за него уже заплачено', () => {
    expect(tryOnBlocksReload({ ...IDLE, stage: 'busy' })).toBe(true);
  });

  it('результат на экране — на бэке его нет, перезагрузка стирает оплаченное', () => {
    expect(tryOnBlocksReload({ ...IDLE, stage: 'done', hasResult: true })).toBe(true);
    // И даже если стадия успела вернуться в idle (ошибка после показа), кадр всё ещё на экране.
    expect(tryOnBlocksReload({ ...IDLE, hasResult: true })).toBe(true);
  });

  it('касса открыта — перезагрузка увела бы человека с экрана оплаты', () => {
    expect(tryOnBlocksReload({ ...IDLE, noCredits: true })).toBe(true);
    expect(tryOnBlocksReload({ ...IDLE, buying: true })).toBe(true);
  });

  it('ждём возврата из внешней активности — это середина пути, а не «человек отошёл»', () => {
    // Оплата уходит во внешний браузер ЮKassa, и возврат оттуда выглядит как обычное возвращение
    // из фона. Перезагрузка на нём ломает путь, который уже чинили в июле.
    expect(tryOnBlocksReload({ ...IDLE, awaitingExternalReturn: true })).toBe(true);
  });

  it('шторка примерки действительно спрашивает этот критерий', () => {
    const sheet = src('src/components/feed/TryOnSheet.tsx');
    expect(sheet).toContain('tryOnBlocksReload');
    expect(sheet).toMatch(/holdReload\('tryon'\)/);
    // Возврат из внешней активности отмечается в обоих местах, откуда из шторки можно уйти.
    expect(sheet).toMatch(/setExternalPending\(true\)/);
  });
});

describe('оверлей: оба предохранителя', () => {
  const host = () => src('src/components/update/OtaReloadHost.tsx');

  it('сторож взводится ДО вызова и не зависит от промиса', () => {
    // Главный предохранитель: при УСПЕХЕ `reloadAsync()` не резолвится никогда — рантайм умирает
    // вместе с промисом. Значит, «мы всё ещё живы через три секунды» — единственный надёжный
    // признак проигрыша, и таймер обязан стоять раньше самого вызова.
    const text = host();
    const watchdog = text.indexOf('setTimeout(() => hide(');
    const reload = text.indexOf('Updates.reloadAsync()');
    expect(watchdog).toBeGreaterThan(-1);
    expect(reload).toBeGreaterThan(-1);
    expect(watchdog).toBeLessThan(reload);
    expect(text).toContain('OTA_WATCHDOG_MS');
    expect(OTA_WATCHDOG_MS).toBe(3_000);
  });

  it('второй предохранитель — отказ промиса, и он НЕ единственный', () => {
    const text = host();
    expect(text).toMatch(/Updates\.reloadAsync\(\)\s*\.catch\(/);
    // Ветки успеха у промиса нет и быть не может: `.then` после reloadAsync означал бы код,
    // который никогда не выполнится, и молчаливую надежду на резолв.
    expect(text).not.toMatch(/Updates\.reloadAsync\(\)\s*\.then\(/);
  });

  it('при отказе оверлей гаснет, а попытка остаётся израсходованной', () => {
    const text = host();
    // Гашение — обратный кроссфейд к нулю, под ним тот же живой экран.
    expect(text).toMatch(/toValue: 0[\s\S]{0,120}dur\.d2/);
    // Отметка ставится ДО показа, а не после успеха: после успеха ставить её некому.
    const attempted = text.indexOf('attempted.current = true');
    const shown = text.indexOf('setVisible(true)');
    expect(attempted).toBeGreaterThan(-1);
    expect(attempted).toBeLessThan(shown);
    // Молчим: ни тоста, ни диалога — человек обновления не просил и ничего не потерял.
    expect(text).not.toContain('useToast');
    expect(text).not.toContain('notifyDialog');
    // Но в лог отказ уходит: систематически падающий reloadAsync иначе не виден вовсе.
    expect(text).toContain('reportClient');
  });

  it('третий предохранитель: ушли в фон, пока держали поле — применение отменяется', () => {
    expect(host()).toContain('cancelled.current = true');
  });

  it('пауза считается от ПЕРВОГО ухода из active', () => {
    // iOS шлёт `inactive` не только по дороге в фон, но и по дороге обратно (шторка уведомлений,
    // переключатель приложений). Безусловная запись обнуляла бы паузу ровно перед тем кадром, где
    // её надо измерить, и порог в минуту не проходил бы там никогда.
    expect(host()).toContain('awaySince.current ??= Date.now()');
  });

  it('в телеметрию уезжает перечислимая причина, а не текст ошибки', () => {
    // D-60/legal-gate: свободный текст в аналитику не возят. Подробность отказа нужна в логах.
    const text = host();
    expect(text).toMatch(/reason: 'cancelled' \| 'watchdog' \| 'rejected'/);
    expect(text).toContain("track('client:ota_reload_failed', { reason })");
  });

  it('ни спиннера, ни прогресс-бара, ни хаптики', () => {
    // Хаптики нет по грамматике `lib/haptics.ts`: все пять глаголов отвечают на ДЕЙСТВИЕ
    // человека, а перезагрузка — не его действие (прецедент — `OfflineChip`, отказ по той же
    // причине). Спиннер сказал бы «сломалось» и разрушил бы шов с нативным сплэшем.
    const text = host();
    expect(text).not.toContain('ActivityIndicator');
    expect(text).not.toContain('ProgressBar');
    expect(text).not.toMatch(/^import .*haptics/m);
    expect(text).not.toMatch(/haptics\.\w+\(/);
  });
});

describe('оверлей: шов с нативным сплэшем', () => {
  it('строка одна и под замком', () => {
    expect(OTA_OVERLAY_TEXT).toBe('Секунду, обновляем');
    const text = src('src/components/update/OtaReloadHost.tsx');
    // Рисуется КОНСТАНТА: ту же строку объявляет скринридеру `announceForAccessibility`, и
    // разъехаться этим двум нельзя.
    expect(text).toContain('{OTA_OVERLAY_TEXT}');
    expect(text).toContain('announceForAccessibility(OTA_OVERLAY_TEXT)');
    expect(text).not.toContain('Секунду, обновляем'); // литерала в компоненте нет
  });

  it('марка — тот же файл и та же ширина, что у нативного сплэша', () => {
    // Весь приём держится на том, что на границе перезагрузки не меняется НИЧЕГО, кроме
    // исчезающего текста. Разъедься ширина или файл — появится прыжок, который читается как сбой.
    const app = JSON.parse(src('app.json')) as {
      expo: { plugins: (string | [string, Record<string, unknown>])[] };
    };
    const splash = app.expo.plugins.find(
      (p): p is [string, Record<string, unknown>] =>
        Array.isArray(p) && p[0] === 'expo-splash-screen',
    );
    expect(splash).toBeDefined();
    expect(splash?.[1].image).toBe('./assets/splash-icon.png');

    const text = src('src/components/update/OtaReloadHost.tsx');
    expect(text).toContain("require('../../../assets/splash-icon.png')");
    expect(text).toContain(`const MARK_SIZE = ${String(splash?.[1].imageWidth)}`);
    expect(text).toContain("resizeMode=\"contain\"");
  });

  it('поле непрозрачное, на весь экран и рисуется модалкой', () => {
    const text = src('src/components/update/OtaReloadHost.tsx');
    // Полноэкранных нативных модалок в приложении семь: absolute-слой их не перекроет.
    expect(text).toMatch(/<Modal[\s\S]{0,120}statusBarTranslucent/);
    expect(text).toMatch(/field: \{ flex: 1, backgroundColor: color\.splashBg \}/);
    // Проявление — только opacity и только нативным драйвером (кадры считает не JS-поток).
    expect(text).toContain('useNativeDriver: true');
  });
});

describe('реестр занятости', () => {
  const registry = () => src('src/store/fullScreen.ts');

  it('решение о перезагрузке спрашивает ОДИН список, а не свой', () => {
    const text = registry();
    // `reloadBusy` — надстройка над тем же реестром: полноэкранное место плюс метки плюс аплоады.
    expect(text).toMatch(/export function reloadBusy\(\)[\s\S]{0,400}fullScreenBusy\(\)/);
    expect(text).toContain('uploadsInFlight()');
    expect(text).toContain('export function holdReload');
    // Оверлей вписан и в первый ярус: пока он на экране, чужой полноэкранный поднимать некуда.
    expect(text).toMatch(/holdingReload\(OTA_OVERLAY\)/);
  });

  it('метки ставят все четыре места, которые перезагрузка обнуляет', () => {
    expect(src('src/components/feed/TryOnSheet.tsx')).toContain("holdReload('tryon')");
    expect(src('src/screens/deal/DealChatScreen.tsx')).toContain("holdReload('chat-draft')");
    expect(src('src/screens/upload/UploadItemScreen.tsx')).toContain("holdReload('item-form')");
    // Аплоады метку не ставят — их считает сам транспорт, чтобы список call-site'ов не разъезжался.
    expect(src('src/api/client.ts')).toMatch(/beginUpload\(\)[\s\S]{0,300}doneUploading\(\)/);
  });

  it('снятие метки будит тех, кто ждёт свободного полноэкранного места', () => {
    // Отказ `reloadAsync` — единственный случай, когда оверлей уходит, не забрав рантайм. Без
    // подписки на реестр разовый показ соседа висел бы в ожидании до чужого изменения.
    expect(registry()).toMatch(/useReloadHolds,?\s*\n?\s*\]\.forEach/);
  });
});

describe('форма отдачи: «пусто» и «есть что терять» считаются одним снимком', () => {
  it('оба литерала перечисляют одни и те же поля', () => {
    // Сравнение идёт по СТРОКЕ: поле, добавленное в один объект и забытое в другом, тихо сделало
    // бы форму «всегда непустой», то есть навсегда выключило бы автообновление у всех, кто хоть
    // раз открыл экран отдачи.
    const lines = src('src/screens/upload/UploadItemScreen.tsx').split('\n');
    const keysAfter = (marker: string): string[] => {
      const start = lines.findIndex((l) => l.includes(marker));
      expect(start).toBeGreaterThan(-1);
      const out: string[] = [];
      for (let i = start + 1; i < lines.length; i += 1) {
        const line = lines[i] ?? '';
        if (/^\s*\}\);/.test(line)) break;
        const m = /^\s*([A-Za-z_$][\w$]*)\s*[,:]/.exec(line);
        if (m?.[1]) out.push(m[1]);
      }
      expect(out.length).toBeGreaterThan(0);
      return out;
    };
    expect(keysAfter('const BLANK_SNAPSHOT = JSON.stringify({')).toEqual(
      keysAfter('const snapshot = JSON.stringify({'),
    );
  });
});

describe('фон оверлея совпадает с нативным сплэшем', () => {
  const HOST = readFileSync(join(__dirname, '../../components/update/OtaReloadHost.tsx'), 'utf8');
  const THEME = readFileSync(join(__dirname, '../../theme.ts'), 'utf8');
  const APP_JSON = JSON.parse(readFileSync(join(__dirname, '../../../app.json'), 'utf8'));

  const splashPlugin = (APP_JSON.expo.plugins as unknown[]).find(
    (p): p is [string, { backgroundColor?: string; imageWidth?: number }] =>
      Array.isArray(p) && p[0] === 'expo-splash-screen',
  );

  it('оверлей берёт splashBg, а не bg', () => {
    // Смысл приёма: на стыке перезагрузки не меняется ничего, кроме исчезающей строки. Возьми
    // здесь `bg` — и поле дёрнется из тёплого в холодный ровно там, где шов и убирают.
    expect(HOST).toMatch(/backgroundColor: color\.splashBg/);
    expect(HOST).not.toMatch(/backgroundColor: color\.bg\b/);
  });

  it('splashBg равен фону нативного сплэша из app.json', () => {
    // Значение впекается в сборку, JS его оттуда не читает — поэтому зеркало руками, и поэтому
    // замок. Правишь app.json — правь theme.ts, иначе стык разъедется молча.
    const native = splashPlugin?.[1]?.backgroundColor;
    expect(native).toBeTruthy();
    const token = /splashBg: '(#[0-9a-fA-F]{6})'/.exec(THEME)?.[1];
    expect(token?.toLowerCase()).toBe(native?.toLowerCase());
  });

  it('марка совпадает со сплэшем по файлу и ширине', () => {
    expect(splashPlugin?.[1]?.imageWidth).toBe(160);
    expect(HOST).toMatch(/splash-icon\.png/);
    expect(HOST).toMatch(/const MARK_SIZE = 160;/);
  });
});

describe('когда спрашивать сервер про обновление', () => {
  const base = { updatePending: false, awayMs: 120_000, msSinceLastCheck: null };

  it('спрашивает на возвращении после долгого отсутствия', () => {
    expect(shouldCheckForOtaUpdate(base)).toBe(true);
  });

  it('не спрашивает, если обновление уже скачано: искать нечего', () => {
    expect(shouldCheckForOtaUpdate({ ...base, updatePending: true })).toBe(false);
  });

  it('не спрашивает на коротком переключении между приложениями', () => {
    // Свернул глянуть номер телефона и вернулся — это не «человек ушёл».
    expect(shouldCheckForOtaUpdate({ ...base, awayMs: 5_000 })).toBe(false);
  });

  it('держит интервал: десятки возвращений за день не превращаются в десятки запросов', () => {
    expect(shouldCheckForOtaUpdate({ ...base, msSinceLastCheck: 60_000 })).toBe(false);
    expect(shouldCheckForOtaUpdate({ ...base, msSinceLastCheck: OTA_CHECK_INTERVAL_MS + 1 })).toBe(
      true,
    );
  });

  it('проверка НЕ смотрит на занятость и потолок применения', () => {
    // Отдельный гейт сознательно: фоновый запрос ничего не показывает и ничего не прерывает.
    // Свяжи его с занятостью — и приложение перестанет узнавать про обновления, пока открыта
    // шторка, теряя проверки без всякой причины.
    const src = readFileSync(join(__dirname, '../otaReload.ts'), 'utf8');
    const fn = /export function shouldCheckForOtaUpdate[\s\S]*?\n}/.exec(src)?.[0] ?? '';
    expect(fn).not.toMatch(/busy|textFieldFocused|attempted|msSinceLastReload/);
  });
});

describe('проверка вписана в возвращение из фона', () => {
  const HOST = readFileSync(join(__dirname, '../../components/update/OtaReloadHost.tsx'), 'utf8');

  it('качает обновление, но применяет его НЕ в этом же возвращении', () => {
    expect(HOST).toMatch(/shouldCheckForOtaUpdate\(\{/);
    expect(HOST).toMatch(/checkForUpdateAsync\(\)/);
    expect(HOST).toMatch(/fetchUpdateAsync\(\)/);
    // Никакого reloadAsync внутри цепочки скачивания: применение остаётся на следующий раз.
    const chain = /Updates\.checkForUpdateAsync\(\)[\s\S]*?catch\(\(\) => undefined\);/.exec(HOST)?.[0] ?? '';
    expect(chain).not.toMatch(/reloadAsync/);
  });

  it('падение проверки не роняет приложение: дев-клиент бросает штатно', () => {
    expect(HOST).toMatch(/catch\(\(\) => undefined\)/);
  });
});
