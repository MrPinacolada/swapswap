// Скачать blob под нашим именем: одна временная ссылка на всю CRM (CSV «Денег», ZIP фото поста
// автопостинга §15.6). Обычная `<a href>` на бэк тут не работает: токен живёт в заголовке, а не в
// куке, поэтому сам запрос идёт через `apiBlob`, а сюда приходит уже готовый blob.

/** Имя файла — наше: бэк отдаёт Content-Disposition, но читать его из blob-ответа лишняя работа. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  // Отложенно: Safari иногда не успевает начать загрузку до revoke.
  window.setTimeout(() => URL.revokeObjectURL(url), 2000)
}
