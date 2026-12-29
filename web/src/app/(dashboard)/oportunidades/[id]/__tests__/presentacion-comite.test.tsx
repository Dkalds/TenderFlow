/**
 * CU-40 — la oportunidad proyectada en el comité.
 *
 * Se fija que cada bloque empieza por su conclusión, que lo que falta dice por
 * qué falta (nunca un cero), que un fallo no se lee como «sin dato», y que la
 * decisión se puede tomar sin salir de la pantalla.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { Pursuit } from "@/hooks/use-pursuits";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const listo = (data: unknown) => ({ data, isPending: false, error: null, refetch: vi.fn() });

const h = vi.hoisted(() => ({
  mutate: vi.fn(),
  checklist: {} as unknown,
  competencia: {} as unknown,
  precio: {} as unknown,
}));

vi.mock("@/hooks/use-pursuits", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-pursuits")>()),
  useUpdatePursuit: () => ({ mutate: h.mutate, isPending: false }),
}));
vi.mock("@/hooks/use-licitacion", () => ({
  useLicitacion: () => ({ data: { importe: 188_131, lotes: [] }, isPending: false, isError: false }),
}));
vi.mock("@/hooks/use-pursuit-checklist", () => ({ usePursuitChecklist: () => h.checklist }));
vi.mock("@/hooks/use-competencia-esperada", () => ({ useCompetenciaEsperada: () => h.competencia }));
vi.mock("@/hooks/use-price-scenarios", () => ({ usePriceScenarios: () => h.precio }));

import { PresentacionComite } from "../_components/presentacion-comite";
import { conclusionRequisitos } from "../_lib/conclusion-requisitos";

const PURSUIT = {
  id: 12,
  licitacion_id: "0596/2026",
  tender_title: "Licencias de analítica",
  tender_organo: "EMASESA",
  tender_deadline: null,
  status: "go_no_go",
  decision: "pending",
  offer_price_eur: null,
  lote_id: null,
  lote_numero: null,
  version: 4,
} as unknown as Pursuit;

const CHECKLIST = {
  ficha_estado: "extracted",
  requisitos_extraidos: 2,
  cumple: 1,
  no_cumple: 1,
  desconocido_extraidos: 0,
  familias: [
    {
      sin_hechos: false,
      items: [
        { requisito: "ISO 27001", veredicto: "cumple" },
        { requisito: "Volumen de negocios de 300.000 €", veredicto: "no_cumple" },
      ],
    },
  ],
};
const COMPETENCIA = {
  ofertas: { estimacion: 4, ventana_meses: 36 },
  rivales: { items: [{ nombre: "Rival Uno", empresa_id: 3, cuota_pct: 41 }], ventana_meses: 36 },
  incumbente: null,
};
const PRECIO = {
  tender_amount_eur: 188_131,
  tender_amount_base: "sin_iva",
  sample_quality: "robusta",
  cohort: ["cpv4", "importe"],
  scenarios: [{ name: "central", discount: 0.12, price_eur: 165_555 }],
};

beforeEach(() => {
  h.checklist = listo(CHECKLIST);
  h.competencia = listo(COMPETENCIA);
  h.precio = listo(PRECIO);
});
afterEach(() => h.mutate.mockClear());

const titulares = () => screen.getAllByRole("heading", { level: 3 }).map((t) => t.textContent);

/** La presentación con el botón que la abre, como en la cabecera de la ficha. */
function Montada({ pursuit = PURSUIT }: { pursuit?: Pursuit }) {
  const [abierta, setAbierta] = React.useState(true);
  const boton = React.useRef<HTMLButtonElement>(null);
  return (
    <>
      <button ref={boton}>Presentar</button>
      {abierta ? <PresentacionComite pursuit={pursuit} onCerrar={() => setAbierta(false)} volverA={boton} /> : null}
    </>
  );
}

