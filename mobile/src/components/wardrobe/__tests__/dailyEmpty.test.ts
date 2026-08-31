/**
 * §3.3, пустая лента образов. Регресс-замок на дефект 2026-08-26: причина пустоты была одна на все
 * случаи, и текст врал.
 *
 * Что именно ловим. Гард `hidden` (D-121) стоял в разметке ОДНОЙ ветки — той, где у человека уже
 * есть свои образы. Мимо него проходили массовые пути: человек без своих образов, только что
 * убравший сегодняшний; человек с полным шкафом, у которого кончились свежие составы; и самый
 * частый — тот, у кого в шкафу две вещи (медиана первой недели), то есть ровно один комплект.
 * Всем писалось «В шкафу пока нет ничего подходящего под такую погоду» — про шкаф, к которому
 * претензий нет, и про погоду, которая ни при чём. Побочно врала телеметрия: все эти случаи
 * уезжали меткой `weather_exhausted`, а по этому событию UX-гейт собирался решать про порог
 * погодного отсева.
 *
 * Поэтому здесь заперты СВОЙСТВА, а не разметка:
 *   1. у каждой причины свой текст, и ни один текст не встречается дважды;
 *   2. `hidden` перебивает всё остальное — что бы ни говорили прочие флаги;
 *   3. про погоду говорит ровно один текст, и ни один не выносит приговор шкафу там, где шкаф ни
 *      при чём;
 *   4. `state` для телеметрии у причин разный;
 *   5. выход есть всегда, КРОМЕ причины, у которой рабочего выхода не существует — а если кнопку
 *      и гасить, то ровно там, где точно такая же стоит рядом.
 *
 * Второй дефект того же места (2026-08-26, обе линии проверки нашли независимо): отказ запроса был
 * один на все коды. Забаненный (D-22, ручка образа дня стоит за `ActiveUser`) получал «Не
 * получилось загрузить образы на сегодня. Повторить» — постоянный отказ в одежде моргнувшей сети,
 * и жал повтор по кругу. Туда же уезжал 404 «фичи на сервере ещё нет», который вообще не про
 * человека. Отсюда п. 6: повтор предлагается ТОЛЬКО там, где он может сработать.
 */

import {
  DAILY_ABSENT_STATE,
  DAILY_EMPTY_STATE,
  dailyEmptyFailureReason,
  dailyEmptyNote,
  dailyEmptyReason,
  dailyEmptyShowsAction,
  dailyFrameNote,
  missingPhrase,
} from '../dailyEmpty';
import type { DailyEmptyAction, DailyEmptyReason, DailySlateSignals } from '../dailyEmpty';

/** Строка, у которой действие есть. Отдельным хелпером, чтобы «кнопка пропала» падало здесь и
 *  внятно, а не типовой ошибкой на каждой строке проверки. */
function withAction(note: ReturnType<typeof dailyEmptyNote>): DailyEmptyAction {
  if (note.kind === 'none') throw new Error('у этой причины кнопка обязана быть');
  return note;
}

const ALL: DailyEmptyReason[] = [
  'hidden',
  'deficit',
  'variety',
  'rotation',
  'weather',
  'unknown',
  'unavailable',
  'blocked',
];

/** Слейт «образов нет, а претензий ни к чему нет»: флагов нет, погода известна. */
function signals(over: Partial<DailySlateSignals> = {}): DailySlateSignals {
  return { missingGroups: [], hasWeather: true, ...over };
}

