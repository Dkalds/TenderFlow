/** Los enlaces a Empresa y a Método repartidos por la consola llegan a algún sitio. */
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { expect, it } from "vitest";
import { ANCLA_NUEVA, anclaDe, editorDe } from "../editores";
import { PANELES_DE_METODO, paradaDe } from "../pestanas";

const SRC = path.resolve(__dirname, "../../../../..");

/** Los fragmentos de `/equipo?tab=…#…` que escribe el código de la consola. */
function anclasEnlazadas(pestana: string): string[] {
  const enlace = new RegExp(`/equipo\\?tab=${pestana}#([a-z-]+)`, "g");
  const anclas = readdirSync(SRC, { recursive: true, encoding: "utf8" })
    .filter((ruta) => /\.tsx?$/.test(ruta) && !ruta.includes("__tests__"))
    .flatMap((ruta) => [...readFileSync(path.join(SRC, ruta), "utf8").matchAll(enlace)])
    .map(([, ancla]) => ancla);
  return [...new Set(anclas)];
}

/** Las que están en la propia página, sin hoja: `empresa-view.test.tsx` comprueba que existen. */
const EN_LA_PAGINA = ["capacidad", "encuentra-licitaciones", ANCLA_NUEVA];

it("cada enlace a Empresa abre una hoja o está en la página", () => {
  const enlazadas = anclasEnlazadas("organizacion");
  expect(enlazadas).toEqual(expect.arrayContaining(["nif", "biblioteca", ...EN_LA_PAGINA]));
  // «datos-oferta» lo compone `kit-documento.tsx` y el barrido no lo ve.
  for (const ancla of [...enlazadas, "datos-oferta"].filter((a) => !EN_LA_PAGINA.includes(a)))
    expect(editorDe(ancla, true), ancla).toBeTruthy();
});

it("cada enlace a Método abre una de sus paradas", () => {
  const enlazadas = anclasEnlazadas("metodo");
  expect(enlazadas).toEqual(expect.arrayContaining(["pesos", "probabilidades"]));
  for (const ancla of enlazadas) expect(paradaDe(ancla), ancla).toBeTruthy();
  // Los que ya se enviaron con la pestaña antigua no pueden confundirse con una hoja de Empresa.
  for (const parada of PANELES_DE_METODO) expect(editorDe(parada, true), parada).toBeUndefined();
});

it("quien no administra no abre los editores de lo que se acredita, y sí los que solo se leen", () => {
  expect(editorDe("contratos", true)).toBe("referencias");
  expect(editorDe("contratos", false)).toBeUndefined();
  expect(editorDe("biblioteca", false)).toBe("biblioteca");
  expect(editorDe("toString", true)).toBeUndefined();
  expect(anclaDe("datos")).toBe("datos-oferta");
});

it("el espacio personal solo abre sus documentos y sus tecnologías", () => {
  expect(editorDe("biblioteca", true, true)).toBe("biblioteca");
  expect(editorDe("tecnologias", true, true)).toBe("ambito");
  for (const ancla of ["nif", "datos-oferta", "papeles", "facturacion"])
    expect(editorDe(ancla, true, true), ancla).toBeUndefined();
});
