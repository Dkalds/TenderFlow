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

const montar = (coste: CosteOferta | null = CON_COSTE) => {
  h.coste = coste;
  return render(<CosteMargenPanel pursuitId={4} licitacionId="LIC-1" />);
};
const escribir = (campo: string, value: string) =>
  fireEvent.change(screen.getByLabelText(campo), { target: { value } });
const pulsar = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

beforeEach(() => {
  h.error = null;
  h.escribe = true;
  h.guardar.mockReset();
  h.refetch.mockReset();
});

describe("CosteMargenPanel", () => {
  it("sin líneas pide el coste: un perfil del pliego entra con sus horas y no se guarda hasta ponérselo", () => {
    montar(VACIO);
    expect(screen.getByText("Falta el coste de la oferta")).toBeInTheDocument();
    expect(screen.queryByText("Margen de tu oferta prevista")).not.toBeInTheDocument();
    expect(screen.getByText(/tarifa máxima 62,5 €\/h/)).toBeInTheDocument();
    pulsar("Añadir Consultor SAP al coste");
    expect(screen.getByLabelText("Cantidad")).toHaveValue("1500");
    expect(screen.getByLabelText("Coste unitario (€)")).toHaveValue("");

    pulsar("Guardar coste");
    expect(h.guardar).not.toHaveBeenCalled();
    expect(screen.getByText("Falta el coste.")).toBeInTheDocument();

    escribir("Coste unitario (€)", "37,13");
    pulsar("Guardar coste");
    expect(h.guardar.mock.calls[0][0]).toEqual({
      expected_version: 3,
      lineas: [{ categoria: "personal", concepto: "Consultor SAP (horas)", cantidad: 1500, coste_unitario_eur: 37.13 }],
    });
  });

  it("la cita del perfil abre su página", () => {
    montar(VACIO);
    pulsar(/Ver la cita de Consultor SAP/);
    expect(screen.getByText("página abierta 12")).toBeInTheDocument();
  });

  it("los indirectos se mandan como porcentaje", () => {
    montar();
    pulsar("Añadir indirectos en %");
    escribir("% sobre el coste directo", "13,5");
    pulsar("Guardar coste");
    expect(h.guardar.mock.calls[0][0].lineas[1]).toEqual({
      categoria: "indirectos",
      concepto: "Gastos generales",
      porcentaje: 13.5,
    });
  });

  it("enseña el margen de cada precio, sin IVA y con las pérdidas en negativo", () => {
    montar();
    const fila = within(screen.getByRole("table")).getByRole("row", { name: /Escenario competitivo/ });
    expect(fila).toHaveTextContent("-10.000 €");
    expect(fila).toHaveTextContent("-12,5%");
    expect(screen.getByText("Baja máxima sin perder: 10,0%")).toBeInTheDocument();
    expect(screen.getByText(/ de 95\.000 € sin IVA$/)).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Importe sin IVA" })).toBeInTheDocument();
  });

  it("la baja máxima sin perder nunca se redondea hacia arriba", () => {
    montar({ ...CON_COSTE, resumen: { ...CON_COSTE.resumen!, baja_equilibrio: 0.1286 } });
    expect(screen.getByText("Baja máxima sin perder: 12,8%")).toBeInTheDocument();
  });

  it.each([true, false])("con líneas pero sin coste directo dice que falta (escribe: %s)", (escribe) => {
    h.escribe = escribe;
    montar({ ...VACIO, lineas: [{ categoria: "indirectos", concepto: "Estructura", porcentaje: 13, importe_eur: 0 }] });
    expect(screen.getByText("Falta el coste directo")).toBeInTheDocument();
    expect(screen.queryByText("Falta el coste de la oferta")).not.toBeInTheDocument();
    expect(screen.queryByText("Margen de tu oferta prevista")).not.toBeInTheDocument();
    // Quien solo lee sigue viendo lo que hay escrito.
    if (!escribe) expect(screen.getByText("Estructura")).toBeInTheDocument();
  });

  it("al editar avisa de que las cifras son del último coste guardado", () => {
    montar();
    expect(screen.queryByText(/cambios sin guardar/)).not.toBeInTheDocument();
    escribir("Cantidad", "1600");
    expect(screen.getByText(/cambios sin guardar/)).toBeInTheDocument();
    pulsar("Descartar");
    expect(screen.getByLabelText("Cantidad")).toHaveValue("1500");
  });

  it("si otra persona guarda mientras editas, conserva lo tuyo y lo dice", () => {
    const { rerender } = montar();
    escribir("Cantidad", "1600");
    h.coste = { ...CON_COSTE, version: 4, lineas: [{ ...CON_COSTE.lineas![0], cantidad: 1700 }] };
    rerender(<CosteMargenPanel pursuitId={4} licitacionId="LIC-1" />);
    expect(screen.getByLabelText("Cantidad")).toHaveValue("1600");
    pulsar("Ver las suyas");
    expect(screen.getByLabelText("Cantidad")).toHaveValue("1700");
  });

  it.each([
    ["con_iva", /lleva IVA y tu coste no/],
    ["desconocido", /no dice si el presupuesto/],
    ["sin_dato", /No consta el presupuesto/],
  ] as const)("con el presupuesto %s explica por qué no hay escenarios", (base, texto) => {
    const importe_eur = base === "sin_dato" ? null : 121_000;
    montar({ ...CON_COSTE, margenes: [], presupuesto: { importe_eur, base, ambito: "expediente" } });
    expect(screen.getByText(texto)).toBeInTheDocument();
  });

  it("el rol de solo lectura ve las líneas sin controles", () => {
    h.escribe = false;
    montar();
    expect(screen.getByText("Consultor SAP (horas)")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("un fallo de carga lo dice", () => {
    h.error = new Error("sin red");
    montar(null);
    expect(screen.getByText("No se pudo cargar el coste de la oferta")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(h.refetch).toHaveBeenCalledTimes(1);
  });
});

it.each([
  ["1500", 2, 1500],
  ["37,13", 2, 37.13],
  ["37.13", 2, 37.13],
  [" 8 ", 2, 8],
  ["1.500", 2, null],
  ["1.500,20", 2, null],
  ["-3", 2, null],
  ["", 2, null],
  // Con tres decimales, «1.500» sigue siendo ambiguo y se rechaza.
  ["1.500", 3, null],
  ["13,125", 3, 13.125],
])("cifra lee %j con %i decimales como %j", (texto, decimales, valor) => {
  expect(cifra(texto, decimales)).toBe(valor);
});
