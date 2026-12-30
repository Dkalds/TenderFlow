/**
 * Lo que la publicación oficial dice del expediente. El componente solo presenta
 * lo que manda `GET /condiciones-oficiales`, sin sumar pesos ni traducir códigos
 * (ADR-014). Los indicios (CU-35) se pintan con lo publicado y su artículo.
 */
import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";

import { CondicionesOficialesBloque } from "@/components/pliego/condiciones-oficiales";
import type {
  CondicionesOficiales,
  CriterioOficial,
  GarantiaOficial,
  RequisitoSolvenciaOficial,
} from "@/hooks/use-condiciones-oficiales";

const URL_PLACSP = "https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl=16";

const criterio = (extra: Partial<CriterioOficial>): CriterioOficial => ({
  orden: 1,
  padre_orden: null,
  descripcion: "Precio",
  peso: 70,
  peso_pct: null,
  es_precio: true,
  tipo_codigo: null,
  subtipo_codigo: null,
  nota: null,
  ...extra,
});
const garantia = (extra: Partial<GarantiaOficial>): GarantiaOficial => ({
  orden: 1,
  tipo_codigo: "1",
  porcentaje: null,
  importe: null,
  moneda: null,
  descripcion: null,
  ...extra,
});
const solvencia = (
  extra: Pick<RequisitoSolvenciaOficial, "clase"> & Partial<RequisitoSolvenciaOficial>,
): RequisitoSolvenciaOficial => ({
  orden: 1,
  tipo_codigo: "1",
  descripcion: null,
  umbral_importe: null,
  moneda: null,
  ...extra,
});

/** Monta el bloque con un expediente de tres criterios y un lote, más lo que cambie el caso. */
const montar = (cambios: Partial<CondicionesOficiales> = {}, licitacionId = "LIC-1") =>
  render(
    <CondicionesOficialesBloque
      licitacionId={licitacionId}
      datos={{
        licitacion_id: "LIC-1",
        fuente: "placsp",
        url_publicacion: URL_PLACSP,
        actualizado: "2026-10-12T10:00:00Z",
        ambitos: [
          {
            lote_numero: null,
            lote_titulo: null,
            criterios: [
              criterio({
                descripcion: "Oferta económica",
                peso: 60,
                peso_pct: 60,
                nota: "Proporcional inversa a la baja",
              }),
              criterio({ orden: 2, padre_orden: 1, descripcion: "Precio hora perfil senior" }),
              criterio({ orden: 3, descripcion: "Memoria técnica", peso: 40, peso_pct: 40, es_precio: false }),
            ],
            garantias: [garantia({ tipo_codigo: "2", porcentaje: 5 })],
            solvencia: [
              solvencia({
                clase: "economica",
                descripcion: "Volumen anual de negocios",
                umbral_importe: 480000,
                moneda: "EUR",
              }),
              solvencia({ orden: 2, clase: "clasificacion", tipo_codigo: "V2", descripcion: "Servicios TIC" }),
            ],
          },
          {
            lote_numero: "2",
            lote_titulo: "Soporte Oracle",
            criterios: [criterio({})],
            garantias: [garantia({ importe: 4800, moneda: "EUR" })],
            solvencia: [],
          },
        ],
        ...cambios,
      }}
    />,
  );

