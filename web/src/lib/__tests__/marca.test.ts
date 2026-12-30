/**
 * `lib/marca.ts` no deriva de las copias que no pueden importarla: los tokens de
 * `globals.css`, `public/favicon.svg` y la hoja de `app/global-error.css`.
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, it } from "vitest";
import { MARCA_HEX, TF_MARK_PATHS, TF_MARK_STROKE } from "@/lib/marca";
import { type Tema, color } from "@/test/contraste";

const leer = (ruta: string) => readFileSync(path.resolve(__dirname, "../../..", ruta), "utf8");

/** Un token de la hoja como hex en mayúsculas, como `MARCA_HEX`. */
function hex(tema: Tema, token: string): string {
  const canales = color(tema, token).map((v) =>
    Math.round(v * 255)
      .toString(16)
      .padStart(2, "0"),
  );
  return `#${canales.join("")}`.toUpperCase();
}

it("el favicon dibuja los tres trazos del monograma, con el mismo grosor y sus colores", () => {
  const favicon = leer("public/favicon.svg");
  expect(TF_MARK_PATHS).toHaveLength(3);
  for (const d of TF_MARK_PATHS) expect(favicon).toContain(`d="${d}"`);
  expect(favicon).toContain(`stroke-width="${TF_MARK_STROKE}"`);
  expect(favicon).toContain(`fill="${MARCA_HEX.brand}"`);
  expect(favicon).toContain(`stroke="${MARCA_HEX.brandInk}"`);
});

it("los colores que se pintan fuera del navegador son los de los tokens de la hoja", () => {
  expect(MARCA_HEX).toMatchObject({
    acento: hex("oscuro", "primary"),
    brand: hex("claro", "primary"),
    brandInk: hex("claro", "primary-foreground"),
    gris: hex("oscuro", "muted-foreground"),
    tinta: hex("oscuro", "background"),
    papel: hex("oscuro", "foreground"),
  });
});

it("la hoja de global-error lleva los colores de la marca en los dos temas", () => {
  const [oscuro, claro] = leer("src/app/global-error.css").split("@media (prefers-color-scheme: light)");
  const { tinta, papel, gris, acento, brand } = MARCA_HEX;
  const esperado = [
    [oscuro, "--ge-fondo", tinta],
    [oscuro, "--ge-texto", papel],
    [oscuro, "--ge-tenue", gris],
    [oscuro, "--ge-acento", acento],
    [oscuro, "--ge-sobre-acento", tinta],
    [claro, "--ge-fondo", papel],
    [claro, "--ge-texto", tinta],
    // La tinta al 72 %: el gris sobre papel no llega a AA.
    [claro, "--ge-tenue", `${tinta}B8`],
    [claro, "--ge-acento", brand],
    [claro, "--ge-sobre-acento", papel],
  ];
  for (const [bloque, variable, valor] of esperado) expect(bloque).toContain(`${variable}: ${valor};`);
});
