/**
 * Волна E: страница ленты Даром несёт, что сервер сказал сверх неё, — можно ли курсор решения
 * (X-Feed-Decision) и заменила ли страница буфер (X-Feed-Replace). Ответ без заголовков (старый
 * сервер) — «нельзя» и «не заменила».
 */
jest.mock("react-native", () => ({
  AppState: { addEventListener: () => ({ remove: () => undefined }) },
}));

import { getFeedPage } from "../items";

const realFetch = globalThis.fetch;
let lastUrl = "";

const mockReply = (headers: Record<string, string> | null) => {
  (globalThis as unknown as { fetch: unknown }).fetch = jest.fn(
    async (url: string) => {
      lastUrl = url;
      return {
        ok: true,
        status: 200,
        statusText: "OK",
        text: async () => JSON.stringify([{ id: 5 }]),
        headers: headers
          ? { get: (k: string) => headers[k.toLowerCase()] ?? null }
          : undefined,
      };
    },
  );
};

afterAll(() => {
  (globalThis as unknown as { fetch: unknown }).fetch = realFetch;
});

it("заголовки сервера: курсор решения разрешён, страница — замена буфера", async () => {
  mockReply({ "x-feed-decision": "1", "x-feed-replace": "1" });
  const page = await getFeedPage({ cursor: 9, keep: [3, 4], limit: 6 });
  expect(page).toEqual({ items: [{ id: 5 }], decision: true, replaced: true });
  expect(lastUrl).toContain("/items/feed?limit=6&cursor=9");
  expect(lastUrl).toContain("keep=3&keep=4");
});

it("без заголовков (старый сервер) — нельзя и не заменила", async () => {
  mockReply(null);
  expect(await getFeedPage()).toEqual({
    items: [{ id: 5 }],
    decision: false,
    replaced: false,
  });
  mockReply({ "x-feed-decision": "0" });
  expect((await getFeedPage()).decision).toBe(false);
});
