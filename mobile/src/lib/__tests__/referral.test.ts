/**
 * D-132, мобильная часть. Три правила, каждое из которых ломается МОЛЧА: экран остаётся рабочим
 * на вид, а поведение уже неверное. Поэтому они и живут чистыми функциями.
 */
import {
  referralCountLine,
  hasPendingReferral,
  pendingReferrerName,
  referralCallFor,
  referralPromptBody,
  referralPromptTitle,
  referralShareMessage,
  REFERRAL_SHARE_TEXT,
  runReferralShare,
  shouldFetchPendingReferral,
  type ReferralAskGate,
  type ReferralPromptExit,
} from '../referral';

describe('текст приглашения', () => {
  it('утверждён владельцем и уходит дословно', () => {
    expect(REFERRAL_SHARE_TEXT).toBe(
      'Смотри, тут отдают одежду даром. Листаешь как в тиндере, что понравилось, забираешь себе.',
    );
  });

  it('несёт ссылку внутри себя, а не рядом', () => {
    // Ссылка обязана быть ЧАСТЬЮ `message`: поля `url` у нас нет, и если текст уедет без неё,
    // человек получит приглашение, по которому некуда перейти.
    const msg = referralShareMessage('https://swapswap.ru/i/abc123');
    expect(msg).toContain('https://swapswap.ru/i/abc123');
    expect(msg).toBe(`${REFERRAL_SHARE_TEXT}\nhttps://swapswap.ru/i/abc123`);
  });

  it('не поминает соседей (owner-запрет на формулировку)', () => {
    expect(REFERRAL_SHARE_TEXT.toLowerCase()).not.toContain('сосед');
  });
});

describe('runReferralShare', () => {
  const link = 'https://swapswap.ru/i/tok';

  it('ходит за ссылкой ровно один раз и отдаёт её шторке целиком', async () => {
    const share = jest.fn().mockResolvedValue({ action: 'sharedAction' });
    const getLink = jest.fn().mockResolvedValue(link);
    const outcome = await runReferralShare({ getLink, share, copy: jest.fn() });

    expect(getLink).toHaveBeenCalledTimes(1);
    expect(share).toHaveBeenCalledWith(referralShareMessage(link));
    expect(outcome).toBe('opened');
  });

  it('НЕ разбирает результат шторки: закрытая шторка = та же «opened»', async () => {
    // Android возвращает `sharedAction` и когда человек просто закрыл шторку. Любая ветка по
    // результату превращается в тост «отправлено», который врёт в половине случаев.
    const dismissed = await runReferralShare({
      getLink: jest.fn().mockResolvedValue(link),
      share: jest.fn().mockResolvedValue({ action: 'dismissedAction' }),
      copy: jest.fn(),
    });
    expect(dismissed).toBe('opened');
  });

  it('шторка не открылась — тихо кладёт то же самое в буфер', async () => {
    const copy = jest.fn();
    const outcome = await runReferralShare({
      getLink: jest.fn().mockResolvedValue(link),
      share: jest.fn().mockRejectedValue(new Error('no activity')),
      copy,
    });
    expect(outcome).toBe('copied');
    expect(copy).toHaveBeenCalledWith(referralShareMessage(link));
  });

  it('шторка открылась — в буфер НЕ лезем', async () => {
    const copy = jest.fn();
    await runReferralShare({
      getLink: jest.fn().mockResolvedValue(link),
      share: jest.fn().mockResolvedValue(undefined),
      copy,
    });
    expect(copy).not.toHaveBeenCalled();
  });

  it('ссылку не дали — не шарим и не копируем пустоту', async () => {
    const share = jest.fn();
    const copy = jest.fn();
    const outcome = await runReferralShare({
      getLink: jest.fn().mockRejectedValue(new Error('offline')),
      share,
      copy,
    });
    expect(outcome).toBe('failed');
    expect(share).not.toHaveBeenCalled();
    expect(copy).not.toHaveBeenCalled();
  });

  it('и буфер отказал — честное «не получилось», а не молчание', async () => {
    const outcome = await runReferralShare({
      getLink: jest.fn().mockResolvedValue(link),
      share: jest.fn().mockRejectedValue(new Error('no activity')),
      copy: jest.fn(() => {
        throw new Error('no clipboard');
      }),
    });
    expect(outcome).toBe('failed');
  });
});

