/** CU-30 — dónde cae un papel nuevo en la lista y qué se dice de los que hay. */
import { describe, expect, it } from "vitest";
import {
  type Certificacion,
  loDemasGuardado,
  loQueLeQueda,
  mesesDelEje,
  pdfDe,
  ponerPapel,
  titularDePapeles,
  type Vigencia,
} from "../papeles";

const papel = (nombre: string, cambio: Partial<Certificacion> = {}): Certificacion => ({
  nombre,
  tipo: "certificacion_tecnica",
  ambito: "company",
  vigente_hasta: null,
  ...cambio,
});
const vigencia = (estado: Vigencia["estado"], dias_restantes: number | null = null): Vigencia => ({
  nombre: estado,
  tipo: "rolece",
  categoria: "administrativa",
  estado,
  dias_restantes,
  vigente_hasta: null,
});

describe("ponerPapel", () => {
  const aeat = papel("Certificado AEAT", { tipo: "corriente_aeat" });
  const papeles = [papel("ISO 9001"), aeat];

  it("uno nuevo va al final, y el mismo con otra fecha ocupa su sitio", () => {
    expect(ponerPapel(papeles, papel("ISO 14001")).map(({ nombre }) => nombre)).toEqual([
      "ISO 9001",
      "Certificado AEAT",
      "ISO 14001",
    ]);
    const renovado = papel(" iso  9001", { vigente_hasta: "2029-01-01" });
    expect(ponerPapel(papeles, renovado)).toEqual([renovado, aeat]);
  });

  it("estar al corriente es uno por empresa, se llame como se llame", () => {
    const nuevo = papel("Al corriente con Hacienda", { tipo: "corriente_aeat", vigente_hasta: "2027-06-01" });
    expect(ponerPapel(papeles, nuevo)).toEqual([papeles[0], nuevo]);
  });

  it("al renovar uno concreto sustituye a ese aunque cambie de nombre", () => {
    const nuevo = papel("ISO 9001:2026");
    expect(ponerPapel(papeles, nuevo, papeles[0])).toEqual([nuevo, aeat]);
  });
});

it("de un papel renovado vale el PDF que más dura, y uno sin fecha solo si no hay otro", () => {
  const pdf = (id: number, nombre: string, vigente_hasta: string | null) => ({
    id,
    vigente_hasta,
    certificacion: { nombre, vigente_hasta: "2029-01-01" },
  });
  const documentos = [pdf(1, "ISO 9001", "2026-01-01"), pdf(2, "ISO 9001", null), pdf(3, "ISO 9001", "2029-01-01")];
  expect(pdfDe([...documentos, pdf(4, "ENS", "2030-01-01")], "ISO 9001")?.id).toBe(3);
  expect(pdfDe(documentos.slice(1, 2), "ISO 9001")?.id).toBe(2);
  expect(pdfDe(documentos, "ENS")).toBeUndefined();
});

it("el titular va de lo más urgente a lo que está bien", () => {
  const vigentes = [vigencia("vigente", 300)];
  expect(titularDePapeles([], 0)).toBe("Aquí van tus papeles");
  expect(titularDePapeles(vigentes, 0)).toBe("Tus papeles están al día");
  expect(titularDePapeles([...vigentes, vigencia("caduca_pronto", 9)], 0)).toBe("Un papel caduca pronto");
  expect(titularDePapeles([...vigentes, vigencia("caduca_pronto", 9)], 1)).toBe("Un papel caduca antes que una oferta");
  expect(titularDePapeles([vigencia("caducado", -1), vigencia("caducado", -9)], 1)).toBe("Tienes 2 papeles caducados");
});

it("la barra mide lo que queda de un año, sin salirse", () => {
  expect(loQueLeQueda(vigencia("vigente", 73))).toBeCloseTo(20);
  expect(loQueLeQueda(vigencia("vigente", 900))).toBe(100);
  expect(loQueLeQueda(vigencia("caducado", -5))).toBe(0);
  // En febrero no hay día 30, y aun así es el siguiente mes del eje.
  expect(mesesDelEje(new Date(2026, 10, 30))).toEqual(["febrero", "mayo", "agosto", "nov 2027"]);
});

it("de la biblioteca cuenta lo que no es un certificado", () => {
  expect(loDemasGuardado([{ tipo: "certificado" }])).toBeNull();
  expect(
    loDemasGuardado([{ tipo: "curriculum" }, { tipo: "curriculum" }, { tipo: "memoria" }, { tipo: "certificado" }]),
  ).toBe("2 currículos y 1 memoria");
});
