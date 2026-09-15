/**
 * B-46/B-55: city → centre coords, a hand-mirror of backend `app/services/geo.py` CITY_CENTERS
 * (the same cities, same order: population top-30, then launch additions). Used to anchor the
 * pickup-location map on the user's city when there's no precise pin yet, and by `resolveCity` to
 * accept a pin — a city missing HERE shows up in the picker but can't take a pin.
 * Keep in sync with the backend list in the SAME PR.
 * Centroids © OpenStreetMap contributors (ODbL) — reference points, not precise geometry.
 */
export interface LatLon {
  lat: number;
  lon: number;
}

export const CITY_CENTERS: Record<string, LatLon> = {
  Москва: { lat: 55.7558, lon: 37.6173 },
  'Санкт-Петербург': { lat: 59.9391, lon: 30.3159 },
  Новосибирск: { lat: 55.0084, lon: 82.9357 },
  Екатеринбург: { lat: 56.8389, lon: 60.6057 },
  Казань: { lat: 55.7963, lon: 49.1088 },
  'Нижний Новгород': { lat: 56.3269, lon: 44.0059 },
  Челябинск: { lat: 55.1644, lon: 61.4368 },
  Красноярск: { lat: 56.0153, lon: 92.8932 },
  Самара: { lat: 53.1959, lon: 50.1002 },
  Уфа: { lat: 54.7388, lon: 55.9721 },
  'Ростов-на-Дону': { lat: 47.2357, lon: 39.7015 },
  Краснодар: { lat: 45.0355, lon: 38.9753 },
  Омск: { lat: 54.9885, lon: 73.3242 },
  Воронеж: { lat: 51.6608, lon: 39.2003 },
  Пермь: { lat: 58.0105, lon: 56.2502 },
  Волгоград: { lat: 48.708, lon: 44.5133 },
  Саратов: { lat: 51.5336, lon: 46.0343 },
  Тюмень: { lat: 57.1522, lon: 65.5272 },
  Тольятти: { lat: 53.5078, lon: 49.4204 },
  Барнаул: { lat: 53.3481, lon: 83.7798 },
  Ижевск: { lat: 56.8527, lon: 53.2118 },
  Ульяновск: { lat: 54.3142, lon: 48.4031 },
  Иркутск: { lat: 52.287, lon: 104.289 },
  Хабаровск: { lat: 48.4802, lon: 135.0719 },
  Махачкала: { lat: 42.9849, lon: 47.5047 },
  Ярославль: { lat: 57.6261, lon: 39.8845 },
  Владивосток: { lat: 43.1155, lon: 131.8855 },
  Оренбург: { lat: 51.7682, lon: 55.0969 },
  Томск: { lat: 56.4847, lon: 84.9482 },
  Кемерово: { lat: 55.3547, lon: 86.0873 },
  Сочи: { lat: 43.5855, lon: 39.7231 },
};

/** Centre of a supported city by name (District field holds a city name at alpha, B-46), or null. */
export function cityCenter(city: string | null | undefined): LatLon | null {
  if (!city) return null;
  return CITY_CENTERS[city] ?? null;
}

const _CITY_MATCH_KM = 120;

/** Nearest supported city to a GPS point, or null if far from all (outside launch geo). Mirrors
 * backend `resolve_city` — used to reject a device GPS point (e.g. a simulator's Cupertino) that
 * isn't near any RF city, so we don't fling the map to the wrong place. */
export function resolveCity(lat: number, lon: number): string | null {
  let best: string | null = null;
  let bestKm = _CITY_MATCH_KM;
  for (const [name, c] of Object.entries(CITY_CENTERS)) {
    const meanLat = ((lat + c.lat) / 2) * (Math.PI / 180);
    const dx = (lon - c.lon) * (Math.PI / 180) * Math.cos(meanLat);
    const dy = (lat - c.lat) * (Math.PI / 180);
    const km = 6371 * Math.hypot(dx, dy);
    if (km < bestKm) {
      bestKm = km;
      best = name;
    }
  }
  return best;
}