describe('hasPendingReferral', () => {
  it('пустое тело — приглашения нет', () => {
    expect(hasPendingReferral(null)).toBe(false);
    expect(hasPendingReferral(undefined)).toBe(false);
  });

  it('тело без имени — приглашение ЕСТЬ', () => {
    // Бэк отдаёт тело с пустым `referrer_name`, когда у пригласившей нет имени в профиле. Гейт по
    // имени выкидывал бы ровно эти приглашения молча, а спросить второй раз неоткуда.
    expect(hasPendingReferral({ referrer_name: null })).toBe(true);
    expect(hasPendingReferral({ referrer_name: 'Аня' })).toBe(true);
  });
});

describe('копия шторки', () => {
  it('с именем спрашивает именем', () => {
    expect(referralPromptTitle('Аня')).toBe('Аня зовёт тебя в SWAP');
    // Смысл формулировки: глагол не согласуется по роду, поэтому мужское имя тоже читается верно.
    expect(referralPromptTitle('Дима')).toBe('Дима зовёт тебя в SWAP');
    expect(referralPromptBody('Аня')).toContain('скинули тебе');
    // Род нигде не зашит: ни в заголовке, ни в подписи.
    expect(referralPromptBody('Аня')).not.toMatch(/скинула|пригласила|она\b/);
  });

  it('без имени спрашивает то же самое, но безлично', () => {
    expect(referralPromptTitle(null)).toBe('Тебя пригласили в SWAP');
    expect(referralPromptBody(null)).not.toContain('undefined');
    expect(referralPromptBody(null)).not.toContain('null');
  });

  it('оба вида объясняют, что делает «Это не я»', () => {
    // Отказ обязан читаться как безопасное действие, иначе человек с чужим номером просто закроет
    // шторку — а это молчание, и заявка проживёт свои тридцать дней.
    for (const body of [referralPromptBody('Аня'), referralPromptBody(null)]) {
      expect(body).toContain('«Это не я»');
      expect(body).toContain('забудем');
    }
  });

  it('молчит про баллы, пока начисление на бэке выключено', () => {
    // `REFERRAL_REWARD_POINTS=0`: обещать награду, которой не будет, нельзя.
    const copy = [
      referralPromptTitle('Аня'),
      referralPromptTitle(null),
      referralPromptBody('Аня'),
      referralPromptBody(null),
    ]
      .join(' ')
      .toLowerCase();
    expect(copy).not.toMatch(/балл|бонус|начисл|награда|подар/);
  });

  it('не поминает соседей', () => {
    expect(`${referralPromptBody('Аня')} ${referralPromptBody(null)}`.toLowerCase()).not.toContain(
      'сосед',
    );
  });
});

describe('pendingReferrerName', () => {
  it('имя есть — показываем шторку', () => {
    expect(pendingReferrerName({ referrer_name: 'Аня' })).toBe('Аня');
  });

  it('имени нет — шторка обойдётся без него (но покажется)', () => {
    expect(pendingReferrerName(null)).toBeNull();
    expect(pendingReferrerName(undefined)).toBeNull();
    expect(pendingReferrerName({ referrer_name: null })).toBeNull();
  });

  it('пробелы вместо имени — тоже «нет имени»', () => {
    // Заголовок шторки СОСТОИТ из имени: «Тебя пригласила  » это не вопрос, а поломка.
    expect(pendingReferrerName({ referrer_name: '   ' })).toBeNull();
    expect(pendingReferrerName({ referrer_name: '' })).toBeNull();
  });

  it('обрезает края, но не трогает имя внутри', () => {
    expect(pendingReferrerName({ referrer_name: '  Анна Мария ' })).toBe('Анна Мария');
  });
});

