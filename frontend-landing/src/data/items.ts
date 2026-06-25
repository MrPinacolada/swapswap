// Clothing-only sample items (D-02 categories; points = round(base × condition_factor)).
// Real photos verified on Unsplash CDN.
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
const img = (id: string, w = 640) =>
  `https://images.unsplash.com/${id}?w=${w}&h=${Math.round(w * 1.3)}&fit=crop&crop=entropy&q=80&auto=format`

export const items: Item[] = [
  { id: 'jacket', title: 'Джинсовая куртка', cond: 'хорошее', geo: 'Войковская', dist: '2 км', points: 14, photo: img('photo-1611312449408-fcece27cdbb7') },
  { id: 'coat', title: 'Шерстяное пальто', cond: 'почти новое', geo: 'Петроградка', dist: '1.2 км', points: 19, photo: img('photo-1539533113208-f6df8cc8b543') },
  { id: 'sneakers', title: 'Кроссовки, 38', cond: 'хорошее', geo: 'Вахитовский', dist: '800 м', points: 10, photo: img('photo-1605523741177-cd660595c2cf') },
  { id: 'dress', title: 'Летнее платье', cond: 'почти новое', geo: 'Адмиралтейский', dist: '600 м', points: 14, photo: img('photo-1496747611176-843222e1e57c') },
  { id: 'sweater', title: 'Вязаный свитер', cond: 'хорошее', geo: 'Хамовники', dist: '1.5 км', points: 7, photo: img('photo-1574201635302-388dd92a4c3f') },
  { id: 'bag', title: 'Кожаная сумка', cond: 'хорошее', geo: 'Тверской', dist: '1.1 км', points: 10, photo: img('photo-1605733513597-a8f8341084e6') },
  { id: 'kids', title: 'Детская одежда', cond: 'хорошее', geo: 'Приморский', dist: '900 м', points: 7, photo: img('photo-1525507119028-ed4c629a60a3') },
]
