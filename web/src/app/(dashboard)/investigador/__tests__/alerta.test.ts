/** De una pregunta a una alerta: lo que la regla no guarda se dice, no se recorta en silencio. */

import { describe, expect, it } from "vitest";
import { parsePrefill, prefillToFormState } from "../../mi-watchlist/_hooks/use-watchlist-rules";
import { alertaDeFicha } from "../_lib/alerta";
import type { Ficha } from "../_lib/ficha";

const alerta = (ficha: Ficha) => alertaDeFicha(ficha, (codigo) => codigo);
/** La regla que abre el enlace, leída como la lee «Nueva regla»: solo lo que trae algo. */
const regla = (ficha: Ficha) => {
  const prefill = new URL(alerta(ficha)!.href, "https://x").searchParams.get("prefill");
  const { frequency: _, ...campos } = prefillToFormState(parsePrefill(prefill));
  return Object.fromEntries(Object.entries(campos).filter(([, valor]) => valor !== "" && valor !== false));
};

describe("alertaDeFicha", () => {
  it("lo que cabe llega al formulario de la regla, y entonces no avisa de nada", () => {
    const ficha: Ficha = {
      tecnologias: ["SAP"],
      texto: ["nóminas"],
      provincia: ["Toledo"],
      procedimiento: ["1"],
      situacion: "admite_ofertas",
      presupuesto_min: 100000,
      presupuesto_max: 500000,
      cierra_hasta: "2027-03-01",
      publicada_desde: "2026-01-01",
      orden: "importe",
    };
    expect(regla(ficha)).toEqual({
      tecnologia: "SAP",
      keyword: "nóminas",
      provincia: "Toledo",
      procedimiento: "1",
      plazo_min_dias: "0",
      min_importe: "100000",
      max_importe: "500000",
      cierre_hasta: "2027-03-01",
    });
    expect(alerta(ficha)!.aviso).toBeNull();
  });

  it("dice lo que no guarda: lo que no es de una regla y lo que trae varias opciones", () => {
    const ficha: Ficha = {
      tecnologias: ["SAP"],
      ministerio: "Ministerio de Defensa",
      ccaa: ["Andalucía"],
      provincia: ["Toledo"],
      situacion: "adjudicada",
      baja_min: 20,
    };
    expect(regla(ficha)).toEqual({ tecnologia: "SAP" });
    expect(alerta(ficha)!.aviso!.replace(/\u00a0/g, " ")).toBe(
      "Una alerta avisa de licitaciones nuevas y no guarda «Ministerio de Defensa y sus organismos», " +
        "«Andalucía o Toledo», «Adjudicados», «Baja: desde 20%».",
    );
  });

  it("un organismo se guarda por su nombre, y se dice que los que dependen de él no entran", () => {
    expect(regla({ organos: ["Junta de Andalucía"] })).toEqual({ organo: "Junta de Andalucía" });
    expect(alerta({ organos: ["Junta de Andalucía"] })!.aviso).toMatch(/no de los que dependen de él/);
  });

  it("un CPV se guarda, y se dice que los secundarios del contrato no cuentan", () => {
    expect(regla({ cpv: ["72"] })).toEqual({ cpv: "72" });
    expect(alerta({ cpv: ["72"] })!.aviso).toBe("Del CPV mira solo el principal de cada contrato.");
  });

  it("si no cabe ningún filtro no se ofrece: avisaría de todo el mercado", () => {
    expect(alerta({ empresas: ["Indra"], baja_min: 20 })).toBeNull();
    expect(alerta({ publicada_desde: "2026-01-01" })).toBeNull();
    expect(alerta({})).toBeNull();
  });
});
