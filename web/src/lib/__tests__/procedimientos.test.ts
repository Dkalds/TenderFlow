import { describe, expect, it } from "vitest";
import { glosarioDeCodigo, normalizarCodigo, resolverCodigo } from "@/lib/procedimientos";

const META = {
  procedimiento: [
    { codigo: "1", etiqueta: "Abierto", descripcion: "Cualquier empresa puede presentar oferta." },
    { codigo: "9", etiqueta: "Abierto simplificado", descripcion: "Abierto con plazos cortos." },
  ],
  tramitacion: [{ codigo: "2", etiqueta: "Urgente", descripcion: "Plazos reducidos a la mitad." }],
  tipo_contrato: [],
};

describe("lib/procedimientos", () => {
  it.each([
    [" 01 ", "1"],
    ["009", "9"],
    ["A1", "A1"],
    ["  ", null],
    [null, null],
  ])("normaliza %j como el backend: sin espacios ni ceros a la izquierda", (codigo, normalizado) => {
    expect(normalizarCodigo(codigo)).toBe(normalizado);
  });

  it("resuelve la etiqueta y la definición del catálogo, aunque llegue con cero", () => {
    const abierto = resolverCodigo(META, "procedimiento", "01")!;
    expect(abierto).toEqual({
      codigo: "1",
      etiqueta: "Abierto",
      descripcion: "Cualquier empresa puede presentar oferta.",
      catalogado: true,
    });
    expect(glosarioDeCodigo("procedimiento", abierto)).toEqual({
      termino: "Abierto",
      definicion: "Cualquier empresa puede presentar oferta.",
    });
    expect(resolverCodigo(META, "tramitacion", "2")?.etiqueta).toBe("Urgente");
  });

  it("un código desconocido se muestra tal cual, y la ayuda explica por qué se ve un número", () => {
    const resuelto = resolverCodigo(META, "procedimiento", "77")!;
    expect(resuelto).toEqual({ codigo: "77", etiqueta: "77", descripcion: null, catalogado: false });
    expect(glosarioDeCodigo("procedimiento", resuelto)?.definicion).toMatch(/todavía no está en el catálogo/);
  });

  it("sin catálogo todavía no afirma que el código no esté catalogado", () => {
    expect(resolverCodigo(undefined, "procedimiento", "1")).toMatchObject({ etiqueta: "1", catalogado: true });
  });

  it.each([null, ""])("sin código (%j) no hay nada que pintar", (codigo) => {
    expect(resolverCodigo(META, "procedimiento", codigo)).toBeNull();
  });
});
