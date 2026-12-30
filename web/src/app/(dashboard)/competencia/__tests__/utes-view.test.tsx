/**
 * La vista de UTE montada entera sobre una respuesta tipada desde el esquema
 * generado: cada campo se busca en pantalla. Fija además lo que la red sólo da
 * al ratón y la lista da al teclado: elegir una empresa cambia la lista por la
 * de sus socios, desde cualquiera de las dos.
 */
import * as React from "react";
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";

import type { Schemas } from "@/lib/api-types";
import { formatCompactCurrency, formatCurrency, formatMonth } from "@/lib/utils";
import { conProveedores } from "@/test/proveedores";

const { useFilteredQuery } = vi.hoisted(() => ({ useFilteredQuery: vi.fn() }));
vi.mock("@/hooks/use-filtered-query", () => ({ useFilteredQuery }));
// La exportación no es el sujeto: basta con que la cabecera la monte con su rótulo.
vi.mock("@/components/export-popover", () => ({
  ExportPopover: ({ label }: { label: string }) => React.createElement("button", { type: "button" }, label),
}));

import UtesView from "../_components/utes-view";
import { RED_ALTO, RED_ANCHO } from "../_hooks/utes-red";

type UTEResult = Schemas["UTEResult"];

const INDIVIDUAL = { count: 978, importe_medio: 560_000, importe_total: 547_700_000 };

const RESPUESTA: UTEResult = {
  kpis: {
    total_ute: 148,
    importe_ute: 282_500_000,
    ticket_medio_ute: 1_900_000,
    ticket_medio_individual: 560_000,
    empresas_distintas: 61,
  },
  top_miembros: [
    { nombre: "UTE ACME - BETA", count: 9, importe: 31_200_000 },
    { nombre: "UTE DELTA - EPSILON", count: 5, importe: 2_500_000 },
    { nombre: "UTE BETA - GAMMA", count: 3, importe: 900_000 },
  ],
  socios_frecuentes: [
    { empresa_a: "ACME", empresa_b: "BETA", contratos: 9, importe: 31_200_000 },
    { empresa_a: "BETA", empresa_b: "GAMMA", contratos: 3, importe: 900_000 },
    { empresa_a: "DELTA", empresa_b: "EPSILON", contratos: 5, importe: 2_500_000 },
  ],
  evolucion: [
    { period: "2025-12", contratos: 4, importe: 6_000_000 },
    { period: "2026-01", contratos: 7, importe: 12_300_000 },
  ],
  tabla_comparativa: {
    ute: { count: 148, importe_medio: 1_900_000, importe_total: 282_500_000 },
    individual: INDIVIDUAL,
  },
  socios_truncado: false,
};

const SIN_UTE: UTEResult = {
  kpis: {
    total_ute: 0,
    importe_ute: 0,
    ticket_medio_ute: 0,
    ticket_medio_individual: 560_000,
    empresas_distintas: 0,
  },
  top_miembros: [],
  socios_frecuentes: [],
  evolucion: [],
  tabla_comparativa: { ute: { count: 0, importe_medio: 0, importe_total: 0 }, individual: INDIVIDUAL },
  socios_truncado: false,
};

/** Los importes llevan un espacio duro antes del «€», y testing-library normaliza los espacios. */
const plano = (texto: string) => texto.replace(/\s+/g, " ");
const euros = (importe: number) => plano(formatCurrency(importe));

function montar(consulta: { data?: UTEResult; isLoading?: boolean; error?: unknown; refetch?: () => void }) {
  useFilteredQuery.mockReturnValue({ data: undefined, isLoading: false, error: null, refetch: vi.fn(), ...consulta });
  return render(<UtesView />, { wrapper: conProveedores() });
}

const titular = () => screen.getByRole("heading", { level: 2 });
const tituloDeLista = (nombre: string) => screen.queryByRole("heading", { level: 3, name: nombre });
const textosDeLista = () =>
  screen.getAllByRole("button", { name: /^Ver las alianzas de / }).map((fila) => fila.textContent);
/** La cifra de cada una de las dos formas en «Importe medio por contrato». */
const importeMedio = (forma: "En UTE" | "En solitario") =>
  within(screen.getByText("Importe medio por contrato").parentElement!).getByText(forma).nextElementSibling;

