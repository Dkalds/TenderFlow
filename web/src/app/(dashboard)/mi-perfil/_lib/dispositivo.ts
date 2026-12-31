/**
 * Resumen legible del `User-Agent`, sin pretender identificar el dispositivo.
 *
 * El orden importa: los navegadores y sistemas se nombran unos a otros. Un
 * iPhone dice «like Mac OS X», Android dice «Linux», y Edge y Opera dicen
 * «Chrome». Un iPad con la web de escritorio dice «Macintosh» y no hay forma de
 * distinguirlo.
 */
const NAVEGADORES: readonly (readonly [RegExp, string])[] = [
  [/edg(e|a|ios)?\//i, "Edge"],
  [/opr\//i, "Opera"],
  [/firefox|fxios/i, "Firefox"],
  [/chrome|crios/i, "Chrome"],
  [/safari/i, "Safari"],
];

const SISTEMAS: readonly (readonly [RegExp, string])[] = [
  [/iphone/i, "iPhone"],
  [/ipad/i, "iPad"],
  [/android/i, "Android"],
  [/windows/i, "Windows"],
  [/mac os|macintosh/i, "macOS"],
  [/linux/i, "Linux"],
];

const primera = (tabla: typeof NAVEGADORES, ua: string) => tabla.find(([patron]) => patron.test(ua))?.[1];

export function dispositivo(ua: string | null | undefined): string {
  if (!ua) return "Origen desconocido";
  return `${primera(NAVEGADORES, ua) ?? "Navegador"} en ${primera(SISTEMAS, ua) ?? "sistema desconocido"}`;
}
