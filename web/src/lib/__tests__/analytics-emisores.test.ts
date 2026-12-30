/**
 * El catálogo `EventosProducto` y los `registrarEvento` del código coinciden:
 * un evento sin emisor pinta una serie a cero, y quien la mira concluye «nadie
 * usa esto» cuando la verdad es «nadie lo mide».
 *
 * Es un escaneo de texto de `web/src`: el tipo obliga a que el nombre sea un
 * literal, así que no se le escapan nombres construidos.
 */
import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, it } from "vitest";

import { PROPIEDADES_PERMITIDAS } from "@/lib/analytics";

const SRC = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

it("todo evento del catálogo tiene un emisor, y no se emite ninguno de fuera", () => {
  const emitidos = readdirSync(SRC, { recursive: true, encoding: "utf8" })
    .filter((f) => /\.tsx?$/.test(f) && !/\.(test|spec)\.tsx?$|__tests__|generated/.test(f))
    .flatMap((f) => [...readFileSync(path.join(SRC, f), "utf8").matchAll(/registrarEvento\(\s*"(\w+)"/g)])
    .map(([, evento]) => evento);

  expect([...new Set(emitidos)].sort()).toEqual(Object.keys(PROPIEDADES_PERMITIDAS).sort());
});