describe('dailyEmptyReason', () => {
  it('человек сам убрал образ — это hidden, а не «нечего показать»', () => {
    expect(dailyEmptyReason(signals({ hidden: true }))).toBe('hidden');
  });

  it('hidden перебивает любой другой флаг', () => {
    // Ровно тот путь, который проходил мимо гарда: своих образов нет, алгоритму есть что сказать
    // про шкаф — и всё равно отвечаем на действие человека, а не про шкаф.
    const s = signals({
      hidden: true,
      missingGroups: ['BOTTOMS'],
      varietyShort: true,
      rotationExhausted: true,
    });
    expect(dailyEmptyReason(s)).toBe('hidden');
  });

  it('не хватает группы — deficit, даже если и разнообразия не набралось', () => {
    // Флаги не исключают друг друга: шкаф без низа не даёт и двух разных образов, сервер честно
    // ставит оба. Называем поправимое — «добавь низ» это действие, «добавь вещей» — пожелание.
    expect(dailyEmptyReason(signals({ missingGroups: ['TOPS'], varietyShort: true }))).toBe(
      'deficit',
    );
  });

  it('шкаф не набирает разнообразия — variety, а не погода', () => {
    // Самый частый случай, и до флага он был неотличим от «погода срезала всё».
    expect(dailyEmptyReason(signals({ varietyShort: true }))).toBe('variety');
  });

  it('свежие составы кончились — rotation, а не погода', () => {
    expect(dailyEmptyReason(signals({ rotationExhausted: true }))).toBe('rotation');
  });

  it('флагов нет, погода известна — weather', () => {
    expect(dailyEmptyReason(signals())).toBe('weather');
  });

  it('без погоды винить погоду нельзя — unknown', () => {
    // Провайдер погоды молчит, погодного прохода в этот день не было вовсе. Сказать, почему не
    // собралось, нечем — и выдумывать причину нельзя.
    expect(dailyEmptyReason(signals({ hasWeather: false }))).toBe('unknown');
  });

  it('«запрос упал» флагами не выводится', () => {
    // Отказы выводит `dailyEmptyFailureReason`, и только когда ответа не было вовсе; флагов слейта
    // у них нет и быть не может, поэтому из этой функции они не выходят ни при каком наборе.
    const combos: Partial<DailySlateSignals>[] = [
      {},
      { hasWeather: false },
      { varietyShort: true },
      { rotationExhausted: true },
      { missingGroups: ['TOPS'] },
      { hidden: true },
    ];
    for (const c of combos) {
      expect(dailyEmptyReason(signals(c))).not.toBe('unavailable');
      expect(dailyEmptyReason(signals(c))).not.toBe('blocked');
    }
  });
});

describe('dailyEmptyFailureReason', () => {
  it('моргнувшая сеть и 5xx — временный отказ, про связь', () => {
    expect(dailyEmptyFailureReason('transient')).toBe('unavailable');
  });

  it('ограничение аккаунта — отдельная причина, а не «упала связь»', () => {
    // Ровно тот дефект: 403 забаненному (D-22) уезжал под `unavailable`, то есть человеку
    // показывали транзиентную ошибку с кнопкой «Повторить» на отказ, который не пройдёт никогда.
    expect(dailyEmptyFailureReason('blocked')).toBe('blocked');
  });

  it('404 не даёт строки вовсе — это не состояние человека', () => {
    // Ручки на сервере ещё нет: бэкенд старше приехавшего OTA либо флаг гардероба выключен.
    // Показывать тут ошибку значит назначить человека виноватым в нашем перекосе выката.
    expect(dailyEmptyFailureReason('absent')).toBeNull();
  });

  it('ответа ещё нет — тоже null, но это другой null: там скелетон', () => {
    // Различает их разметка (`slate == null && slateFailure == null`), не эта функция.
    expect(dailyEmptyFailureReason(null)).toBeNull();
    expect(dailyEmptyFailureReason(undefined)).toBeNull();
  });
});

