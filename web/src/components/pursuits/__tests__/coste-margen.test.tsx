import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import type { CosteOferta } from "@/hooks/use-pursuit-costes";
import { cifra } from "@/lib/coste-oferta";
import { respuestaDeContrato } from "@/test/contrato";

const h = vi.hoisted(() => ({
  coste: undefined as unknown,
  error: null as Error | null,
  escribe: true,
  guardar: vi.fn(),
  refetch: vi.fn(),
}));

vi.mock("@/hooks/use-pursuit-costes", () => ({
  usePursuitCostes: () => ({ data: h.coste, isPending: false, error: h.error, refetch: h.refetch }),
  useGuardarCostes: () => ({ mutate: h.guardar, isPending: false }),
}));
vi.mock("@/hooks/use-organization", () => ({ usePuedeEscribir: () => h.escribe }));
vi.mock("@/components/pliego/pagina-pliego-dialog", () => ({
  PaginaPliegoDialog: ({ cita }: { cita: { page_number: number } | null }) =>
    cita ? <p>página abierta {cita.page_number}</p> : null,
}));

import { CosteMargenPanel } from "@/components/pursuits/coste-margen";

/** 1.500 h a 60 €: el precio previsto gana 5.000 € y el competitivo pierde 10.000 €. */
const CON_COSTE = respuestaDeContrato("/api/v1/pursuits/{pursuit_id}/costes");
const VACIO: CosteOferta = { ...CON_COSTE, lineas: [], resumen: null, margenes: [] };

const montar = () => render(<CosteMargenPanel pursuitId={4} licitacionId="LIC-1" />);

beforeEach(() => {
  h.coste = VACIO;
  h.error = null;
  h.escribe = true;
  h.guardar.mockReset();
  h.refetch.mockReset();
});