describe('молчание не значит согласие (инвариант 2 спеки)', () => {
  it('на бэк идём ТОЛЬКО по двум явным нажатиям', () => {
    expect(referralCallFor('confirm')).toBe('confirm');
    expect(referralCallFor('decline')).toBe('decline');
  });

  it.each<ReferralPromptExit>(['close', 'backdrop', 'hardware_back', 'sign_out'])(
    'закрытие «%s» не отправляет ничего',
    (exit) => {
      // Начисление возможно только после явного «да». Всё остальное — тишина, и заявка тихо
      // истекает на бэке по TTL.
      expect(referralCallFor(exit)).toBeNull();
    },
  );

  it('ни один исход, кроме confirm, не приводит к начислению', () => {
    const exits: ReferralPromptExit[] = [
      'confirm',
      'decline',
      'close',
      'backdrop',
      'hardware_back',
      'sign_out',
    ];
    expect(exits.filter((e) => referralCallFor(e) === 'confirm')).toEqual(['confirm']);
  });
});

describe('shouldFetchPendingReferral', () => {
  const OK: ReferralAskGate = {
    signedIn: true,
    consentRequired: false,
    onboarding: false,
    asked: false,
  };

  it('вошёл, согласия даны, онбординг позади — спрашиваем', () => {
    expect(shouldFetchPendingReferral(OK)).toBe(true);
  });

  it('не вошёл — ручка авторизована, идти некуда', () => {
    expect(shouldFetchPendingReferral({ ...OK, signedIn: false })).toBe(false);
  });

  it('человек на гейте согласий — приложения для него ещё нет', () => {
    expect(shouldFetchPendingReferral({ ...OK, consentRequired: true })).toBe(false);
  });

  it('идёт онбординг — шторка легла бы поверх первых слайдов', () => {
    expect(shouldFetchPendingReferral({ ...OK, onboarding: true })).toBe(false);
  });

  it('в этом запуске уже спрашивали — второй раз не ходим', () => {
    expect(shouldFetchPendingReferral({ ...OK, asked: true })).toBe(false);
  });
});

describe('счётчик пришедших по ссылке', () => {
  it('молчит на нуле: «пришло 0 человек» это не информация, а укор', () => {
    expect(referralCountLine(0)).toBeNull();
    expect(referralCountLine(-3)).toBeNull();
    expect(referralCountLine(Number.NaN)).toBeNull();
  });

  it('склоняет по-русски на всех классах числительных', () => {
    expect(referralCountLine(1)).toBe('По твоей ссылке уже 1 человек');
    expect(referralCountLine(2)).toBe('По твоей ссылке уже 2 человека');
    expect(referralCountLine(5)).toBe('По твоей ссылке уже 5 человек');
    // Подводные 11-14: по последней цифре напрашивается «человек/человека», верно «человек».
    expect(referralCountLine(11)).toBe('По твоей ссылке уже 11 человек');
    expect(referralCountLine(12)).toBe('По твоей ссылке уже 12 человек');
    expect(referralCountLine(21)).toBe('По твоей ссылке уже 21 человек');
    expect(referralCountLine(22)).toBe('По твоей ссылке уже 22 человека');
    expect(referralCountLine(111)).toBe('По твоей ссылке уже 111 человек');
  });

  it('без глагола: он согласуется по числу иначе, чем существительное', () => {
    // «пришёл 1 / пришли 3 / пришло 7» — три разные формы поверх трёх форм существительного.
    for (const n of [1, 2, 5, 11, 21]) {
      expect(referralCountLine(n)).not.toMatch(/пришёл|пришли|пришло/);
    }
  });
});
