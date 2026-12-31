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

import type { PrecioMirado } from "@/components/pursuits/coste-composicion";
import { CosteMargenPanel } from "@/components/pursuits/coste-margen";

/** 1.500 h a 60 €: el precio previsto gana 5.000 € y el competitivo pierde 10.000 €. */
const CON_COSTE = respuestaDeContrato("/api/v1/pursuits/{pursuit_id}/costes");
const VACIO: CosteOferta = { ...CON_COSTE, lineas: [], resumen: null, margenes: [] };

const [PREVISTA, COMPETITIVO] = CON_COSTE.margenes!;

const panel = (precio: PrecioMirado | null = PREVISTA) => (
  <CosteMargenPanel pursuitId={4} licitacionId="LIC-1" precio={precio} />
);
const montar = (coste: CosteOferta | null = CON_COSTE, precio?: PrecioMirado | null) => {
  h.coste = coste;
  return render(panel(precio));
};
const partes = () =>
  within(screen.getByRole("list", { name: "Partes del precio" }))
    .getAllByRole("listitem")
    .map((parte) => parte.textContent?.replace(/\s+/g, " "));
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
    expect(screen.queryByText("Margen")).not.toBeInTheDocument();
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
    pulsar("Editar el coste");
    pulsar("Añadir indirectos en %");
    escribir("% sobre el coste directo", "13,5");
    pulsar("Guardar coste");
    expect(h.guardar.mock.calls[0][0].lineas[1]).toEqual({
      categoria: "indirectos",
      concepto: "Gastos generales",
      porcentaje: 13.5,
    });
  });

  it("dice de qué está hecho el precio que se mira: lo que cuesta, lo que se gana y lo que se baja", () => {
    montar();
    expect(partes()).toEqual([
      "Consultor SAP (horas)Personal, 1500 a 60 €90.000 €",
      "Margen5,3% del precio5000 €",
      "BajadaSobre 100.000 € sin IVA5,0%",
      "Directo 90.000 €, indirectos 0 €. Baja máxima sin perder: 10,0%Coste total 90.000 €",
    ]);
  });

  it("a un precio que no cubre el coste, la pérdida va en negativo", () => {
    montar(CON_COSTE, COMPETITIVO);
    expect(screen.getByText("Pierdes")).toHaveTextContent(/10\.000/);
    expect(partes()).toContain("Pérdida-12,5% del precio-10.000 €");
  });

  it("a un precio que la API no ha calculado no resta por su cuenta", () => {
    montar(CON_COSTE, { precio_eur: 93_210, baja: 0.0679, margen_eur: null, margen_pct: null });
    expect(screen.getByText(/El margen a 93\.210\s€ se calcula al guardarlo/)).toBeInTheDocument();
    expect(screen.queryByText("Margen")).not.toBeInTheDocument();
  });

  it("la baja máxima sin perder nunca se redondea hacia arriba", () => {
    montar({ ...CON_COSTE, resumen: { ...CON_COSTE.resumen!, baja_equilibrio: 0.1286 } });
    expect(screen.getByText(/Baja máxima sin perder: 12,8%/)).toBeInTheDocument();
  });

  it.each([true, false])("con líneas pero sin coste directo dice que falta (escribe: %s)", (escribe) => {
    h.escribe = escribe;
    montar({ ...VACIO, lineas: [{ categoria: "indirectos", concepto: "Estructura", porcentaje: 13, importe_eur: 0 }] });
    expect(screen.getByText("Falta el coste directo")).toBeInTheDocument();
    expect(screen.queryByText("Falta el coste de la oferta")).not.toBeInTheDocument();
    expect(screen.queryByText("Margen")).not.toBeInTheDocument();
    // Lo que hay escrito se sigue viendo; quien solo lee no puede editarlo.
    expect(screen.getByText("Estructura")).toBeInTheDocument();
    expect(screen.queryAllByRole("button")).toHaveLength(escribe ? 1 : 0);
  });

  it("al editar avisa de que las cifras son del último coste guardado", () => {
    montar();
    pulsar("Editar el coste");
    expect(screen.queryByText(/cambios sin guardar/)).not.toBeInTheDocument();
    escribir("Cantidad", "1600");
    expect(screen.getByText(/cambios sin guardar/)).toBeInTheDocument();
    pulsar("Descartar");
    expect(screen.getByLabelText("Cantidad")).toHaveValue("1500");
    pulsar("Cerrar");
    expect(partes()).toHaveLength(4);
  });

  it("si otra persona guarda mientras editas, conserva lo tuyo y lo dice", () => {
    const { rerender } = montar();
    pulsar("Editar el coste");
    escribir("Cantidad", "1600");
    h.coste = { ...CON_COSTE, version: 4, lineas: [{ ...CON_COSTE.lineas![0], cantidad: 1700 }] };
    rerender(panel());
    expect(screen.getByLabelText("Cantidad")).toHaveValue("1600");
    pulsar("Ver las suyas");
    expect(screen.getByLabelText("Cantidad")).toHaveValue("1700");
  });

  it("con un presupuesto que no consta sin IVA no habla de bajada", () => {
    montar({ ...CON_COSTE, presupuesto: { importe_eur: 121_000, base: "con_iva", ambito: "expediente" } });
    expect(screen.getByText("Consultor SAP (horas)")).toBeInTheDocument();
    expect(screen.queryByText("Bajada")).not.toBeInTheDocument();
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