describe("CosteMargenPanel", () => {
  it("sin líneas dice que falta el coste y no enseña margen", () => {
    montar();
    expect(screen.getByText("Falta el coste de la oferta")).toBeInTheDocument();
    expect(screen.queryByText("Margen de tu oferta prevista")).not.toBeInTheDocument();
  });

  it("un perfil del pliego entra con sus horas y sin coste, y no se guarda hasta ponerlo", () => {
    montar();
    expect(screen.getByText(/tarifa máxima 62,5 €\/h/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Añadir Consultor SAP al coste" }));
    expect(screen.getByLabelText("Cantidad")).toHaveValue("1500");
    expect(screen.getByLabelText("Coste unitario (€)")).toHaveValue("");

    fireEvent.click(screen.getByRole("button", { name: "Guardar coste" }));
    expect(h.guardar).not.toHaveBeenCalled();
    expect(screen.getByText("Falta el coste.")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Coste unitario (€)"), { target: { value: "37,13" } });
    fireEvent.click(screen.getByRole("button", { name: "Guardar coste" }));
    expect(h.guardar.mock.calls[0][0]).toEqual({
      expected_version: 3,
      lineas: [{ categoria: "personal", concepto: "Consultor SAP (horas)", cantidad: 1500, coste_unitario_eur: 37.13 }],
    });
  });

  it("la cita del perfil abre su página", () => {
    montar();
    fireEvent.click(screen.getByRole("button", { name: /Ver la cita de Consultor SAP/ }));
    expect(screen.getByText("página abierta 12")).toBeInTheDocument();
  });

  it("los indirectos se mandan como porcentaje", () => {
    h.coste = CON_COSTE;
    montar();
    fireEvent.click(screen.getByRole("button", { name: "Añadir indirectos en %" }));
    fireEvent.change(screen.getByLabelText("% sobre el coste directo"), { target: { value: "13,5" } });
    fireEvent.click(screen.getByRole("button", { name: "Guardar coste" }));
    expect(h.guardar.mock.calls[0][0].lineas[1]).toEqual({
      categoria: "indirectos",
      concepto: "Gastos generales",
      porcentaje: 13.5,
    });
  });

  it("enseña el margen de cada precio, con las pérdidas en negativo", () => {
    h.coste = CON_COSTE;
    montar();
    const fila = within(screen.getByRole("table")).getByRole("row", { name: /Escenario competitivo/ });
    expect(fila).toHaveTextContent("-10.000 €");
    expect(fila).toHaveTextContent("-12,5%");
    expect(screen.getByText("Baja máxima sin perder: 10,0%")).toBeInTheDocument();
  });

  it("la baja máxima sin perder nunca se redondea hacia arriba", () => {
    h.coste = { ...CON_COSTE, resumen: { ...CON_COSTE.resumen!, baja_equilibrio: 0.1286 } };
    montar();
    expect(screen.getByText("Baja máxima sin perder: 12,8%")).toBeInTheDocument();
  });

  it("dice que el precio del que sale el margen va sin IVA", () => {
    h.coste = CON_COSTE;
    montar();
    expect(screen.getByText(/ de 95\.000 € sin IVA$/)).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Importe sin IVA" })).toBeInTheDocument();
  });

  it.each([true, false])("con líneas pero sin coste directo dice que falta (escribe: %s)", (escribe) => {
    h.coste = {
      ...CON_COSTE,
      lineas: [{ categoria: "indirectos", concepto: "Estructura", porcentaje: 13, importe_eur: 0 }],
      resumen: null,
      margenes: [],
    };
    h.escribe = escribe;
    montar();
    expect(screen.getByText("Falta el coste directo")).toBeInTheDocument();
    expect(screen.queryByText("Falta el coste de la oferta")).not.toBeInTheDocument();
    expect(screen.queryByText("Margen de tu oferta prevista")).not.toBeInTheDocument();
    // Quien solo lee sigue viendo lo que hay escrito.
    if (!escribe) expect(screen.getByText("Estructura")).toBeInTheDocument();
  });

  it("al editar avisa de que las cifras son del último coste guardado", () => {
    h.coste = CON_COSTE;
    montar();
    expect(screen.queryByText(/cambios sin guardar/)).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Cantidad"), { target: { value: "1600" } });
    expect(screen.getByText(/cambios sin guardar/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Descartar" }));
    expect(screen.getByLabelText("Cantidad")).toHaveValue("1500");
  });

  it("si otra persona guarda mientras editas, conserva lo tuyo y lo dice", () => {
    h.coste = CON_COSTE;
    const { rerender } = montar();
    fireEvent.change(screen.getByLabelText("Cantidad"), { target: { value: "1600" } });
    h.coste = { ...CON_COSTE, version: 4, lineas: [{ ...CON_COSTE.lineas![0], cantidad: 1700 }] };
    rerender(<CosteMargenPanel pursuitId={4} licitacionId="LIC-1" />);
    expect(screen.getByLabelText("Cantidad")).toHaveValue("1600");
    fireEvent.click(screen.getByRole("button", { name: "Ver las suyas" }));
    expect(screen.getByLabelText("Cantidad")).toHaveValue("1700");
  });

  it.each([
    ["con_iva", /lleva IVA y tu coste no/],
    ["desconocido", /no dice si el presupuesto/],
    ["sin_dato", /No consta el presupuesto/],
  ] as const)("con el presupuesto %s explica por qué no hay escenarios", (base, texto) => {
    h.coste = {
      ...CON_COSTE,
      margenes: [],
      presupuesto: { importe_eur: base === "sin_dato" ? null : 121_000, base, ambito: "expediente" },
    };
    montar();
    expect(screen.getByText(texto)).toBeInTheDocument();
  });

  it("el rol de solo lectura ve las líneas sin controles", () => {
    h.coste = CON_COSTE;
    h.escribe = false;
    montar();
    expect(screen.getByText("Consultor SAP (horas)")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("un fallo de carga se puede reintentar", () => {
    h.coste = undefined;
    h.error = new Error("sin red");
    montar();
    expect(screen.getByText("No se pudo cargar el coste de la oferta")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(h.refetch).toHaveBeenCalledTimes(1);
  });
});

describe("cifra", () => {
  it.each([
    ["1500", 1500],
    ["37,13", 37.13],
    ["37.13", 37.13],
    [" 8 ", 8],
    ["1.500", null],
    ["1.500,20", null],
    ["-3", null],
    ["", null],
  ])("lee %j como %j", (texto, valor) => {
    expect(cifra(texto, 2)).toBe(valor);
  });

  it("con tres decimales, «1.500» sigue siendo ambiguo y se rechaza", () => {
    expect(cifra("1.500", 3)).toBeNull();
    expect(cifra("13,125", 3)).toBe(13.125);
  });
});
