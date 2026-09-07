# Доп-ресёрч под вариант A «Витрина» (ux-researcher, третий заход, 2026-09-07)

Запрос владельца после выбора A: «доп ресёрч и примерить на эмуляторе». Прицельно по деталям
сборки. В этом прогоне WebFetch работал: открылись `whering.co.uk/faq/*`, `apps.apple.com`,
`acloset.app/support`, Substack Indyx, обзорные блоги, `vinted.co.uk`, W3C. Не открылись: все
`whering.co.uk/thoughts/*` (500 — цитаты только из выдачи), `thredup.com` (403), Medium-гайд Acloset
(403), российские `vtoroe.ru` и `alpinabook.ru` (ECONNREFUSED), Google Play. Классы: **схождение**
(два и более независимых источника) / **один лидер** (первичная страница) / **выдача** (сниппет) /
**первый прогон** (вывод или расчёт исследователя).

## 1. Плитка вещи в сетке 3 колонки

- Indyx делает плотность ручкой: «customize your wardrobe view … 2 items across … 7-items across»
  (один лидер); обзорщик с 200+ вещами: от прокрутки спасает не плотность, а поиск.
- Whering: над сеткой ряд категорий, рядом поиск и ползунки подкатегорий; подписи под миниатюрами
  в справке не упоминаются, бренд/сезон/ткань — поля поиска.
- Stylebook: миниатюры внутри папки-категории; название, бренд, ткань, размер — искомые поля.
- Что подписано под вещью — прямого подтверждения нет ни у кого. Косвенное схождение: раз плотность
  разгоняют до 7 в ряд и продают поиск, подпись в сетке функции поиска не несёт.
- Бейджей на плитке в источниках нет: статус живёт отдельным видом или фильтром (Archive у Save Your
  Wardrobe, storage box у Cladwell, «Not Used in Any Outfit» у Stylebook, My Stats у Whering).

**Что меняем в A:** в ячейке максимум один текстовый слой, приоритет статус > метка происхождения >
название; название приглушить до `muted`, у импортированной вещи с пилюлей «Избранное» не рисовать;
ручку плотности не строить (у Indyx она платная, у нас медиана 2); бейджи «сезон», «не носила»,
«на продажу» не вводить.

## 2. Первый экран и пустое состояние у лидеров

- Whering дословно: «tap the wardrobe icon … Press the plus sign and tap 'Add items'» — три тапа до
  пикера, три источника (один лидер); пустое состояние не документируют.
- Cladwell: сразу после регистрации шкаф из каталога («tap on the items that look similar to
  yours»), свои фото вторым способом, дальше три образа по погоде (схождение двух обзоров).
- Acloset: старт без регистрации; фото с авто-вырезкой, импорт заказов и писем из Gmail, Smart
  Detector; потолок 100 вещей (первичный support).
- Indyx: «upload your own photos, forward shopping receipts, or paste product links»; гайд: «a
  partially digitized closet is still incredibly useful», старт «just 20 items», снимать «category-
  by-category», режимы Sprint и Slow Burn.
- Не закрыто: число тапов у Acloset; что показывают сразу после первой партии у Whering/Indyx.

**Что меняем в A:** seed даёт 1 тап до первой вещи против 3 у Whering — не терять это при
сворачивании материала в пилюлю; порядок источников: галерея партией → полоса избранного → камера
последней; анти-перфекционистская рамка в копирайте (неполный шкаф уже полезен), без чисел; подпись
прелоадера называет, что происходит и сколько ждать; после партии — только «Вещи · 8» в заголовке,
без поздравления.

## 3. Разбор и расхламление внутри шкафа

- Whering (выдача): «scroll through your items and decide what to get rid of (donate, swap or sell)
  from the comfort of your sofa»; вход платится журналом носки (My Stats). Исход (первичная
  страница): партнёр Thrift+ — мешок, они фотографируют и продают. Решение и исполнение разнесены.
- Indyx осознанно против жанра: «There is nothing wrong with decluttering … But there are
  downsides», «sometimes loving something means not giving up on it» (первичный блог).
- Swipewipe (App Store): «Swipe right to keep, left to delete»; третья корзина — закладка «come back
  to it anytime»; сессии по месяцам, счётчик остатка сверху; Undo в источниках не описан.
- Poshmark Closet Clear Out — ценовое событие, не разбор.
- Схождение по третьему исходу: Cladwell «storage box — test out not having it available», гайды
  «put it into storage … set a reminder for 3–6 months», закладка Swipewipe: третий исход везде —
  обратимое убирание с глаз.

**Семь правил для нашей сессии:** видимый конец и счётчик остатка внутри сессии (кап 8), не счётчик
достижений; третий исход по смыслу «убрала с глаз, вернём позже» — назвать срок; не притворяться,
что знаем про носку (сортировка по дате добавления); после «отдаю» — стопка и черновик (цифровой
мешок Thrift+); вход — предложение, выход — в любой момент, разбор не долг; никаких «освободила N»;
ни один исход не называется «выбросить», «избавиться», «удалить».

## 4. Чипы против табов и порог поиска

- Whering: «Tap the categories shown at the top of your wardrobe view», подкатегории за ползунками,
  отдельный FAQ «как сбросить фильтры» — «всё» = состояние сброса, не контейнер (первичный FAQ).
