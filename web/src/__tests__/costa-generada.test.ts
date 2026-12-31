/**
 * El fondo del Resumen y las curvas donde coloca los cierres salen de la misma
 * costa (`scripts/gen-costa.mjs`). Si uno se regenera sin el otro, o se edita a
 * mano, los puntos dejan de caer sobre sus líneas.
 *
 * El generador escribe junto a sí mismo: se ejecuta en una copia y se compara.
 */
import { execFileSync } from "node:child_process";
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { beforeAll, describe, expect, it } from "vitest";

const WEB = path.resolve(__dirname, "../..");
const FICHEROS = ["public/costa/ancha.svg", "public/costa/alta.svg", "src/generated/costa-curvas.ts"];
const leer = (raiz: string, fichero: string) => readFileSync(path.join(raiz, fichero), "utf8");
let generados: Map<string, string>;

beforeAll(() => {
  const copia = mkdtempSync(path.join(tmpdir(), "costa-"));
  try {
    for (const fichero of ["scripts/gen-costa.mjs", "scripts/datos/costa.json"]) {
      cpSync(path.join(WEB, fichero), path.join(copia, fichero));
    }
    mkdirSync(path.join(copia, "src/generated"), { recursive: true });
    execFileSync("node", ["scripts/gen-costa.mjs"], { cwd: copia });
    generados = new Map(FICHEROS.map((fichero) => [fichero, leer(copia, fichero)]));
  } finally {
    rmSync(copia, { recursive: true, force: true });
  }
}, 60_000);

describe("la costa del Resumen está al día con su generador", () => {
  it.each(FICHEROS)("%s", (fichero) => {
    // Sin `toBe`: el diff de 80 KB taparía qué hacer.
    const igual = leer(WEB, fichero) === generados.get(fichero);
    expect(igual, "Ejecuta `node scripts/gen-costa.mjs` y guarda lo que escribe").toBe(true);
  });
});
