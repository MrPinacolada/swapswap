/* eslint-disable import/first -- `jest.mock` поднимается выше импортов, а фабрика мока читает
   `let` над ней: тестируемый модуль обязан импортироваться ПОСЛЕ. */
/**
 * Счётчики недоехавших кадров.
 *
 * Зачем под тестом. Разбор обращения #3 (06.09.2026, «не вижу фото вещей») встал ровно потому,
 * что сказать было нечего: на сервере все кадры отдавались 200, а дошли ли они до телефона — не
 * знал никто. Эти два числа существуют, чтобы такой вопрос закрывался за минуту, и ошибка в них
 * не видна ни на одном экране: она проявится через недели, в момент следующего такого разбора.
 *
 * Самый дорогой из здешних промахов — имя ключа props. Серверный анти-ПД-гард режет «photo»,
 * «image» и «url», а роутер аналитики на такой ключ дропает СОБЫТИЕ ЦЕЛИКОМ. Ключ вида
 * `photo_errors` тихо унёс бы `client:session_end` — единственное событие, кормящее KPI, — и
 * заметили бы это по пропавшим графикам, а не по этой правке.
 */
const logged: { level: string; msg: string }[] = [];

jest.mock('../clientLog', () => ({
  __esModule: true,
  reportClient: (level: string, msg: string) => {
    logged.push({ level, msg });
  },
}));

import {
  mediaCounters,
  mediaOrigin,
  noteMediaFailure,
  noteMediaRetry,
  resetMediaCounters,
} from '../mediaErrors';

beforeEach(() => {
  logged.length = 0;
  resetMediaCounters();
});

describe('имена ключей props', () => {
  // Дословная копия второго эшелона гарда из backend/app/services/analytics.py. Здесь она
  // намеренно продублирована, а не импортирована: это два независимых проекта без общих типов
  // (CLAUDE.md), и замок должен падать в мобильном CI, до выката.
  const FORBIDDEN = [
    'phone',
    'email',
    'lat',
    'lon',
    'geo',
    'district',
    'url',
    'photo',
    'image',
    'avatar',
    'token',
    'device',
    'address',
    'name',
  ];

  it('не содержат подстрок, на которых сервер дропнет всё событие', () => {
    for (const key of Object.keys(mediaCounters())) {
      for (const bad of FORBIDDEN) {
        expect(key.toLowerCase()).not.toContain(bad);
      }
    }
  });

  it('ключи ровно те, что читает аналитика', () => {
    expect(Object.keys(mediaCounters()).sort()).toEqual(['media_fail', 'media_retry']);
  });
});

describe('счётчики', () => {
  it('повтор и провал считаются раздельно', () => {
    // Разные вопросы: media_retry — «канал плохой, но кадр человек увидел», media_fail —
    // «не увидел». Одно число склеило бы решения, которые принимаются по-разному.
    noteMediaRetry();
    noteMediaRetry();
    noteMediaFailure('https://uploads.swapswap.ru/swap-public/items/a.jpg', 'timeout');
    expect(mediaCounters()).toEqual({ media_retry: 2, media_fail: 1 });
  });

  it('сброс на границе эпизода обнуляет всё', () => {
    noteMediaRetry();
    noteMediaFailure('https://uploads.swapswap.ru/swap-public/items/a.jpg', 'timeout');
    resetMediaCounters();
    expect(mediaCounters()).toEqual({ media_retry: 0, media_fail: 0 });
  });
});

describe('дроссель лога', () => {
  it('в лог уезжает не больше пяти примеров, счётчик при этом продолжает расти', () => {
    // У /client-logs антифлуд 30 POST/час на аккаунт. На мёртвом канале падает КАЖДЫЙ кадр —
    // без дросселя мы забили бы собственный лог и потеряли настоящие краши.
    for (let i = 0; i < 40; i++) {
      noteMediaFailure(`https://uploads.swapswap.ru/swap-public/items/${i}.jpg`, 'timeout');
    }
    expect(logged).toHaveLength(5);
    expect(mediaCounters().media_fail).toBe(40);
  });

  it('последняя строка честно говорит, что дальше только счётчик', () => {
    for (let i = 0; i < 6; i++) {
      noteMediaFailure('https://uploads.swapswap.ru/swap-public/items/a.jpg', 'timeout');
    }
    expect(logged.at(-1)?.msg).toContain('дальше только счётчик');
  });

  it('уровень — warn: это не краш приложения', () => {
    noteMediaFailure('https://uploads.swapswap.ru/swap-public/items/a.jpg', 'timeout');
    expect(logged[0]?.level).toBe('warn');
  });
});

describe('mediaOrigin', () => {
  it('оставляет хост и бакет, срезает имя файла', () => {
    expect(mediaOrigin('https://uploads.swapswap.ru/swap-public/items/abc123.jpg')).toBe(
      'https://uploads.swapswap.ru/swap-public/items',
    );
  });

  it('срезает подпись presigned-ссылки', () => {
    // Строки этого лога выдаются наружу через GET /admin/logs/dump — подписи там делать нечего.
    const uri =
      'https://uploads.swapswap.ru/swap-private/avatars/abc.jpg?X-Amz-Signature=deadbeef&X-Amz-Expires=3600';
    expect(mediaOrigin(uri)).toBe('https://uploads.swapswap.ru/swap-private/avatars');
    expect(mediaOrigin(uri)).not.toContain('deadbeef');
  });

  it('не роняется на локальном файле и на мусоре', () => {
    expect(mediaOrigin('file:///var/mobile/tmp/photo.jpg')).toContain('file://');
    expect(() => mediaOrigin('')).not.toThrow();
  });

  it('строка ошибки в логе несёт причину, но не имя файла', () => {
    noteMediaFailure(
      'https://uploads.swapswap.ru/swap-private/avatars/secret-name.jpg?X-Amz-Signature=deadbeef',
      'Software caused connection abort',
    );
    const msg = logged[0]?.msg ?? '';
    expect(msg).toContain('swap-private/avatars');
    expect(msg).toContain('connection abort');
    expect(msg).not.toContain('secret-name');
    expect(msg).not.toContain('deadbeef');
  });
});