describe("UTE — el contrato de la API llega a pantalla", () => {
  it("pide las UTE del ámbito, y titula y compara con las cifras de la API", () => {
    montar({ data: RESPUESTA });

    expect(useFilteredQuery).toHaveBeenCalledWith(["analytics", "utes"], "/api/v1/analytics/utes", expect.anything());
    // El h1 es el del espacio (`SpaceShell`): la vista no pone otro.
    expect(screen.queryByRole("heading", { level: 1 })).not.toBeInTheDocument();
    const [ute, individual] = [formatCompactCurrency(1_900_000), formatCompactCurrency(560_000)];
    expect(titular()).toHaveTextContent(
      plano(`En UTE, el contrato medio es de ${ute}; en solitario, de ${individual}`),
    );
    expect(screen.getByText(`148 adjudicaciones a UTE · ${euros(282_500_000)}.`, { exact: false })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Exportar UTE" })).toBeInTheDocument();

    expect(screen.getByText("Adjudicaciones a UTE")).toBeInTheDocument();
    expect(screen.getByText("frente a 978 en solitario")).toBeInTheDocument();
    expect(screen.getByText(`frente a ${euros(547_700_000)} en solitario`)).toBeInTheDocument();
    // El recuento de nombres de UTE no es un número de empresas: no se enseña.
    expect(screen.queryByText("Empresas distintas")).not.toBeInTheDocument();
    expect(importeMedio("En UTE")).toHaveTextContent(euros(1_900_000));
    expect(importeMedio("En solitario")).toHaveTextContent(euros(560_000));
  });

  it("pinta la evolución mes a mes (`evolucion[].period` y `contratos`)", () => {
    montar({ data: RESPUESTA });

    const tabla = within(screen.getByRole("table", { name: "UTE adjudicadas e importe, por mes" }));
    const celdasDe = (period: string) => {
      const fila = tabla.getByRole("rowheader", { name: formatMonth(period, true) }).closest("tr")!;
      return within(fila)
        .getAllByRole("cell")
        .map((celda) => plano(celda.textContent ?? ""));
    };
    expect(celdasDe("2025-12")).toEqual(["4", euros(6_000_000)]);
    expect(celdasDe("2026-01")).toEqual(["7", euros(12_300_000)]);
    // Cada gráfico dice su escala: el mes con más UTE es el de 7.
    expect(screen.getByText("máximo 7 en un mes")).toBeInTheDocument();
  });

  it("lista las UTE con más adjudicaciones y deja buscar entre ellas", () => {
    montar({ data: RESPUESTA });

    const ranking = within(screen.getByRole("columnheader", { name: "Adjudicaciones" }).closest("table")!);
    expect(ranking.getAllByRole("row")).toHaveLength(1 + 3);
    expect(ranking.getByText("UTE ACME - BETA")).toBeInTheDocument();
    expect(screen.getByText(/^3 de 3 UTE\./)).toBeInTheDocument();

    const buscador = screen.getByRole("combobox", { name: "Buscar UTE" });
    expect(buscador.closest("[data-search-input]")).not.toBeNull(); // el que enfoca «/»
    fireEvent.change(buscador, { target: { value: "épsilon" } });

    expect(ranking.getByText("UTE DELTA - EPSILON")).toBeInTheDocument();
    expect(ranking.queryByText("UTE ACME - BETA")).not.toBeInTheDocument();
    expect(screen.getByText(/^1 de 3 UTE\./)).toBeInTheDocument();
  });
});

describe("UTE — la red y su lista", () => {
  it("dibuja un nodo por empresa y deja el dibujo fuera del lector de pantalla", () => {
    const { container } = montar({ data: RESPUESTA });

    const dibujo = container.querySelector(`svg[viewBox="0 0 ${RED_ANCHO} ${RED_ALTO}"]`);
    expect(dibujo).toHaveAttribute("aria-hidden", "true");
    expect(dibujo?.querySelectorAll("[data-nodo]")).toHaveLength(5);
    expect(dibujo?.querySelectorAll("line")).toHaveLength(3);
    expect(screen.getByText(/^Los 3 pares con más UTE del ámbito, no todos\./)).toBeInTheDocument();
    // Sin corte, el pie no dice desde qué día cuentan.
    expect(screen.queryByText(/Cuentan las UTE/)).not.toBeInTheDocument();
  });

  it("lista los pares, del más repetido al menos, y elegir una empresa la cambia por la de sus socios", () => {
    montar({ data: RESPUESTA });

    expect(tituloDeLista("Las alianzas más repetidas")).toBeInTheDocument();
    expect(textosDeLista()).toEqual([
      expect.stringMatching(/ACME \+ BETA.*9 UTE/),
      expect.stringContaining("DELTA + EPSILON"),
      expect.stringContaining("BETA + GAMMA"),
    ]);

    fireEvent.click(screen.getByRole("button", { name: /BETA \+ GAMMA/ }));

    expect(tituloDeLista("Con quién se alía BETA")).toBeInTheDocument();
    expect(tituloDeLista("Las alianzas más repetidas")).not.toBeInTheDocument();
    expect(textosDeLista()).toEqual([expect.stringContaining("ACME"), expect.stringContaining("GAMMA")]);

    fireEvent.click(screen.getByRole("button", { name: "Ver todas" }));

    expect(tituloDeLista("Las alianzas más repetidas")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /DELTA \+ EPSILON/ })).toBeInTheDocument();
  });

  it("pulsar un nodo lo elige, marca sus alianzas con su número de UTE y, a la segunda, lo suelta", () => {
    const { container } = montar({ data: RESPUESTA });
    const nodo = (nombre: string) => container.querySelector(`[data-nodo="${nombre}"]`)!;

    fireEvent.click(nodo("DELTA"));

    expect(tituloDeLista("Con quién se alía DELTA")).toBeInTheDocument();
    expect(nodo("DELTA")).toHaveAttribute("data-estado", "elegido");
    expect(nodo("EPSILON")).toHaveAttribute("data-estado", "socio");
    expect(nodo("ACME")).toHaveAttribute("data-estado", "atenuado");
    // La pastilla a mitad de línea: las 5 UTE de DELTA con EPSILON.
    const pastillas = [...container.querySelectorAll("svg[aria-hidden] g:not([data-nodo]) > text")];
    expect(pastillas.map((p) => p.textContent)).toEqual(["5"]);

    fireEvent.click(nodo("DELTA"));

    expect(tituloDeLista("Las alianzas más repetidas")).toBeInTheDocument();
    expect(nodo("DELTA")).toHaveAttribute("data-estado", "normal");
  });
});

