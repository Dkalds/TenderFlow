import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";

/**
 * v148 — lo que la publicación oficial de PLACSP dice del expediente.
 *
 * El componente solo presenta lo que manda `GET /condiciones-oficiales`: no
 * suma pesos ni traduce códigos (ADR-014). Lo que se fija aquí es lo que hace
 * que el dato se lea como fuente primaria y no se confunda con la ficha del
 * pliego: su procedencia a la vista, el enlace para comprobarla, el ámbito de
 * cada requisito y que un peso sin escala publicada no se pinte como un
 * porcentaje. Los indicios (CU-35) se pintan con lo publicado y su artículo.
 */

import { CondicionesOficialesBloque } from "@/components/pliego/condiciones-oficiales";
import type { CondicionesOficiales } from "@/hooks/use-condiciones-oficiales";

const URL_PLACSP = "https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl=16";

function datos(overrides: Partial<CondicionesOficiales> = {}): CondicionesOficiales {
  return {
    licitacion_id: "LIC-1",
    fuente: "placsp",
    url_publicacion: URL_PLACSP,
    actualizado: "2026-10-12T10:00:00Z",
    ambitos: [
      {
        lote_numero: null,
        lote_titulo: null,
        criterios: [
          {
            orden: 1,
            padre_orden: null,
            descripcion: "Oferta económica",
            peso: 60,
            peso_pct: 60,
            es_precio: true,
            tipo_codigo: "1",
            subtipo_codigo: null,
            nota: "Proporcional inversa a la baja",
          },
          {
            orden: 2,
            padre_orden: 1,
            descripcion: "Precio hora perfil senior",
            peso: 70,
            peso_pct: null,
            es_precio: true,
            tipo_codigo: null,
            subtipo_codigo: null,
            nota: null,
          },
          {
            orden: 3,
            padre_orden: null,
            descripcion: "Memoria técnica",
            peso: 40,
            peso_pct: 40,
            es_precio: false,
            tipo_codigo: "2",
            subtipo_codigo: null,
            nota: null,
          },
        ],
        garantias: [
          {
            orden: 1,
            tipo_codigo: "2",
            porcentaje: 5,
            importe: null,
            moneda: null,
            descripcion: null,
          },
        ],
        solvencia: [
          {
            orden: 1,
            clase: "economica",
            tipo_codigo: "1",
            descripcion: "Volumen anual de negocios",
            umbral_importe: 480000,
            moneda: "EUR",
          },
          {
            orden: 2,
            clase: "clasificacion",
            tipo_codigo: "V2",
            descripcion: "Servicios TIC",
            umbral_importe: null,
            moneda: null,
          },
        ],
      },
      {
        lote_numero: "2",
        lote_titulo: "Soporte Oracle",
        criterios: [
          {
            orden: 1,
            padre_orden: null,
            descripcion: "Precio",
            peso: 70,
            peso_pct: null,
            es_precio: true,
            tipo_codigo: null,
            subtipo_codigo: null,
            nota: null,
          },
        ],
        garantias: [
          {
            orden: 1,
            tipo_codigo: "1",
            porcentaje: null,
            importe: 4800,
            moneda: "EUR",
            descripcion: null,
          },
        ],
        solvencia: [],
      },
    ],
    ...overrides,
  };
}