describe('dailyEmptyNote', () => {
  it('у каждой причины свой текст', () => {
    const texts = ALL.map((r) => dailyEmptyNote(r, ['BOTTOMS']).text);
    expect(new Set(texts).size).toBe(ALL.length);
  });

  it('про погоду говорит ровно один текст', () => {
    const weathery = ALL.filter((r) => /погод/i.test(dailyEmptyNote(r, ['BOTTOMS']).text));
    expect(weathery).toEqual(['weather']);
  });

  it('убравшей образ отвечают про её действие и не поминают шкаф', () => {
    const note = dailyEmptyNote('hidden', []);
    expect(note.text).toBe('Образ на сегодня ты убрала. Захочешь другой — собери свой');
    expect(note.kind).toBe('compose');
  });

  it('при нехватке группы текст называет группу и ведёт в добавление', () => {
    const note = withAction(dailyEmptyNote('deficit', ['BOTTOMS']));
    expect(note.text).toBe(
      'Пока не хватает вещей в категории «Низ», чтобы собрать образ на сегодня',
    );
    expect(note.kind).toBe('add');
    expect(note.target).toBe('daily_add');
  });

  it('шкафу из двух вещей говорят про вещи, а не про погоду, и ведут в добавление', () => {
    // Главная причина пустоты по частоте. Группы в тексте нет намеренно: скелет набран, называть
    // нечего — поэтому и пикер открывается общий, без выдуманной категории.
    const note = withAction(dailyEmptyNote('variety', []));
    expect(note.text).toMatch(/вещ/i);
    expect(note.text).not.toMatch(/погод/i);
    expect(note.kind).toBe('add-any');
    expect(note.target).toBe('daily_add');
  });

  it('кончившиеся составы — про сегодняшний результат, а не про вещи и не про бедный шкаф', () => {
    const note = dailyEmptyNote('rotation', []);
    expect(note.text).toBe('Новых сочетаний на сегодня не подберём — завтра попробуем снова');
    expect(note.kind).toBe('compose');
  });

  it('кончившиеся составы ничего не утверждают про вещи и не обещают утро', () => {
    const text = dailyEmptyNote('rotation', []).text;
    // Ответ заморожен до конца суток (B-81), а вещи за это время добавляются: любое «мы это уже
    // показывали» становится ложью ровно для того человека, который сделал, о чём его просили.
    expect(text).not.toMatch(/уже показывал|повторя|шкаф/i);
    // Заморозка снимается по UTC — у московского человека около трёх ночи. «Завтра» правда,
    // «завтра утром» было бы обещанием, которого мы не держим.
    expect(text).not.toMatch(/утр/i);
  });

  it('погодный текст говорит про сегодня, а не выносит приговор шкафу', () => {
    expect(dailyEmptyNote('weather', []).text).toBe('Под сегодняшнюю погоду ничего не сложилось');
  });

  it('упавший запрос — про связь, и кнопка повторяет его, а не уводит в другое место', () => {
    const note = withAction(dailyEmptyNote('unavailable', []));
    expect(note.kind).toBe('retry');
    expect(note.action).toBe('Повторить');
    // Ни слова про шкаф и погоду: мы про них ничего не узнали — ответа не было вовсе.
    expect(note.text).not.toMatch(/шкаф|погод/i);
  });

  it('ограничение аккаунта объясняется словами сервера и без кнопки', () => {
    // Формулировка не своя: ровно эту фразу человек уже слышал на загрузке вещи в шкаф и на смене
    // фигуры (`AppError("account_banned", …)` в бэковом `api/deps.py`). Разъедутся два текста —
    // разъедутся и два запрета в голове у человека.
    const note = dailyEmptyNote('blocked', ['TOPS']);
    expect(note.text).toBe('Аккаунт временно ограничен из-за нарушения');
    // Никакой кнопки: «Повторить» упёрлось бы в тот же отказ, «Собрать» — в него же (сохранение
    // образа идёт в ту же закрытую дверь). Кнопка, которая не сработает, обещает случайность.
    expect(note.kind).toBe('none');
  });

  it('повтор предлагается ровно там, где может сработать', () => {
    // Замок на весь дефект целиком: постоянный отказ не имеет права носить одежду транзиентного.
    const retries = ALL.filter((r) => dailyEmptyNote(r, ['TOPS']).kind === 'retry');
    expect(retries).toEqual(['unavailable']);
  });

  it('незнакомая группа не даёт ни дыры в тексте, ни пикера на пустом месте', () => {
    // Сборка старше бэка: группа приехала, названия для неё нет. «не хватает вещей , чтобы»
    // читается как сбой, а пикер, открытый на несуществующей строке, — как пустой экран. Но и в
    // конструктор не ведём: вещей-то не хватает, собирать не из чего.
    const note = dailyEmptyNote('deficit', ['WAT']);
    expect(note.text).not.toMatch(/ ,/);
    expect(note.kind).toBe('add-any');
  });

  it('ни один текст не обещает чисел', () => {
    // Счётчик образов, который потом не сойдётся, убивает доверие быстрее плохого подбора. Срок
    // окна ротации тоже не называем — он живёт константой на сервере.
    for (const r of ALL) expect(dailyEmptyNote(r, ['TOPS', 'BOTTOMS']).text).not.toMatch(/\d/);
  });

  it('слова «сосед» в текстах нет (запрет владельца)', () => {
    for (const r of ALL) expect(dailyEmptyNote(r, ['TOPS']).text).not.toMatch(/сосед/i);
  });

  it('выход есть у каждой причины, кроме той, у которой его не существует', () => {
    // Тупик без выхода — худший из пустых экранов, но выход обязан РАБОТАТЬ. Под ограничением
    // аккаунта не сработает ни один наш глагол, и кнопка там была бы враньём, а не выходом.
    for (const r of ALL) {
      const note = dailyEmptyNote(r, ['TOPS']);
      expect(note.text.length).toBeGreaterThan(0);
      if (r === 'blocked') {
        expect(note.kind).toBe('none');
        continue;
      }
      const act = withAction(note);
      expect(act.action.length).toBeGreaterThan(0);
      expect(act.a11y.length).toBeGreaterThan(0);
      expect(act.target.length).toBeGreaterThan(0);
    }
  });
});

