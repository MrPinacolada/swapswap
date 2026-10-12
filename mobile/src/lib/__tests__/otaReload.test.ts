/**
 * Жёсткое OTA-обновление (владелец 12.10, спека docs/research/analytics-v2-2026-10-12 §8).
 *
 * ПОЧЕМУ ЭТО ТЕСТИРУЕТСЯ ТАК ПОДРОБНО. Перезапуск убивает рантайм, а вместе с ним всё, что не
 * доехало до сервера: результат примерки живёт в модульной переменной и оплачен деньгами; черновик
 * чата и наполовину заполненная форма отдачи не сохраняются нигде. Поэтому «не перезапускать»
 * проверяется по каждому условию отдельно, а свойства экрана, которые обязаны пережить правку,
 * заперты по ИСХОДНИКУ (этот jest компонентов не рендерит, см. `jest.config.js`).
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  OTA_BAR_DELAY_MS,
  OTA_CHECK_INTERVAL_MS,
  OTA_COLD_LIMIT_MS,
  OTA_DECIDE_MS,
  OTA_FAIL_LIMIT,
  OTA_FAIL_PAUSE_MS,
  OTA_OPEN_AWAY_MS,
  OTA_OVERLAY_TEXT,
  OTA_WARM_LIMIT_MS,
  OTA_WATCHDOG_MS,
  isOpening,
  nextOtaFail,
  otaPaused,
  parseOtaApplied,
  parseOtaFail,
  pendingWaitStep,
  shouldCheckForOtaUpdate,
  shouldForceUpdate,
  tryOnBlocksReload,
} from '../otaReload';
import type { OtaForceGate, TryOnSnapshot } from '../otaReload';

const COLD: OtaForceGate = {
  kind: 'cold',
  awayMs: 0,
  busy: false,
  textFieldFocused: false,
  attempted: false,
  paused: false,
};
const WARM: OtaForceGate = { ...COLD, kind: 'warm', awayMs: OTA_OPEN_AWAY_MS };

const src = (rel: string): string => {
  // Промах по пути (файл переименовали/убрали) обязан упасть, а не тихо пройти пустой строкой.
  const text = readFileSync(join(__dirname, '..', '..', '..', rel), 'utf8');
  expect(text.length).toBeGreaterThan(0);
  return text;
};
const host = () => src('src/components/update/OtaReloadHost.tsx');

describe('shouldForceUpdate — поднимать экран обновления или нет', () => {
  it('холодный старт — всегда открытие', () => {
    expect(shouldForceUpdate(COLD)).toBe(true);
  });

  it('возвращение после долгого отсутствия — открытие', () => {
    expect(shouldForceUpdate(WARM)).toBe(true);
  });

  it('короткий выход и обратно — не открытие: посреди дела не перезапускаем', () => {
    // Минутный выход за кодом из СМС или картой (UX-гейт 12.10).
    expect(shouldForceUpdate({ ...WARM, awayMs: OTA_OPEN_AWAY_MS - 1 })).toBe(false);
    expect(OTA_OPEN_AWAY_MS).toBe(5 * 60_000);
  });

  it('занято — молчим (чужой полноэкранный, примерка, черновик, летящий аплоад)', () => {
    expect(shouldForceUpdate({ ...WARM, busy: true })).toBe(false);
    expect(shouldForceUpdate({ ...COLD, busy: true })).toBe(false);
  });

  it('сфокусировано текстовое поле — человек на середине ввода', () => {
    expect(shouldForceUpdate({ ...WARM, textFieldFocused: true })).toBe(false);
  });

  it('экран в этом запуске уже поднимался — второй раз не пробуем', () => {
    expect(shouldForceUpdate({ ...WARM, attempted: true })).toBe(false);
  });

  it('бандл на паузе после двух неудач — не мигаем экраном', () => {
    expect(shouldForceUpdate({ ...COLD, paused: true })).toBe(false);
  });

  it('потолка «раз в 6 часов» больше нет: обновление жёсткое', () => {
    const lib = src('src/lib/otaReload.ts');
    expect(lib).not.toContain('OTA_MIN_INTERVAL_MS');
    expect(lib).not.toContain('msSinceLastReload');
  });
});

describe('isOpening', () => {
  it('холодный старт открытие при любой паузе, возврат — только после порога', () => {
    expect(isOpening('cold', 0)).toBe(true);
    expect(isOpening('warm', OTA_OPEN_AWAY_MS)).toBe(true);
    expect(isOpening('warm', OTA_OPEN_AWAY_MS - 1)).toBe(false);
  });
});

describe('память о неудачах: две подряд на одном бандле — пауза на сутки', () => {
  const now = 1_000_000_000;

  it('счётчик копится на одном бандле и сбрасывается на новом', () => {
    const one = nextOtaFail(null, 'a', now);
    expect(one).toEqual({ updateId: 'a', count: 1, at: now });
    const two = nextOtaFail(one, 'a', now + 1);
    expect(two.count).toBe(2);
    expect(nextOtaFail(two, 'b', now + 2).count).toBe(1);
  });

  it('пауза только для того же бандла и только сутки', () => {
    const two = { updateId: 'a', count: OTA_FAIL_LIMIT, at: now };
    expect(otaPaused(two, 'a', now + 1)).toBe(true);
    expect(otaPaused(two, 'a', now + OTA_FAIL_PAUSE_MS)).toBe(false);
    expect(otaPaused(two, 'b', now + 1)).toBe(false);
    expect(otaPaused({ ...two, count: OTA_FAIL_LIMIT - 1 }, 'a', now + 1)).toBe(false);
    expect(otaPaused(two, null, now + 1)).toBe(false);
    expect(OTA_FAIL_LIMIT).toBe(2);
    expect(OTA_FAIL_PAUSE_MS).toBe(24 * 60 * 60 * 1000);
  });

  it('битая память — как будто неудач не было', () => {
    expect(parseOtaFail(null)).toBeNull();
    expect(parseOtaFail('{')).toBeNull();
    expect(parseOtaFail('{"updateId":1}')).toBeNull();
    expect(parseOtaFail('{"updateId":"a","count":2,"at":5}')).toEqual({ updateId: 'a', count: 2, at: 5 });
  });
});

describe('отметка перезапуска: что новый бандл досылает за старый', () => {
  it('полная отметка — со стадией показа для повтора', () => {
    const raw = JSON.stringify({ from: 'a', cold: true, ms: 1200, shown: { id: 'shown-0001', ms: 40 } });
    expect(parseOtaApplied(raw)).toEqual({
      from: 'a',
      cold: true,
      ms: 1200,
      shown: { id: 'shown-0001', ms: 40 },
    });
  });

  it('отметка без показа (бандл до этой правки) — повторять нечего, applied едет как раньше', () => {
    expect(parseOtaApplied('{"from":null,"cold":false,"ms":5}')).toEqual({
      from: null,
      cold: false,
      ms: 5,
      shown: null,
    });
  });

  it('мусор — без событий; кривой показ — без повтора', () => {
    expect(parseOtaApplied(null)).toBeNull();
    expect(parseOtaApplied('{')).toBeNull();
    expect(parseOtaApplied('null')).toBeNull();
    expect(parseOtaApplied('{"shown":{"id":1,"ms":2}}')?.shown).toBeNull();
  });
});

describe('потолки ожидания (UX-гейт 12.10)', () => {
  it('холодный старт 8 с, возврат 5 с, решение 2,5 с, полоска не раньше 600 мс', () => {
    expect(OTA_COLD_LIMIT_MS).toBe(8_000);
    expect(OTA_WARM_LIMIT_MS).toBe(5_000);
    expect(OTA_DECIDE_MS).toBe(2_500);
    expect(OTA_BAR_DELAY_MS).toBe(600);
  });

  it('проверка и скачивание идут с потолком, а по таймауту пускаем на старом коде', () => {
    const text = host();
    expect(text).toMatch(/within\(Updates\.checkForUpdateAsync\(\), OTA_DECIDE_MS\)/);
    expect(text).toMatch(/within\(Updates\.fetchUpdateAsync\(\), limit\)/);
    expect(text).toContain("giveUp('timeout'");
    expect(text).toContain("report(reason === 'timeout' ? 'timeout' : 'failed'");
  });
});

describe('таймаут — тоже неудача (tester №5, 12.10)', () => {
  it('каждый таймаут идёт через `giveUp`, а `giveUp` запоминает неудачу бандла', () => {
    // Иначе на медленной сети каждый холодный старт стоил бы до 8 с экрана без суточной паузы.
    const text = host();
    expect(text).not.toContain("hide('timeout')"); // мимо `giveUp` таймаут не гасят
    const body = /const giveUp = useCallback\(([\s\S]*?)\n {2}\);/.exec(text)?.[1] ?? '';
    expect(body).toContain('hide(reason, detail)');
    expect(body).toContain('void rememberFail(updateId)');
    // Скачивание шло с нативного старта и не уложилось — тот же путь.
    expect(text).toMatch(/waited === 'timeout'\) return giveUp\('timeout'/);
  });

  it('пока бандл качает нативный модуль, неудача пишется по id из проверки', () => {
    // На медленной сети холодный старт застаёт именно это скачивание. Без id `rememberFail(null)`
    // ничего не пишет, и пауза не включилась бы никогда.
    expect(host()).toContain('let updateId = pendingId.current ?? availableId.current');
  });

  it('две неудачи подряд — сутки без экрана, даже если обе были таймаутами', () => {
    const now = 1_000_000;
    const twice = nextOtaFail(nextOtaFail(null, 'slow', now), 'slow', now + 1);
    expect(otaPaused(twice, 'slow', now + 2)).toBe(true);
  });
});

describe('pendingWaitStep: ожидание нативного скачивания', () => {
  const base = { pending: false, error: undefined, errorAtStart: undefined, now: 0, until: 5_000 };

  it('бандл в слоте — готово', () => {
    expect(pendingWaitStep({ ...base, pending: true })).toBe('ready');
    // Даже если рядом висит ошибка: бандл важнее.
    expect(pendingWaitStep({ ...base, pending: true, error: new Error('x') })).toBe('ready');
  });

  it('скачивание упало ПОСЛЕ начала ожидания — выходим сразу, а не по потолку', () => {
    expect(pendingWaitStep({ ...base, error: new Error('network'), now: 300 })).toBe('failed');
  });

  it('ошибка, висевшая до начала ожидания, — про прошлое скачивание: ждём дальше', () => {
    const old = new Error('old');
    expect(pendingWaitStep({ ...base, error: old, errorAtStart: old, now: 300 })).toBeNull();
    // А новая ошибка поверх старой — уже про это скачивание.
    expect(pendingWaitStep({ ...base, error: new Error('new'), errorAtStart: old })).toBe('failed');
  });

  it('потолок вышел — таймаут; до него — ждём', () => {
    expect(pendingWaitStep({ ...base, now: 4_999 })).toBeNull();
    expect(pendingWaitStep({ ...base, now: 5_000 })).toBe('timeout');
  });

  it('хост спрашивает этот шаг и сверяет ошибку со снимком на старте ожидания', () => {
    const text = host();
    expect(text).toContain('const errorAtStart = downloadErr.current');
    expect(text).toMatch(/pendingWaitStep\(\{[\s\S]{0,160}error: downloadErr\.current/);
    expect(text).toMatch(/downloadErr\.current = downloadError/);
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

  it('шторка примерки ОБРАЗА держит перезагрузку, пока человек в браузере ЮKassa (tester №6)', () => {
    const sheet = src('src/components/wardrobe/LookTryOnSheet.tsx');
    expect(sheet).toMatch(/externalPending \? holdReload\('tryon'\) : undefined/);
    // Метка встаёт ДО ухода в браузер: после `await` было бы поздно — возврат уже случился.
    const buy = /const buy = useCallback\(([\s\S]*?)\n {4}\}, \[/.exec(sheet)?.[1] ?? '';
    const mark = buy.indexOf('setExternalPending(true)');
    const purchase = buy.indexOf('await startPurchase(');
    expect(mark).toBeGreaterThan(-1);
    expect(purchase).toBeGreaterThan(mark);
    // Снимается закрытием шторки, а не возвращением из фона (порядок слушателей AppState не
    // гарантирован, и снятие на нём проигрывало бы гонку с решением о перезапуске).
    expect(sheet).toMatch(/onDismiss=\{\(\) => \{[\s\S]{0,120}setExternalPending\(false\)/);
    const appStateHandler = /AppState\.addEventListener\('change', \(next\) => \{([\s\S]*?)\}\);/.exec(sheet)?.[1] ?? '';
    expect(appStateHandler).not.toBe('');
    expect(appStateHandler).not.toContain('setExternalPending');
  });
});

describe('экран: предохранители перезапуска', () => {
  it('сторож взводится ДО записи отметки и ДО вызова и не зависит от промиса', () => {
    // При УСПЕХЕ `reloadAsync()` не резолвится никогда — рантайм умирает вместе с промисом. А
    // зависшая запись хранилища без сторожа держала бы экран вечно (security L-4, 12.10).
    const text = host();
    const watchdog = text.indexOf('const watchdog = setTimeout(');
    const write = text.indexOf('await AsyncStorage.setItem(OTA_APPLIED_KEY');
    const reload = text.indexOf('Updates.reloadAsync()');
    expect(watchdog).toBeGreaterThan(-1);
    expect(write).toBeGreaterThan(watchdog);
    expect(reload).toBeGreaterThan(write);
    expect(text).toContain('OTA_WATCHDOG_MS');
    expect(OTA_WATCHDOG_MS).toBe(3_000);
  });

  it('сторож сдался, пока писалась отметка, — перезапуска поверх живого приложения нет', () => {
    const text = host();
    const write = text.indexOf('await AsyncStorage.setItem(OTA_APPLIED_KEY');
    const giveUpGuard = text.indexOf('if (lost) return;', write);
    const reload = text.indexOf('Updates.reloadAsync()');
    expect(giveUpGuard).toBeGreaterThan(write);
    expect(giveUpGuard).toBeLessThan(reload);
    // Неудача считается один раз на попытку: сторож и отказ промиса могут прийти оба.
    expect(text).toMatch(/const giveUp = useCallback\(\s*\([\s\S]{0,260}if \(release\.current == null\) return;/);
  });

  it('второй предохранитель — отказ промиса, и ветки успеха у него нет', () => {
    const text = host();
    expect(text).toMatch(/Updates\.reloadAsync\(\)\.catch\(/);
    expect(text).not.toMatch(/Updates\.reloadAsync\(\)\s*\.then\(/);
  });

  it('при отказе экран гаснет молча, попытка израсходована, отказ в логе', () => {
    const text = host();
    expect(text).toMatch(/toValue: 0[\s\S]{0,120}dur\.d2/);
    const attempted = text.indexOf('attempted.current = true');
    const shown = text.indexOf('setVisible(true)');
    expect(attempted).toBeGreaterThan(-1);
    expect(attempted).toBeLessThan(shown);
    expect(text).not.toContain('useToast');
    expect(text).not.toContain('notifyDialog');
    expect(text).toContain('reportClient');
    expect(text).toContain('rememberFail(updateId)');
  });

  it('ушли в фон, пока держали экран, — перезапуск отменяется', () => {
    expect(host()).toContain('cancelled.current = true');
  });

  it('пауза считается от ПЕРВОГО ухода из active', () => {
    expect(host()).toContain('awaySince.current ??= Date.now()');
  });

  it('в телеметрию уезжает стадия-перечисление, а не текст ошибки', () => {
    const lib = src('src/lib/otaReload.ts');
    expect(lib).toMatch(/export type OtaStage = 'shown' \| 'applied' \| 'timeout' \| 'failed' \| 'cancelled'/);
    const text = host();
    expect(text).toContain(
      "trackWithId('client:ota_update', { stage, cold, ms: Date.now() - startedAt })",
    );
    expect(text).not.toMatch(/track(WithId)?\([^)]*message/);
  });

  it('события прошлого перезапуска ставятся в очередь, и только ПОТОМ стирается отметка', () => {
    // tester №2, 12.10: на холодном старте токена ещё нет, события ждут восстановления сессии в
    // телеметрии. Стёртая раньше отметка при смерти процесса в эту секунду уносила их без следа.
    const text = host();
    const effect = text.slice(text.indexOf('Холодный старт: события от прошлого перезапуска'));
    const shownAgain = effect.indexOf("stage: 'shown'");
    const applied = effect.indexOf("stage: 'applied'");
    const erase = effect.indexOf('await AsyncStorage.removeItem(OTA_APPLIED_KEY)');
    expect(shownAgain).toBeGreaterThan(-1);
    expect(applied).toBeGreaterThan(-1);
    expect(erase).toBeGreaterThan(applied);
    expect(erase).toBeGreaterThan(shownAgain);
    // Показ повторяется с ТЕМ ЖЕ id: доехавший до перезапуска дубль гасит серверный dedup.
    expect(effect).toMatch(/mark\.shown\.id,?\s*\)/);
  });

  it('прогресс неопределённый: ни процентов, ни спиннера, ни хаптики', () => {
    const text = host();
    expect(text).not.toContain('downloadProgress');
    expect(text).not.toContain('ActivityIndicator');
    expect(text).not.toMatch(/^import .*haptics/m);
    expect(text).toContain('OTA_BAR_DELAY_MS');
    // Reduced motion: полоска стоит.
    expect(text).toMatch(/!barVisible \|\| reduceMotion/);
  });
});

describe('экран: строка и шов с нативным сплэшем', () => {
  it('строка одна и под замком', () => {
    expect(OTA_OVERLAY_TEXT).toBe('Обновляем приложение. Это займёт несколько секунд');
    const text = host();
    expect(text).toContain('{OTA_OVERLAY_TEXT}');
    expect(text).toContain('announceForAccessibility(OTA_OVERLAY_TEXT)');
    expect(text).not.toContain('Обновляем приложение'); // литерала в компоненте нет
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

  it('метки ставят все места, которые перезагрузка обнуляет', () => {
    expect(src('src/components/feed/TryOnSheet.tsx')).toContain("holdReload('tryon')");
    expect(src('src/components/wardrobe/LookTryOnSheet.tsx')).toContain("holdReload('tryon')");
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

describe('тихая проверка на коротком возвращении', () => {
  const base = { updatePending: false, awayMs: 120_000, msSinceLastCheck: null };

  it('спрашивает на возвращении после отсутствия', () => {
    expect(shouldCheckForOtaUpdate(base)).toBe(true);
  });

  it('не спрашивает, если обновление уже скачано', () => {
    expect(shouldCheckForOtaUpdate({ ...base, updatePending: true })).toBe(false);
  });

  it('не спрашивает на мгновенном переключении между приложениями', () => {
    expect(shouldCheckForOtaUpdate({ ...base, awayMs: 5_000 })).toBe(false);
  });

  it('держит интервал', () => {
    expect(shouldCheckForOtaUpdate({ ...base, msSinceLastCheck: 60_000 })).toBe(false);
    expect(shouldCheckForOtaUpdate({ ...base, msSinceLastCheck: OTA_CHECK_INTERVAL_MS + 1 })).toBe(true);
  });

  it('на коротком возвращении только качает, без перезапуска', () => {
    const chain =
      /Updates\.checkForUpdateAsync\(\)\s*\.then\(\(r\) => \(r\.isAvailable \? Updates\.fetchUpdateAsync\(\) : undefined\)\)[\s\S]*?catch\(\(\) => undefined\);/.exec(
        host(),
      )?.[0] ?? '';
    expect(chain).not.toBe('');
    expect(chain).not.toMatch(/reloadAsync/);
  });
});