describe("CondicionesOficialesBloque", () => {
  it("declara la procedencia y enlaza la publicación para comprobarla", () => {
    render(<CondicionesOficialesBloque datos={datos()} licitacionId="LIC-1" />);

    expect(screen.getByText("Publicación oficial (PLACSP)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Ver la publicación en PLACSP/ })).toHaveAttribute(
      "href",
      URL_PLACSP,
    );
    expect(screen.getByText(/Leída el/)).toBeInTheDocument();
  });

  it("separa el expediente de cada lote, con su título", () => {
    render(<CondicionesOficialesBloque datos={datos()} licitacionId="LIC-1" />);

    const expediente = screen.getByRole("region", { name: "Expediente" });
    const lote = screen.getByRole("region", { name: "Lote 2 · Soporte Oracle" });
    expect(within(expediente).getByText("Oferta económica")).toBeInTheDocument();
    expect(within(lote).getByText(/4\.?800\s€/)).toBeInTheDocument();
  });

  it("pinta el peso como porcentaje solo cuando la escala está publicada", () => {
    render(<CondicionesOficialesBloque datos={datos()} licitacionId="LIC-1" />);

    const expediente = screen.getByRole("region", { name: "Expediente" });
    expect(within(expediente).getByText("60%")).toBeInTheDocument();
    // El subcriterio reparte el peso de su padre: se enseña tal cual, sin «%».
    expect(within(expediente).getByText("Peso publicado: 70")).toBeInTheDocument();
    const lote = screen.getByRole("region", { name: "Lote 2 · Soporte Oracle" });
    expect(within(lote).getByText("Peso publicado: 70")).toBeInTheDocument();
    expect(within(lote).queryByText("70%")).not.toBeInTheDocument();
  });

  it("enseña garantías, solvencia con su umbral y la clasificación con su código", () => {
    render(<CondicionesOficialesBloque datos={datos()} licitacionId="LIC-1" />);

    const expediente = screen.getByRole("region", { name: "Expediente" });
    expect(within(expediente).getByText("5%")).toBeInTheDocument();
    expect(within(expediente).getByText("Volumen anual de negocios")).toBeInTheDocument();
    expect(within(expediente).getByText(/Umbral 480\.000/)).toBeInTheDocument();
    expect(within(expediente).getByText("V2 · Servicios TIC")).toBeInTheDocument();
    expect(within(expediente).getByText("Proporcional inversa a la baja")).toBeInTheDocument();
  });

  it("dice cuándo la publicación es la del expediente original", () => {
    render(
      <CondicionesOficialesBloque datos={datos({ licitacion_id: "PLACSP-1" })} licitacionId="TED-1" />,
    );

    expect(screen.getByText(/publicación oficial del expediente original PLACSP-1/)).toBeInTheDocument();
  });

  it("lo que sale de TED se rotula y se enlaza como TED, y no como republicación", () => {
    const url = "https://ted.europa.eu/es/notice/893925-2026/pdf";
    const deTed = datos({ fuente: "ted", licitacion_id: "ted:893925-2026", url_publicacion: url });
    render(<CondicionesOficialesBloque datos={deTed} licitacionId="AGREGADA-1" />);

    expect(screen.getByText("Publicación oficial (TED)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Ver la publicación en TED/ })).toHaveAttribute("href", url);
    expect(screen.getByRole("note")).toHaveTextContent(/la plataforma de origen no las publica/);
    expect(screen.queryByText(/PLACSP|republicación/)).not.toBeInTheDocument();
  });

  it("lo que publica la PSCP se rotula y se enlaza como PSCP", () => {
    const deLaPscp = datos({ fuente: "pscp", licitacion_id: "pscp:X", url_publicacion: "https://contractaciopublica.cat/x" });
    render(<CondicionesOficialesBloque datos={deLaPscp} licitacionId="pscp:X" />);

    expect(screen.getByText("Publicación oficial (PSCP)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Ver la publicación en PSCP/ })).toBeInTheDocument();
    expect(screen.queryByText(/PLACSP|TED/)).not.toBeInTheDocument();
  });

  it("pinta los indicios con su ámbito, lo publicado y su artículo", () => {
    render(
      <CondicionesOficialesBloque
        datos={datos({
          indicios: [
            {
              codigo: "solvencia_economica_excesiva",
              lote_numero: "2",
              titulo: "Volumen de negocios por encima del tope legal",
              detalle: "Pide 600.000 € de volumen anual de negocios, 3,0 veces el valor estimado.",
              base_legal: "Art. 87.1.a) LCSP",
              cita: "Volumen anual de negocios del mejor ejercicio",
            },
          ],
        })}
        licitacionId="LIC-1"
      />,
    );

    const nota = screen.getByRole("note");
    expect(within(nota).getByText("Una condición a revisar")).toBeInTheDocument();
    expect(within(nota).getByText(/· Lote 2/)).toBeInTheDocument();
    expect(within(nota).getByText("Volumen anual de negocios del mejor ejercicio")).toBeInTheDocument();
    expect(within(nota).getByText("Art. 87.1.a) LCSP")).toBeInTheDocument();
  });

  const INDICIO = {
    codigo: "juicio_de_valor_mayoritario" as const,
    lote_numero: null,
    titulo: "Más de la mitad de los puntos, por juicio de valor",
    detalle: "El 60 % de la puntuación depende de un juicio de valor.",
    base_legal: "Art. 146.2.a) LCSP",
    cita: null,
  };
  const plazo = (vence: string) => ({
    vence,
    desde: "2026-11-30",
    dias_habiles: 15,
    base_legal: "Art. 50.1.b) LCSP",
  });

  it("junto a los indicios pinta hasta cuándo se puede recurrir el pliego y desde qué fecha", () => {
    render(
      <CondicionesOficialesBloque
        datos={datos({ indicios: [INDICIO], plazo_recurso: plazo("2999-12-22") })}
        licitacionId="LIC-1"
      />,
    );

    const nota = screen.getByRole("note");
    expect(within(nota).getByText(/Puedes recurrir los pliegos hasta el 22 dic 2999/)).toBeInTheDocument();
    expect(within(nota).getByText(/15 días hábiles desde el anuncio de licitación/)).toHaveTextContent("30 nov 2026");
    expect(within(nota).getByText("Art. 50.1.b) LCSP")).toBeInTheDocument();
  });

  it("un plazo ya pasado se dice en condicional, sin darlo por cierto", () => {
    render(
      <CondicionesOficialesBloque
        datos={datos({ indicios: [INDICIO], plazo_recurso: plazo("2020-01-15") })}
        licitacionId="LIC-1"
      />,
    );

    expect(screen.getByText(/plazo para recurrir los pliegos habría vencido el 15 ene 2020/)).toBeInTheDocument();
  });

  it("sin indicios no pinta el plazo de recurso aunque la API lo traiga", () => {
    render(
      <CondicionesOficialesBloque
        datos={datos({ indicios: [], plazo_recurso: plazo("2999-12-22") })}
        licitacionId="LIC-1"
      />,
    );

    expect(screen.queryByText(/recurrir los pliegos/)).not.toBeInTheDocument();
  });

  it("sin indicios no pinta la nota", () => {
    render(<CondicionesOficialesBloque datos={datos({ indicios: [] })} licitacionId="LIC-1" />);

    expect(screen.queryByRole("note")).not.toBeInTheDocument();
  });

  it("sin ámbitos no pinta nada", () => {
    const { container } = render(
      <CondicionesOficialesBloque datos={datos({ ambitos: [] })} licitacionId="LIC-1" />,
    );

    expect(container).toBeEmptyDOMElement();
  });
});
