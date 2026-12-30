import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, within } from "@testing-library/react";

/**
 * Los KPIs salen de `GET /pursuits/cartera/resumen` y no de sumar las filas: el
 * fixture los hace incompatibles a propósito, porque un total sumado en cliente
 * solo se distingue del bueno cuando no coinciden (ADR-014).
 */

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams() }));
vi.mock("@/lib/analytics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/analytics")>()),
  registrarEvento: vi.fn(),
}));

const { toastSuccess, mutate, servidor } = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  mutate: vi.fn(),
  servidor: {
    resumen: { data: undefined as Record<string, number> | undefined, isPending: false },
    eventos: { data: [] as object[] | undefined, isPending: false, error: null },
    eventosPedidos: [] as (number | null)[],
  },
}));
vi.mock("@/lib/toast", () => ({ toast: { success: toastSuccess, error: vi.fn() } }));

const contratos = [
  {
    id: 11,
    organization_id: 1,
    pursuit_id: 7,
    licitacion_id: "LIC-VIGENTE",
    titulo: "Mantenimiento SAP",
    organo_contratacion: "Ayuntamiento",
    tecnologia: "SAP",
    cpv: null,
    fecha_inicio: "2025-01-01",
    fecha_fin_efectiva: "2027-01-01",
    fecha_fin_origen: "publicada",
    importe_adjudicado: 100000,
    prorrogas_aplicadas: 0,
    renovacion_pursuit_id: null,
    meses_restantes: 4,
    relicitacion_desde: "2026-07-01",
    relicitacion_hasta: "2026-10-01",
  },
  {
    id: 12,
    organization_id: 1,
    pursuit_id: 8,
    licitacion_id: "LIC-OTRO",
    titulo: "Soporte Oracle",
    organo_contratacion: "Diputación",
    tecnologia: "Oracle",
    prorrogas_aplicadas: 0,
    renovacion_pursuit_id: 99,
  },
];

vi.mock("@/hooks/use-cartera", () => ({
  useCartera: () => ({ data: contratos, isPending: false, error: null, refetch: vi.fn() }),
  useCarteraResumen: () => servidor.resumen,
  useCarteraEventos: (carteraId: number | null) => {
    servidor.eventosPedidos.push(carteraId);
    return servidor.eventos;
  },
  usePrepararRenovacion: () => ({ mutate, isPending: false, error: null }),
}));

import { TooltipProvider } from "@/components/ui/tooltip";
import { formatCompactCurrency } from "@/lib/utils";
import CarteraView from "../_components/cartera-view";

const pintar = () => render(<CarteraView />, { wrapper: TooltipProvider });
/** La celda entera de un KPI, para no confundir su cifra con la de la tabla. */
const kpi = (label: string) => screen.getByText(label).closest<HTMLElement>('[data-slot="stat-cell"]')!;
const inspector = () => within(screen.getByRole("complementary", { name: "Detalle del contrato seleccionado" }));
const elegir = (titulo: string) => fireEvent.click(screen.getByRole("button", { name: `Ver detalle de ${titulo}` }));

beforeEach(() => {
  servidor.resumen = {
    data: {
      organization_id: 1,
      contratos_vivos: 7,
      importe_en_ejecucion_eur: 4_200_000,
      vencen_6_meses: 3,
      vencen_6_meses_importe_eur: 900_000,
      sin_renovacion_preparada: 2,
    },
    isPending: false,
  };
  servidor.eventos = { data: [], isPending: false, error: null };
  servidor.eventosPedidos = [];
});

describe("CarteraView · franja de KPIs", () => {
  it("las cuatro cifras vienen del resumen del servidor, no de las dos filas", () => {
    pintar();

    // Sumando las filas saldrían 2 contratos y 100 mil €.
    expect(within(kpi("Contratos vivos")).getByText("7")).toBeInTheDocument();
    // Con el formateador y no un literal: el ICU de cada sistema espacia distinto
    // la notación compacta. Se normaliza como Testing Library normaliza el DOM.
    const importe = formatCompactCurrency(4_200_000).replace(/\s+/g, " ");
    expect(within(kpi("Importe en ejecución")).getByText(importe)).toBeInTheDocument();
    expect(within(kpi("Vencen en 6 meses")).getByText("3")).toBeInTheDocument();
    expect(within(kpi("Vencen en 6 meses")).getByText(/900 mil €/)).toBeInTheDocument();
    const sinRenovacion = within(kpi("Sin renovación preparada"));
    expect(sinRenovacion.getByText("2")).toBeInTheDocument();
    expect(sinRenovacion.getByText("De los que vencen en 6 meses")).toBeInTheDocument();
  });

  it("mientras el resumen no ha llegado enseña esqueleto, no ceros", () => {
    servidor.resumen = { data: undefined, isPending: true };
    pintar();

    const celda = kpi("Contratos vivos");
    expect(within(celda).queryByText("0")).not.toBeInTheDocument();
    expect(celda.querySelector(".tf-shimmer")).not.toBeNull();
  });
});