// Por encima de un tope, el backend lee solo las adjudicaciones a UTE más
// recientes (`socios_truncado`, ADR-026 camino 2): sin decirlo, los pares se
// leerían como los de todo el ámbito.
describe("UTE — socios de una lectura con tope", () => {
  const CORTE = { socios_truncado: true, socios_corte: "2024-03-12" };
  const SIN_PAREJAS =
    "Cuentan las UTE adjudicadas después del 12 mar 2024. Ninguna pareja de empresas ha firmado una UTE junta en ese tramo.";

  it("la red y la lista dicen desde qué día cuentan, sin llamarlo «del ámbito»", () => {
    montar({ data: { ...RESPUESTA, ...CORTE } });
    expect(screen.getAllByText(/Cuentan las UTE adjudicadas después del 12 mar 2024\./)).toHaveLength(2);
    expect(screen.getByText(/Los 3 pares con más UTE, no todos\./)).toBeInTheDocument();
    expect(screen.queryByText(/pares con más UTE del ámbito/)).not.toBeInTheDocument();
  });

  it("sin pares lo dicen los dos vacíos, sin proponer ampliar las fechas", () => {
    montar({ data: { ...RESPUESTA, socios_frecuentes: [], ...CORTE } });
    expect(screen.getByText("Ningún par de socios")).toBeInTheDocument();
    expect(screen.getByText("Ninguna alianza que listar")).toBeInTheDocument();
    expect(screen.getByText(SIN_PAREJAS)).toBeInTheDocument();
    expect(screen.getByText("Cuentan las UTE adjudicadas después del 12 mar 2024.")).toBeInTheDocument();
    expect(screen.queryByText(/para ver quién se alía con quién/)).not.toBeInTheDocument();
    // Los demás paneles cuentan todo el ámbito, sin corte, y siguen con su dato.
    expect(screen.getByText(/^3 de 3 UTE\./)).toBeInTheDocument();
  });

  it("sin ninguna UTE, el vacío único conserva el alcance", () => {
    montar({ data: { ...SIN_UTE, ...CORTE } });
    expect(screen.getByText(SIN_PAREJAS)).toBeInTheDocument();
    expect(screen.queryByText(/para ver quién se alía con quién/)).not.toBeInTheDocument();
  });
});

describe("UTE — sin dato", () => {
  const PREGUNTA = "Con quién se alía cada competidor para ganar";

  it("sin UTE en el ámbito lo dice una sola vez, y el titular no afirma un importe medio de cero", () => {
    montar({ data: SIN_UTE });

    expect(titular()).toHaveTextContent(PREGUNTA);
    expect(screen.getByText("Ninguna UTE ha ganado en este ámbito")).toBeInTheDocument();
    expect(screen.getByText(/^Ninguna adjudicación del ámbito es de una unión temporal/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ver quién gana en solitario" })).toHaveAttribute(
      "href",
      "/competencia?vista=competidores",
    );
    // Eran cuatro paneles vacíos repitiendo la misma ausencia.
    for (const repetido of [
      "Ningún par de socios",
      "Ninguna alianza que listar",
      "Ningún mes con UTE",
      "Ninguna UTE",
    ]) {
      expect(screen.queryByText(repetido)).not.toBeInTheDocument();
    }
    // En solitario sí hay contratos: su barra y su cifra siguen ahí.
    expect(importeMedio("En UTE")).toHaveTextContent("—");
    expect(importeMedio("En solitario")).toHaveTextContent(euros(560_000));
  });

  it("mientras carga se queda en la pregunta de la vista, sin cifras a medias", () => {
    montar({ isLoading: true });

    expect(titular()).toHaveTextContent(PREGUNTA);
    expect(screen.queryByText(/en solitario/)).not.toBeInTheDocument();
    expect(screen.queryByText("Ningún par de socios")).not.toBeInTheDocument();
  });

  it("si la petición falla lo dice y deja reintentar", () => {
    const refetch = vi.fn();
    montar({ error: new Error("sin respuesta"), refetch });

    expect(screen.getByRole("alert")).toHaveTextContent("No se pudieron cargar las UTE");
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(refetch).toHaveBeenCalledTimes(1);
  });
});