describe("CondicionesOficialesBloque", () => {
  it("declara la procedencia y separa el expediente de cada lote, con lo publicado en cada uno", () => {
    montar();
    expect(screen.getByText("Publicación oficial (PLACSP)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Ver la publicación en PLACSP/ })).toHaveAttribute("href", URL_PLACSP);
    expect(screen.getByText(/Leída el/)).toBeInTheDocument();

    const expediente = within(screen.getByRole("region", { name: "Expediente" }));
    for (const texto of [
      "Oferta económica",
      "Proporcional inversa a la baja",
      "60%",
      // El subcriterio reparte el peso de su padre: se enseña tal cual, sin «%».
      "Peso publicado: 70",
      "5%",
      "Volumen anual de negocios",
      /Umbral 480\.000/,
      "V2 · Servicios TIC",
    ]) {
      expect(expediente.getByText(texto)).toBeInTheDocument();
    }

    const lote = within(screen.getByRole("region", { name: "Lote 2 · Soporte Oracle" }));
    expect(lote.getByText(/4\.?800\s€/)).toBeInTheDocument();
    // Sin escala publicada no se pinta como porcentaje.
    expect(lote.getByText("Peso publicado: 70")).toBeInTheDocument();
    expect(lote.queryByText("70%")).not.toBeInTheDocument();
  });

  it("dice cuándo la publicación es la del expediente original", () => {
    montar({ licitacion_id: "PLACSP-1" }, "TED-1");
    expect(screen.getByText(/publicación oficial del expediente original PLACSP-1/)).toBeInTheDocument();
  });

  it("lo que sale de TED se rotula y se enlaza como TED, y no como republicación", () => {
    const url = "https://ted.europa.eu/es/notice/893925-2026/pdf";
    montar({ fuente: "ted", licitacion_id: "ted:893925-2026", url_publicacion: url }, "AGREGADA-1");

    expect(screen.getByText("Publicación oficial (TED)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Ver la publicación en TED/ })).toHaveAttribute("href", url);
    expect(screen.getByRole("note")).toHaveTextContent(/la plataforma de origen no las publica/);
    expect(screen.queryByText(/PLACSP|republicación/)).not.toBeInTheDocument();
  });

  it("lo que publica la PSCP se rotula y se enlaza como PSCP", () => {
    montar({ fuente: "pscp", licitacion_id: "pscp:X", url_publicacion: "https://contractaciopublica.cat/x" }, "pscp:X");
    expect(screen.getByText("Publicación oficial (PSCP)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Ver la publicación en PSCP/ })).toBeInTheDocument();
    expect(screen.queryByText(/PLACSP|TED/)).not.toBeInTheDocument();
  });

  it("sin ámbitos no pinta nada", () => {
    expect(montar({ ambitos: [] }).container).toBeEmptyDOMElement();
  });
});

describe("indicios", () => {
  const INDICIO = {
    codigo: "solvencia_economica_excesiva" as const,
    lote_numero: "2",
    titulo: "Volumen de negocios por encima del tope legal",
    detalle: "Pide 600.000 € de volumen anual de negocios, 3,0 veces el valor estimado.",
    base_legal: "Art. 87.1.a) LCSP",
    cita: "Volumen anual de negocios del mejor ejercicio",
  };
  const plazo = (vence: string) => ({
    vence,
    desde: "2026-11-30",
    dias_habiles: 15,
    base_legal: "Art. 50.1.b) LCSP",
  });

  it("van con su ámbito, lo publicado, su artículo y hasta cuándo se puede recurrir el pliego", () => {
    montar({ indicios: [INDICIO], plazo_recurso: plazo("2999-12-22") });

    const nota = within(screen.getByRole("note"));
    expect(nota.getByText("Una condición a revisar")).toBeInTheDocument();
    expect(nota.getByText(/· Lote 2/)).toBeInTheDocument();
    expect(nota.getByText(INDICIO.cita)).toBeInTheDocument();
    expect(nota.getByText("Art. 87.1.a) LCSP")).toBeInTheDocument();
    expect(nota.getByText(/Puedes recurrir los pliegos hasta el 22 dic 2999/)).toBeInTheDocument();
    expect(nota.getByText(/15 días hábiles desde el anuncio de licitación/)).toHaveTextContent("30 nov 2026");
    expect(nota.getByText("Art. 50.1.b) LCSP")).toBeInTheDocument();
  });

  it("un indicio del expediente entero, sin cita ni plazo de recurso, se pinta igual", () => {
    montar({ indicios: [{ ...INDICIO, lote_numero: null, cita: null }] });
    expect(screen.getByRole("note")).toHaveTextContent(INDICIO.detalle);
    expect(screen.queryByText(/recurrir los pliegos/)).not.toBeInTheDocument();
  });

  it("un plazo ya pasado se dice en condicional, sin darlo por cierto", () => {
    montar({ indicios: [INDICIO], plazo_recurso: plazo("2020-01-15") });
    expect(screen.getByText(/plazo para recurrir los pliegos habría vencido el 15 ene 2020/)).toBeInTheDocument();
  });

  it("sin indicios no pinta la nota, ni el plazo de recurso aunque la API lo traiga", () => {
    montar({ indicios: [], plazo_recurso: plazo("2999-12-22") });
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
    expect(screen.queryByText(/recurrir los pliegos/)).not.toBeInTheDocument();
  });
});