describe("CarteraView · inspector", () => {
  it("al elegir un contrato enseña su detalle y pide su cronología", () => {
    servidor.eventos.data = [
      { fecha: "2025-01-15", tipo: "formalizacion", descripcion: "Contrato formalizado", importe_delta_eur: null },
      { fecha: "2026-03-01", tipo: "modificacion", descripcion: "Ampliación de alcance", importe_delta_eur: 12000 },
    ];
    pintar();

    // Sin selección no hay inspector: ni panel vacío ni petición de cronología.
    expect(screen.queryByRole("complementary")).toBeNull();
    expect(servidor.eventosPedidos).toEqual([]);

    elegir("Mantenimiento SAP");

    expect(servidor.eventosPedidos.at(-1)).toBe(11);
    expect(inspector().getByRole("heading", { name: "Mantenimiento SAP" })).toBeInTheDocument();
    for (const texto of ["1 ene 2027", "1 ene 2025", "100 mil €", "LIC-VIGENTE", /1 jul 2026/]) {
      expect(inspector().getByText(texto)).toBeInTheDocument();
    }
    for (const evento of ["Contrato formalizado", "Ampliación de alcance", /\+12 mil €/]) {
      expect(inspector().getByText(evento)).toBeInTheDocument();
    }

    // El mismo botón lo cierra.
    elegir("Mantenimiento SAP");
    expect(screen.queryByRole("complementary")).toBeNull();
  });

  it("dice que la cronología está cargando y que está vacía, en vez de callar", () => {
    servidor.eventos = { data: undefined, isPending: true, error: null };
    const { rerender } = pintar();
    elegir("Mantenimiento SAP");
    expect(screen.getByRole("status", { name: "Cargando la cronología del contrato" })).toBeInTheDocument();

    servidor.eventos = { data: [], isPending: false, error: null };
    rerender(<CarteraView />);
    expect(screen.getByText("Sin eventos registrados desde la adjudicación.")).toBeInTheDocument();
  });
});

describe("CarteraView · preparar renovación", () => {
  it("solo ofrece el botón donde no hay renovación; la que existe se enlaza desde la fila y desde el inspector", () => {
    pintar();
    expect(screen.getAllByRole("button", { name: "Preparar renovación" })).toHaveLength(1);

    elegir("Soporte Oracle");
    const enInspector = inspector().getByRole("link", { name: "Abrir la oportunidad de renovación" });
    expect(enInspector).toHaveAttribute("href", "/oportunidades/99");
    const enFila = screen.getByRole("link", { name: "Ver oportunidad de renovación" });
    expect(enFila).toHaveAttribute("href", "/oportunidades/99");
  });

  it("pide el expediente de la relicitación y rechaza el vigente", () => {
    pintar();
    fireEvent.click(screen.getByRole("button", { name: "Preparar renovación" }));

    const campo = screen.getByLabelText("Expediente de la relicitación");
    const crear = screen.getByRole("button", { name: "Crear oportunidad" });
    expect(crear).toBeDisabled();

    fireEvent.change(campo, { target: { value: "LIC-VIGENTE" } });
    expect(screen.getByText(/Ese es el expediente del contrato vigente/)).toBeInTheDocument();
    expect(crear).toBeDisabled();

    fireEvent.change(campo, { target: { value: " LIC-NUEVA " } });
    fireEvent.click(crear);
    expect(mutate).toHaveBeenCalledWith(
      { carteraId: 11, licitacionId: "LIC-NUEVA" },
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );

    mutate.mock.calls[0][1].onSuccess({ cartera_id: 11, renovacion_pursuit_id: 50, creada: false });
    expect(toastSuccess).toHaveBeenCalledWith("Este contrato ya tenía su oportunidad de renovación");
  });
});