describe("PresentacionComite", () => {
  it("cada bloque empieza por su conclusión, y lo que no se cumple va primero", () => {
    render(<Montada />);
    expect(screen.getByRole("dialog", { name: "Licencias de analítica" })).toBeInTheDocument();
    expect(titulares()).toEqual([
      "No se cumple 1 de 2 requisitos",
      "Se esperan unas 4 ofertas",
      expect.stringContaining("La oferta central baja un 12"),
    ]);
    const requisitos = screen.getAllByRole("listitem").map((li) => li.textContent);
    expect(requisitos[0]).toBe("No cumple: Volumen de negocios de 300.000 €");
  });

  it("sin dato dice por qué falta, y un fallo no se lee como «sin dato»", () => {
    h.checklist = listo({ ...CHECKLIST, ficha_estado: null, requisitos_extraidos: 0, familias: [] });
    h.competencia = listo({
      ofertas: { estimacion: null, sin_datos: "Ningún expediente publica ofertas.", ventana_meses: 36 },
      rivales: { items: [], ventana_meses: 36 },
    });
    h.precio = { data: undefined, isPending: false, error: new Error("500"), refetch: vi.fn() };
    render(<Montada />);

    expect(screen.getByText(/Falta extraer la ficha del pliego/)).toBeInTheDocument();
    expect(screen.getByText("Ningún expediente publica ofertas.")).toBeInTheDocument();
    expect(titulares()[2]).toBe("No se pudo cargar");
    expect(screen.queryByText("No hay adjudicaciones comparables")).not.toBeInTheDocument();
  });

  it("con solo la publicación oficial no afirma que se cumpla el pliego", () => {
    h.checklist = listo({
      ficha_estado: null,
      requisitos_extraidos: 1,
      cumple: 1,
      no_cumple: 0,
      desconocido_extraidos: 0,
      familias: [
        { etiqueta: "Solvencia económica", sin_hechos: false, items: [{ requisito: "Volumen", veredicto: "cumple" }] },
        { etiqueta: "Certificaciones", sin_hechos: true, items: [] },
        { etiqueta: "Equipo", sin_hechos: true, items: [] },
      ],
    });
    render(<Montada />);
    expect(titulares()[0]).toBe("Se cumple lo publicado, pero falta leer el pliego");
    expect(screen.getByText("Sin contrastar: «Certificaciones» y «Equipo».")).toBeInTheDocument();
  });

  it("una extracción fallida no se lee como «el pliego no pide nada»", () => {
    h.checklist = listo({ ...CHECKLIST, ficha_estado: "failed", requisitos_extraidos: 0, familias: [] });
    render(<Montada />);
    expect(screen.getByText(/No se pudo leer el pliego/)).toBeInTheDocument();
  });

  it.each([
    ["7226", /^El CPV no tiene muestra propia\. La media de todo el mercado es de unas 4 ofertas/],
    [null, /^El expediente no publica CPV\. La media de todo el mercado/],
  ])("la media de todo el mercado no se presenta como lo que se espera aquí (CPV %s)", (cpv4, aviso) => {
    h.competencia = listo({
      ...COMPETENCIA,
      cpv4,
      ofertas: { estimacion: 4, estimacion_nivel: "global", media_global: 4.1, ventana_meses: 36 },
    });
    render(<Montada />);
    expect(titulares()[1]).toBe("No hay dato de cuántos se presentarán");
    expect(screen.getByText(aviso)).toBeInTheDocument();
  });

  it.each([
    ["global", { cohort: ["global"] }, /contratos de cualquier objeto/],
    ["muestra corta", { sample_quality: "insuficiente" }, /Son muy pocos casos/],
  ])("precio con %s: los escenarios quedan como orientación", (_caso, datos, aviso) => {
    h.precio = listo({ ...PRECIO, ...datos });
    render(<Montada />);
    expect(titulares()[2]).toBe("No hay bastantes adjudicaciones parecidas");
    expect(screen.getByText(aviso)).toBeInTheDocument();
  });

  it("sin importe publicado dice que falta el importe, no los comparables", () => {
    h.precio = listo({ tender_amount_eur: 0, sample_quality: "insuficiente", cohort: [], scenarios: [] });
    render(<Montada />);
    expect(titulares()[2]).toBe("Falta el importe para calcularlo");
    expect(screen.getByText(/El expediente no publica importe/)).toBeInTheDocument();
  });

  it("si el pliego ya no publica el lote, no muestra precios del expediente", () => {
    render(<Montada pursuit={{ ...PURSUIT, lote_numero: "2" } as Pursuit} />);
    expect(screen.getByText(/El lote 2 ya no figura publicado/)).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Escenarios de precio" })).toBeNull();
  });

  it("no proyecta bajas cuando no consta el presupuesto sin IVA", () => {
    h.precio = listo({ ...PRECIO, tender_amount_base: "con_iva" });
    render(<Montada />);
    expect(titulares()[2]).toBe("No consta el presupuesto sin IVA");
    expect(screen.queryByRole("list", { name: "Escenarios de precio" })).toBeNull();
  });

  it("deja decidir sin salir, y no lo ofrece si ya está decidido", () => {
    const { rerender } = render(<Montada />);
    fireEvent.click(screen.getByRole("button", { name: "Decidir ahora" }));
    fireEvent.click(screen.getByRole("button", { name: "GO" }));
    fireEvent.change(screen.getByLabelText("Motivo de la decisión"), { target: { value: "Encaja" } });
    fireEvent.click(screen.getByRole("button", { name: "Guardar decisión" }));
    expect(h.mutate.mock.calls[0][0]).toEqual({
      status: "preparing",
      decision: "go",
      decision_reason: "Encaja",
      expected_version: 4,
    });

    rerender(
      <Montada pursuit={{ ...PURSUIT, decision: "go", decision_reason: "Encaja", status: "preparing" } as Pursuit} />,
    );
    expect(screen.queryByRole("button", { name: "Decidir ahora" })).not.toBeInTheDocument();
  });

  it("al cerrar, el foco vuelve al botón que la abrió", async () => {
    render(<Montada />);
    fireEvent.click(screen.getByRole("button", { name: "Cerrar" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Presentar" })).toHaveFocus());
  });
});

describe("conclusionRequisitos", () => {
  it.each([
    [{ requisitos_extraidos: 0, no_cumple: 0, desconocido_extraidos: 0 }, "Aún no hay requisitos que contrastar"],
    [{ requisitos_extraidos: 7, no_cumple: 2, desconocido_extraidos: 3 }, "No se cumplen 2 de 7 requisitos"],
    [{ requisitos_extraidos: 7, no_cumple: 0, desconocido_extraidos: 3 }, "Quedan 3 de 7 requisitos por comprobar"],
    [
      { ficha_estado: "extracted", requisitos_extraidos: 7, no_cumple: 0, desconocido_extraidos: 0 },
      "Se cumplen los 7 requisitos",
    ],
    [
      {
        ficha_estado: "extracted",
        requisitos_extraidos: 7,
        no_cumple: 0,
        desconocido_extraidos: 0,
        familias: [{ sin_hechos: true }],
      },
      "Se cumplen los 7 requisitos encontrados",
    ],
  ])("%j → %s", (datos, titular) => expect(conclusionRequisitos(datos)).toBe(titular));
});