describe('dailyEmptyShowsAction', () => {
  it('без соседней строки «Собрать» кнопка есть у всех, у кого она вообще есть', () => {
    for (const r of ALL) {
      const note = dailyEmptyNote(r, ['TOPS']);
      expect(dailyEmptyShowsAction(note, { hasComposeRow: false })).toBe(note.kind !== 'none');
    }
  });

  it('строка без действия не рисует кнопку никогда', () => {
    // Иначе разметка нарисовала бы кнопку без подписи и без цели — пустой прямоугольник.
    const note = dailyEmptyNote('blocked', []);
    expect(dailyEmptyShowsAction(note, { hasComposeRow: false })).toBe(false);
    expect(dailyEmptyShowsAction(note, { hasComposeRow: true })).toBe(false);
  });

  it('гасится ровно «Собрать» и ровно под строкой ручной сборки', () => {
    // Два одинаковых глагола в сантиметре друг от друга — та самая путаница, от которой экран уже
    // уходил. Всё остальное соседняя строка не дублирует.
    for (const r of ALL) {
      const note = dailyEmptyNote(r, ['TOPS']);
      expect(dailyEmptyShowsAction(note, { hasComposeRow: true })).toBe(
        note.kind !== 'compose' && note.kind !== 'none',
      );
    }
  });

  it('«Добавить» и «Повторить» не гасятся никогда — иначе текст без единого действия', () => {
    for (const kind of ['add', 'add-any', 'retry'] as const) {
      const r = ALL.find((x) => dailyEmptyNote(x, ['TOPS']).kind === kind);
      expect(r).toBeDefined();
      const note = dailyEmptyNote(r as DailyEmptyReason, ['TOPS']);
      expect(dailyEmptyShowsAction(note, { hasComposeRow: true })).toBe(true);
    }
  });
});

