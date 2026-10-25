/** Локальный кадр для multipart-загрузки (`FormData`): адрес файла, имя и MIME. */
export interface PhotoFile {
  uri: string;
  name: string;
  type: string;
}
