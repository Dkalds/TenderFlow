import { describe, expect, it } from "vitest";
import { dispositivo } from "../dispositivo";

// Cada cadena nombra también al sistema o navegador con el que se confundía.
describe("dispositivo", () => {
  it.each([
    [
      "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1",
      "Safari en iPhone",
    ],
    [
      "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/141.0 Safari/537.36",
      "Chrome en macOS",
    ],
    ["Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/141.0 Safari/537.36 Edg/141.0", "Edge en Windows"],
    ["Mozilla/5.0 (Linux; Android 15; Pixel 9) Chrome/141.0 Mobile Safari/537.36", "Chrome en Android"],
    ["Mozilla/5.0 (X11; Linux x86_64; rv:143.0) Gecko/20100101 Firefox/143.0", "Firefox en Linux"],
    ["curl/8.5.0", "Navegador en sistema desconocido"],
    [null, "Origen desconocido"],
  ])("%s", (ua, esperado) => {
    expect(dispositivo(ua)).toBe(esperado);
  });
});