- Indyx: фильтр и поиск по любому атрибуту. Stylebook — контрпример: папки, два тапа до вещи.
- Порога появления фильтров/поиска не документирует никто: у лидеров они есть всегда, пустых
  шкафов у них не бывает. Наши 12 и 30 — наше изобретение (первый прогон).
- На 200+ вещах: у Indyx спасает поиск; про Whering — «lags badly as your closet grows» (выдача).

**Что меняем в A:** «Все» — первый чип и сброс; верхний уровень 5–6 чипов плюс «Из избранного»;
поиск в два шага — лупа в заголовке сетки с 12 вещей, поле с 30 (партия по 10 перебрасывает шкаф
через 12 за два вечера); виртуализация сетки — обязательна на росте.

## 5. Копирайт расхламления без чувства вины

- Whering: «Give your clothes a second life», «How to Declutter Your Wardrobe Without Guilt», но в
  описании разбора — «get rid of». ThredUp: «Clean Out Kit», «second life», «find a home with someone
  new». Vinted: «Ready to declutter your wardrobe?» → «Sell now». Гайды: «giving your items a second
  life», «get it another home», «put it into storage rather than getting rid».
- Русский рынок по умолчанию говорит то, что нам нельзя: «избавиться от хлама», «выбросить»,
  «сдать» (Skillbox, Lenta, techinsider, фонд «Второе дыхание»).

**Кандидаты (проверены по запрещённым словам и числам-обещаниям):** «Отдаю даром»; «Оставляю себе»;
«Пусть послужит ещё» (тост после «отдаю»); «Найдёт нового хозяина»; «Кому-то она пригодится»;
«Убрала с глаз» / «Пусть повисит» (третий исход); «Готово. Две вещи поедут дальше» (итог);
«Стало просторнее»; «Заполним карточку — и вещь появится в ленте». **Запрещённый список экрана:**
избавиться, выбросить, хлам, ненужное, мусор, залежалось, наконец-то, молодец, больше чем в прошлый
раз.

## 6. Что проверить на симуляторе и у живых людей

- Белая вещь на бумаге `#f4ebef`: контраст ~1,17:1 при ориентире 3:1 для графики (WCAG 2.2, SC
  1.4.11, расчёт исследователя); единственный разделитель — «земля» под вещью. Проверка: ряд из трёх
  светлых вещей.
- Тёмная вещь как «дыра» рядом со светлой. Обувь и мелочь при `aspectRatio: 1` и `bottom center`
  — втрое мельче платья, сетка «прыгает» по весу. Брак маски без рамки виден сильнее. Наклон
  `TILTS` при плитке ~105–115pt — углы соседей могут сталкиваться.
- Сгиб на iPhone SE (375×667): заголовок + seed (две плитки + полоса с кнопками) + заголовок сетки
  — единственная вещь уезжает вниз; проверить SE, крупный системный шрифт, Android с масштабом 1,3.
- Кнопка «В шкаф» в горизонтальной полосе: touch-target ≥ 44pt, скролл не срывает нажатие.
- Тихая ссылка «Разобрать» — самый слабый по заметности элемент; проверить в оттенках серого;
  запасной вариант — строка-предложение под первым рядом при первом входе, не кнопка.
- Плашка «Отдана» (12px, −16°) на плитке ~105pt — не режется ли, не спорит ли с наклоном вещи.
- Партия из 8 стабов — три ряда: seed сворачивается после первой готовой вещи, не по старту.
- При нуле вещей заголовок «Вещи · 0» не показывать.

## Источники

- https://whering.co.uk/faq/how-do-i-add-my-own-clothes · https://whering.co.uk/faq/filter-by-category · https://whering.co.uk/faq · https://whering.co.uk/services/give-your-clothes-a-second-life
- https://whering.co.uk/thoughts/wardrobe-clear-out-made-easy (500) · https://whering.co.uk/thoughts/how-to-declutter-your-wardrobe-without-guilt (500)
- https://apps.apple.com/gb/app/whering-your-digital-wardrobe/id1519461680 · https://apps.apple.com/us/app/indyx-wardrobe-outfit-app/id1599179405
- https://www.myindyx.com/blog/how-to-really-spring-clean-your-closet · https://indyxapp.substack.com/p/how-to-digitize-your-closet-without · https://outofofficemode.com/indyx-closet-tracking-app-review/
- https://www.acloset.app/support/ · https://stylewithingrace.com/acloset-review/ · https://stylewithingrace.com/whering-wardrobe-app-review/ · https://stylewithingrace.com/closet-organiser-app-cladwell-review/ · https://thelaurieloo.com/cladwell-review/
- https://www.stylebookapp.com/features.html · https://www.saveyourwardrobe.com/en-gb/for-consumers
- https://apps.apple.com/us/app/photo-cleaner-swipewipe/id1583884012 · https://cleanmymac.com/blog/swipe-wipe-photo-cleaner-review · https://blog.vendoo.co/your-guide-to-a-poshmark-closet-clear-out
- https://www.vinted.co.uk/ · https://madewellforever.thredup.com/pages/about · https://www.thinkoutsidetheclosethouston.com/blog/closet-apps-compared-which-one-actually-helps-you-get-dressed
- https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html
- https://www.techinsider.ru/diy/1622689-jalko-vybrosit-vot-5-sovetov-kotorye-pomogut-vam-bystree-izbavitsya-ot-staryh-i-nenujnyh-veshchei/ · https://skillbox.ru/media/growth/stop-cluttering/ · https://vtoroe.ru/modno-sdat/ (не открылся)
