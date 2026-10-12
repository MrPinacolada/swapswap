# Промпты для картинок-примеров к шагу «Фото» (`/mood`)

Шесть картинок: по паре «так хорошо / так не подойдёт» на слот. Одна и та же вымышленная
женщина на всех шести, чтобы разница читалась только в съёмке. Формат 3:4, вертикаль,
сохранить как `frontend-landing/public/mood-img/photo-{front|profile|full}-{good|bad}.jpg`.

Порядок в чате: сначала общий блок и первая картинка, потом «та же женщина, тот же стиль» и
следующий промпт, чтобы лицо не менялось от картинки к картинке.

## Общий блок (вставить в начало каждого промпта)

```
Photorealistic amateur smartphone photo, not a studio shot, not an illustration.
A fictional woman around 28, natural features, medium-length hair, no recognizable celebrity
likeness. Real skin texture with pores and slight unevenness, no retouching, no beauty filter,
no glossy AI look, no perfect symmetry. Ordinary apartment in Russia, plain light wall.
Shot on a mid-range phone camera, slight noise, natural dynamic range, 3:4 vertical.
No text, no watermark, no logos.
```

## 1. Лицо, так хорошо — `photo-front-good.jpg`

```
Head-and-shoulders portrait, she faces the camera straight on, looking into the lens, relaxed
neutral expression. Soft daylight from a window to the side, even light on the face, no harsh
shadows. Hair pulled back behind the ears, forehead and jawline visible. No makeup or barely
any. Simple plain T-shirt. Camera at eye level, held at arm's length or propped up.
```

## 2. Лицо, так не подойдёт — `photo-front-bad.jpg`

```
Same woman. Selfie from a low angle below the chin, warm yellow indoor lamp at night, strong
beauty filter smoothing the skin and enlarging the eyes, heavy evening makeup, hair falling
over half of the face, sunglasses pushed up on the head, slight motion blur. Looks like a
typical filtered social media selfie.
```

## 3. Профиль, так хорошо — `photo-profile-good.jpg`

```
Same woman. Strict side profile, head turned 90 degrees to the left, chin level, looking
straight ahead. Same soft window daylight, plain light wall behind. Hair tucked behind the ear
so the profile line of forehead, nose, lips and chin is clearly visible. Plain T-shirt.
```

## 4. Профиль, так не подойдёт — `photo-profile-bad.jpg`

```
Same woman. Three-quarter view instead of a profile, head tilted down, hand touching the face
and covering the jaw, hair loose over the cheek. Strong backlight from a window behind her so
the face is dark and in silhouette. Busy cluttered background.
```

## 5. В полный рост, так хорошо — `photo-full-good.jpg`

```
Same woman. Full-length mirror photo in a hallway, whole body visible from head to feet,
standing straight facing the mirror, arms relaxed along the body. Fitted clothes that show the
silhouette: plain fitted long-sleeve top and straight fitted trousers or leggings, simple
flat shoes. Phone held at chest level, not covering the face. Daylight, uncluttered space.
```

## 6. В полный рост, так не подойдёт — `photo-full-bad.jpg`

```
Same woman. Mirror photo where the feet and head are cut off by the frame, shot from above at
a steep angle, wearing an oversized hoodie and wide baggy trousers that hide the silhouette,
holding a large bag in front of the body. Dim evening light, cluttered room, distorted wide
angle.
```

## Проверка перед тем, как класть в проект

- На всех шести одна и та же женщина, кожа живая, без пластикового блеска.
- «Не подойдёт» выглядит как обычное неудачное фото, а не как насмешка над человеком.
- Никакого текста и логотипов на картинках.
- Подписи «Так хорошо» и «Так не подойдёт» ставит страница, на картинку их не рисовать.
