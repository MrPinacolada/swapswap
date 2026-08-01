// Clothing-only sample items (D-02 categories; points = round(base × condition_factor)).
// Гео — Казань, районы реальные (owner 2026-07-30: колода и подписи заданы дословно им).
// Фото сверены глазами по CDN 2026-07-30: каждое соответствует своей подписи. NB: в
// backend/app/dev_seed.py два из этих ID подписаны наоборот (1611312449408 — джинсовая куртка,
// 1539533113208 — пальто), здесь верно.
export interface Item {
  id: string
  title: string
  cond: string
  geo: string
  dist: string
  points: number
  photo: string
}

// Portrait crop (3:4-ish card), server-side via Unsplash — consistent aspect for deck + WebGL.
//
// `focal` — ручная точка кадрирования для кадров, где энтропийный алгоритм выбирает не вещь.
// Нужна ровно там, где вещь занимает малую часть кадра: у кроссовок на полу энтропия брала
// текстуру доски (её «интереснее» по контрасту), и карточка читалась как «деревянный пол».
// x/y — доли ширины и высоты, z — зум. Без аргумента поведение прежнее.
const img = (id: string, w = 640, focal?: { x: number; y: number; z: number }) =>
  `https://images.unsplash.com/${id}?w=${w}&h=${Math.round(w * 1.3)}&fit=crop&` +
  (focal ? `crop=focalpoint&fp-x=${focal.x}&fp-y=${focal.y}&fp-z=${focal.z}` : 'crop=entropy') +
  '&q=80&auto=format'

export const items: Item[] = [
  { id: 'dress', title: 'Летнее платье', cond: 'почти новое', geo: 'Вахитовский', dist: '600 м', points: 14, photo: img('photo-1496747611176-843222e1e57c') },
  { id: 'sweater', title: 'Вязаный свитер', cond: 'хорошее', geo: 'Ново-Савиновский', dist: '1,2 км', points: 7, photo: img('photo-1574201635302-388dd92a4c3f') },
  { id: 'bag', title: 'Кожаная сумка', cond: 'хорошее', geo: 'Приволжский', dist: '900 м', points: 10, photo: img('photo-1605733513597-a8f8341084e6') },
  { id: 'jeans', title: 'Джинсы', cond: 'хорошее', geo: 'Советский', dist: '700 м', points: 7, photo: img('photo-1602293589930-45aad59ba3ab') },
  { id: 'coat', title: 'Пальто', cond: 'почти новое', geo: 'Московский', dist: '1,5 км', points: 19, photo: img('photo-1539533113208-f6df8cc8b543') },
  // Кадр заменён 2026-07-31: прежний (photo-1605523741177) снят на ярко-зелёном газоне —
  // единственное насыщенное холодное пятно на пудрово-розовой странице, и на полке гардероба
  // оно стояло верхней карточкой веера, то есть забирало взгляд первым. Новый — пара на
  // тёплом деревянном полу дома: тот же жанр, что свитер в руках и джинсы на вешалке.
  { id: 'sneakers', title: 'Кроссовки', cond: 'хорошее', geo: 'Кировский', dist: '800 м', points: 10, photo: img('photo-1664432653830-ff49370bda9a', 640, { x: 0.5, y: 0.42, z: 1.8 }) },
]
