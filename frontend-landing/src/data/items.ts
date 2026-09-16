// Clothing-only sample items (D-02 categories; points = round(base × condition_factor)).
// Гео — Казань, районы реальные (owner 2026-07-30: колода и подписи заданы дословно им).
// Фото сверены глазами 2026-07-30: каждое соответствует своей подписи. NB: в
// backend/app/dev_seed.py два из этих ID подписаны наоборот (1611312449408 — джинсовая куртка,
// 1539533113208 — пальто), здесь верно.
import dressAvif from '../assets/deck-dress.avif'
import dressWebp from '../assets/deck-dress.webp'
import sweaterAvif from '../assets/deck-sweater.avif'
import sweaterWebp from '../assets/deck-sweater.webp'
import bagAvif from '../assets/deck-bag.avif'
import bagWebp from '../assets/deck-bag.webp'
import jeansAvif from '../assets/deck-jeans.avif'
import jeansWebp from '../assets/deck-jeans.webp'
import coatAvif from '../assets/deck-coat.avif'
import coatWebp from '../assets/deck-coat.webp'
import sneakersAvif from '../assets/deck-sneakers.avif'
import sneakersWebp from '../assets/deck-sneakers.webp'

/** Один кадр в двух кодировках: AVIF основной, WebP — фолбэк для браузеров без AVIF. */
export interface Photo {
  avif: string
  webp: string
}

export interface Item {
  id: string
  title: string
  cond: string
  geo: string
  dist: string
  points: number
  photo: Photo
}

// Кадры лежат в репозитории, а не тянутся с images.unsplash.com (2026-09-16). Причина: из РФ
// без VPN Unsplash CDN не открывается, и герой-лента у части аудитории стояла пустыми
// прямоугольниками. Файлы в src/assets/ — это те же кадры, скачанные по тем же URL, что стояли
// здесь раньше (кроп, фокус-точка кроссовок и q=62 сохранены):
//   photo-1496747611176-843222e1e57c  dress     photo-1574201635302-388dd92a4c3f  sweater
//   photo-1605733513597-a8f8341084e6  bag       photo-1602293589930-45aad59ba3ab  jeans
//   photo-1539533113208-f6df8cc8b543  coat      photo-1664432653830-ff49370bda9a  sneakers
//   ?w=480&h=624&fit=crop&crop=entropy&q=62, у кроссовок crop=focalpoint&fp-x=0.5&fp-y=0.42&fp-z=1.8
// Побочный плюс: минус четвёртый origin (DNS+TCP+TLS перед самой поздней волной запросов) и
// минус утечка IP посетителя на зарубежный CDN.
//
// РАЗМЕР И КАЧЕСТВО — не косметика, а самая тяжёлая вещь на странице (owner-фидбэк 2026-08-22:
// «лендинг грузится очень долго на медленном инете»). Шесть кадров герой-ленты весили 379 КБ на
// первой загрузке — больше, чем JS (68) и CSS (15) вместе, и вдвое больше всех шрифтов. Они же
// приходят ПОСЛЕДНЕЙ волной: preload-сканер их не видит (#app пуст, <img> живут в шаблоне Vue),
// так что запрос уходит только после того, как скачался и выполнился бандл. Пока байты не
// доехали, карточки — пустые прямоугольники (.rcard__img { opacity: 0 }), то есть герой
// визуально пуст ровно столько, сколько грузятся фото.
// 480 — двукратный запас к реальному размеру карточки (~244 CSS px), q=62 на фото под градиентной
// шторкой неотличимо от 80. Итог: 213 КБ вместо 379.
//
// Два формата — потому что прежние 213 КБ были AVIF: Unsplash отдавал его по auto=format всем,
// кто умеет. Те же шесть кадров в WebP весят 309 КБ, то есть один WebP откатил бы треть выигрыша.
// AVIF идёт в <source>, WebP — в <img> как фолбэк (Safari до 16.4, старые Android-WebView).
const photo = (avif: string, webp: string): Photo => ({ avif, webp })

export const items: Item[] = [
  { id: 'dress', title: 'Летнее платье', cond: 'почти новое', geo: 'Вахитовский', dist: '600 м', points: 14, photo: photo(dressAvif, dressWebp) },
  { id: 'sweater', title: 'Вязаный свитер', cond: 'хорошее', geo: 'Ново-Савиновский', dist: '1,2 км', points: 7, photo: photo(sweaterAvif, sweaterWebp) },
  { id: 'bag', title: 'Кожаная сумка', cond: 'хорошее', geo: 'Приволжский', dist: '900 м', points: 10, photo: photo(bagAvif, bagWebp) },
  { id: 'jeans', title: 'Джинсы', cond: 'хорошее', geo: 'Советский', dist: '700 м', points: 7, photo: photo(jeansAvif, jeansWebp) },
  { id: 'coat', title: 'Пальто', cond: 'почти новое', geo: 'Московский', dist: '1,5 км', points: 19, photo: photo(coatAvif, coatWebp) },
  // Кадр заменён 2026-07-31: прежний (photo-1605523741177) снят на ярко-зелёном газоне —
  // единственное насыщенное холодное пятно на пудрово-розовой странице, и на полке гардероба
  // оно стояло верхней карточкой веера, то есть забирало взгляд первым. Новый — пара на
  // тёплом деревянном полу дома: тот же жанр, что свитер в руках и джинсы на вешалке.
  // Фокус-точка (fp-x/y/z выше) — ручная: энтропийный алгоритм брал текстуру доски, а не пару,
  // и карточка читалась как «деревянный пол». Она уже впечена в файл.
  { id: 'sneakers', title: 'Кроссовки', cond: 'хорошее', geo: 'Кировский', dist: '800 м', points: 10, photo: photo(sneakersAvif, sneakersWebp) },
]