describe('DAILY_EMPTY_STATE', () => {
  it('причины не слипаются в телеметрии', () => {
    const states = ALL.map((r) => DAILY_EMPTY_STATE[r]);
    expect(new Set(states).size).toBe(ALL.length);
  });

  it('ленту без ручки на сервере видно в замере, хотя на экране её не видно', () => {
    // 404 на экране не показывает ничего — и тем нужнее в ряду: это единственный след того, что
    // перекос выката (OTA впереди бэкенда) доехал до живых людей.
    expect(DAILY_ABSENT_STATE).toBe('absent');
    expect(Object.values(DAILY_EMPTY_STATE)).not.toContain(DAILY_ABSENT_STATE);
  });

  it('под weather_exhausted не уезжают чужие случаи', () => {
    // Именно из-за этого событие не годилось для решения по порогу отсева: «скрыла сама»,
    // «составы кончились» и «в шкафу две вещи» считались погодой.
    expect(DAILY_EMPTY_STATE.weather).toBe('weather_exhausted');
    expect(DAILY_EMPTY_STATE.hidden).toBe('hidden');
    expect(DAILY_EMPTY_STATE.rotation).toBe('rotation_exhausted');
    expect(DAILY_EMPTY_STATE.variety).toBe('variety');
  });

  it('под unavailable не уезжает ограничение аккаунта', () => {
    // Ряд `unavailable` заказан как «главная поверхность гардероба не открылась из-за связи».
    // Забаненный там ломает ровно тот вывод, ради которого ряд и собирают.
    expect(DAILY_EMPTY_STATE.unavailable).toBe('unavailable');
    expect(DAILY_EMPTY_STATE.blocked).toBe('blocked');
  });

  it('имена уже собираемых рядов не переехали', () => {
    // `deficit` и `no_weather` собираются с релиза ленты; переименование разорвало бы ряд пополам.
    // `no_weather` смысла не менял — это по-прежнему «флагов нет и погоды нет».
    expect(DAILY_EMPTY_STATE.deficit).toBe('deficit');
    expect(DAILY_EMPTY_STATE.unknown).toBe('no_weather');
  });
});

describe('missingPhrase', () => {
  it('одна группа', () => {
    expect(missingPhrase(['BOTTOMS'])).toBe('в категории «Низ»');
  });

  it('две группы — через «и», а не запятой', () => {
    expect(missingPhrase(['TOPS', 'BOTTOMS'])).toBe('в категориях «Верх» и «Низ»');
  });

  it('незнакомая группа не даёт пустых кавычек', () => {
    // Сервер может завести новую группу раньше клиента; «в категории «»» читается как сбой.
    expect(missingPhrase(['WAT'])).toBe('');
    expect(missingPhrase(['WAT', 'TOPS'])).toBe('в категории «Верх»');
  });
});

describe('dailyFrameNote', () => {
  it('кап исчерпан — говорим прямо и обещаем завтра', () => {
    const note = dailyFrameNote({ hasFrame: false, pending: false, quotaReached: true });
    expect(note).not.toBeNull();
    expect(note).toMatch(/завтра/i);
  });

  it('кадр едет — молчим', () => {
    // Кап мог быть исчерпан ЭТИМ же слейтом чуть раньше, а у карточки цепочка уже идёт: сказать
    // «примерок не будет» тому, кто прямо сейчас смотрит на «Одеваем…», — прямая ложь.
    expect(dailyFrameNote({ hasFrame: false, pending: true, quotaReached: true })).toBeNull();
  });

  it('кадр уже пришёл — молчим', () => {
    expect(dailyFrameNote({ hasFrame: true, pending: false, quotaReached: true })).toBeNull();
  });

  it('кадра не будет по ДРУГОЙ причине — молчим', () => {
    // Нет согласия на трансграничную передачу или в образе нечего надевать: сервер про кап
    // ничего не сказал, и приписывать ему эту причину нельзя — она чинится совсем иначе.
    expect(dailyFrameNote({ hasFrame: false, pending: false, quotaReached: false })).toBeNull();
  });

  it('старый сервер (полей нет) — молчим', () => {
    // Сборка новее бэка: `tryon_pending` и `tryon_quota_reached` не приедут вовсе. Прежнее
    // поведение — ждать, а не объявлять человеку выдуманный кап.
    expect(dailyFrameNote({ hasFrame: false })).toBeNull();
  });

  it('текст не поминает соседей и не обещает часа', () => {
    // Owner-запрет на «соседей» плюс своё: кап отпускает по UTC, а человек живёт по своему
    // времени — обещанный час разъехался бы с правдой на пять часов в Казани.
    const note = dailyFrameNote({ hasFrame: false, pending: false, quotaReached: true }) ?? '';
    expect(note.toLowerCase()).not.toMatch(/сосед/);
    expect(note).not.toMatch(/\d/);
  });
});
