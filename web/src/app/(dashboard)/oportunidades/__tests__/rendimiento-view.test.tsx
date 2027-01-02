import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, within } from "@testing-library/react";
import type { PursuitMetrics, PursuitStatus } from "@/hooks/use-pursuits";
import type { RangoPeriodo } from "@/lib/periodo";

// URL de jsdom y el doble de `next/navigation` que la lee como Next: el
// periodo se escribe sin navegar y la vista tiene que enterarse igual.
vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

const backend = vi.hoisted(() => ({
  data: undefined as unknown,
  estado: {} as Record<string, unknown>,
  rangos: [] as RangoPeriodo[],
}));
vi.mock("../_hooks/use-metricas-periodo", () => ({
  useMetricasPeriodo: (rango: RangoPeriodo) => {
    backend.rangos.push(rango);
    return {
      data: backend.data,
      isPending: false,
      isPlaceholderData: false,
      error: null,
      refetch: vi.fn(),
      ...backend.estado,
    };
  },
}));

import Vista from "../_components/rendimiento-view";
import { RendimientoAcciones } from "../_components/rendimiento-acciones";
import { irA, router } from "@/test/navegacion-superficial";
import { conPantalla } from "@/test/pantalla";
import { TooltipProvider } from "@/components/ui/tooltip";

const query = () => new URLSearchParams(window.location.search);
const boton = (name: string | RegExp) => screen.getByRole("button", { name });
/** La vista y su selector, que va en la cabecera del espacio. */
const pintar = () =>
  render(
    <TooltipProvider>
      <RendimientoAcciones />
      <Vista />
    </TooltipProvider>,
  );

const estado = (nombre: PursuitStatus, n: number) => ({
  estado: nombre,
  n,
  proximo_cierre: null,
  importe_eur: 0,
  sin_importe: 0,
  sin_decidir: 0,
});

const METRICS: PursuitMetrics = {
  organization_id: 1,
  unidad_de_conteo: "oportunidad",
  pursuits_identified: 12,
  pursuits_submitted: 6,
  pursuits_won: 2,
  pursuits_lost: 3,
  pursuits_desiertas: 1,
  oportunidades_por_estado: [
    estado("identified", 4),
    estado("submitted", 1),
    estado("won", 2),
    estado("lost", 3),
    estado("withdrawn", 2),
  ],
  pipeline_plazo_vencido: 0,
  win_rate: 0.5,
  awarded_amount_eur: 250000,
  median_decision_time_hours: 72,
  pipeline_value_eur: 120000,
  pipeline_sin_importe: 1,
  perdidas_n_minimo: 5,
  perdidas_por_motivo: [],
  retiradas_por_motivo: [],
  prevision_trimestral: {},
  probabilidades_etapa_usadas: {},
  radar_quality: {
    minimo_por_banda: 5,
    pursuits_con_banda: 8,
    pursuits_total: 10,
    ventana_origen: "historico_observado",
    ventana_desde: "2025-01-01T00:00:00Z",
    ventana_hasta: "2026-09-01T00:00:00Z",
    bandas: [
      {
        banda: "Caliente",
        abiertas: 6,
        cerradas: 5,
        ganadas: 3,
        perdidas: 3,
        resueltas: 6,
        precision: 0.5,
        tasa_cierre: 0.83,
        suficiente: true,
      },
      {
        banda: "Tibia",
        abiertas: 2,
        cerradas: 2,
        ganadas: 0,
        perdidas: 2,
        resueltas: 2,
        precision: null,
        tasa_cierre: null,
        suficiente: false,
      },
    ],
  },
};

const NINGUNA = {
  ...METRICS,
  pursuits_identified: 0,
  pursuits_submitted: 0,
  pursuits_won: 0,
  pursuits_lost: 0,
  pursuits_desiertas: 0,
  oportunidades_por_estado: [],
};

beforeEach(() => {
  conPantalla(1440);
  irA("/oportunidades?vista=rendimiento");
  backend.data = METRICS;
  backend.estado = {};
  backend.rangos = [];
});

describe("Resultados · periodo", () => {
  it("sin parámetro pide el histórico: ni `period_from` ni `period_to`", () => {
    pintar();
    expect(backend.rangos.at(-1)).toEqual({ desde: null, hasta: null });
    expect(boton("Histórico")).toHaveAttribute("aria-pressed", "true");
  });

  it("elegir «Este año» lo escribe en la URL sin navegar ni perder la vista", () => {
    const entradas = window.history.length;
    pintar();
    fireEvent.click(boton("Este año"));

    expect(router.replace).not.toHaveBeenCalled();
    expect(router.push).not.toHaveBeenCalled();
    expect(query().get("periodo")).toBe("anio");
    expect(query().get("vista")).toBe("rendimiento");
    expect(window.history.length).toBe(entradas);
    expect(boton("Este año")).toHaveAttribute("aria-pressed", "true");
    expect(backend.rangos.at(-1)?.desde).toMatch(/^\d{4}-01-01T00:00:00\.000Z$/);
  });

  it("volver al histórico quita el parámetro en vez de escribirlo", () => {
    irA("/oportunidades?vista=rendimiento&periodo=anio");
    pintar();
    fireEvent.click(boton("Histórico"));

    expect(query().has("periodo")).toBe(false);
    expect(query().get("vista")).toBe("rendimiento");
    expect(boton("Histórico")).toHaveAttribute("aria-pressed", "true");
    expect(backend.rangos.at(-1)).toEqual({ desde: null, hasta: null });
  });

  it("con `?periodo=12m` la ventana llega al backend", () => {
    irA("/oportunidades?periodo=12m");
    pintar();
    expect(backend.rangos.at(-1)!.desde).toMatch(/^\d{4}-\d{2}-\d{2}T00:00:00\.000Z$/);
    expect(backend.rangos.at(-1)!.hasta).toBeNull();
    expect(boton("12 meses")).toHaveAttribute("aria-pressed", "true");
  });

  it("mientras llega el periodo nuevo sigue el anterior y se dice que está cargando", () => {
    backend.estado = { isPlaceholderData: true };
    const { container } = pintar();
    expect(container.querySelector('[aria-busy="true"]')).toHaveTextContent("Has ganado 2 de 4.");
  });

  it("de un periodo vacío al histórico no anuncia que no hay ninguna mientras llega", () => {
    backend.data = NINGUNA;
    backend.estado = { isPlaceholderData: true };
    pintar();
    expect(screen.queryByText("Todavía no hay oportunidades")).not.toBeInTheDocument();
  });
});

describe("Resultados · contenido", () => {
  it.each([1440, 390])("a %i px dice dónde ha acabado cada oportunidad", (ancho) => {
    conPantalla(ancho);
    pintar();
    const embudo = within(screen.getByRole("list", { name: "Dónde ha acabado cada oportunidad" }));
    const filas = embudo.getAllByRole("listitem").map((fila) => fila.textContent?.replace(/\s+/g, " "));
    expect(filas).toEqual([
      expect.stringContaining("12 Identificadas"),
      expect.stringContaining("4 Sin presentar"),
      expect.stringContaining("2 Retiradas"),
      expect.stringContaining("6 Presentadas"),
      expect.stringContaining("1 Espera resultado"),
      // Las desiertas no las perdiste ante nadie: van aparte.
      expect.stringContaining("2 Perdidas y 1 desierta"),
      expect.stringContaining("2 Ganadas"),
    ]);
    expect(embudo.getByRole("link", { name: /Ganadas/ })).toHaveAttribute("href", "/oportunidades?vista=cartera");
  });

  it.each([1440, 390])("a %i px las dos conversiones dicen su denominador", (ancho) => {
    conPantalla(ancho);
    pintar();
    expect(screen.getByRole("link", { name: /Ganadas.*33 % de las presentadas/ })).toBeInTheDocument();
    expect(screen.getByText(/50 % de las identificadas/)).toBeInTheDocument();
  });

  it("con un periodo, el ponderado dice que no es el de todas y qué deja fuera", () => {
    pintar();
    expect(screen.getByText("salvo 1 sin importe comparable")).toBeInTheDocument();
    backend.data = { ...METRICS, period_from: "2026-01-01T00:00:00Z" };
    pintar();
    expect(
      screen.getByText("solo las identificadas en el periodo, salvo 1 sin importe comparable"),
    ).toBeInTheDocument();
  });

  it("pulsar un brazo cambia los motivos que se ven", () => {
    backend.data = {
      ...METRICS,
      perdidas_por_motivo: [{ motivo: "precio", n: 2, pct: 1 }],
      retiradas_por_motivo: [{ motivo: "plazo", n: 2, pct: 1 }],
    };
    pintar();
    expect(boton(/Perdidas/)).toHaveAttribute("aria-pressed", "true");
    expect(within(screen.getByRole("list", { name: "Por qué pierdes" })).getByText("Precio")).toBeInTheDocument();

    fireEvent.click(boton(/Retiradas/));
    expect(boton(/Retiradas/)).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("list", { name: "Por qué te retiras" })).toBeInTheDocument();

    fireEvent.click(boton("Ver perdidas"));
    expect(screen.getByRole("list", { name: "Por qué pierdes" })).toBeInTheDocument();
  });

  it("sin muestra dice cuántas hay y cuántas hacen falta, no un reparto de dos casos", () => {
    pintar();
    expect(screen.getByText("Los motivos salen a partir de 5 perdidas; hay 2.")).toBeInTheDocument();
    fireEvent.click(boton("Ver retiradas"));
    expect(screen.getByText("Los motivos salen a partir de 5 retiradas; hay 2.")).toBeInTheDocument();
  });

  it("sin ninguna oportunidad no inventa tasas: enseña el vacío", () => {
    backend.data = NINGUNA;
    pintar();
    expect(screen.getByText("Todavía no hay oportunidades")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Abrir el Radar" })).toHaveAttribute("href", "/radar");
    expect(screen.queryByText(/de las identificadas/)).not.toBeInTheDocument();
    expect(screen.queryByText("¿Acierta el Radar?")).not.toBeInTheDocument();
  });

  it("con un periodo elegido, cero no se cuenta como que no hay ninguna", () => {
    irA("/oportunidades?vista=rendimiento&periodo=12m");
    backend.data = NINGUNA;
    pintar();
    expect(screen.getByText("Nada en este periodo.")).toBeInTheDocument();
    expect(screen.queryByText("Todavía no hay oportunidades")).not.toBeInTheDocument();
  });

  it("si falla lo dice, y el periodo sigue a mano", () => {
    const refetch = vi.fn();
    backend.data = undefined;
    backend.estado = { error: new Error("caída"), refetch };
    pintar();
    expect(screen.getByText("No se pudieron cargar los resultados")).toBeInTheDocument();
    expect(boton("Este año")).toBeInTheDocument();
    fireEvent.click(boton("Reintentar"));
    expect(refetch).toHaveBeenCalled();
  });

  it("el reparto por trimestre vive aquí, con los supuestos con los que se ponderó", () => {
    // Es la única pantalla que lo pinta (Dirección enlaza aquí): la ve
    // cualquier miembro, no solo un owner o un admin.
    backend.data = {
      ...METRICS,
      prevision_trimestral: { "2027-Q1": 20000, "2026-Q4": 30000 },
      probabilidades_etapa_usadas: { identified: 10 },
    };
    pintar();
    const trimestres = within(screen.getByRole("list", { name: "Previsión por trimestre" }));
    expect(trimestres.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByText("Cómo se pondera")).toBeInTheDocument();
    expect(screen.getByLabelText("Probabilidad por etapa")).toBeInTheDocument();
    expect(screen.getByText(/1 sin importe comparable no cuentan/)).toBeInTheDocument();
  });

  it("pinta el acierto de la banda que llega al mínimo y el hueco de la que no", () => {
    pintar();
    const casos = within(screen.getByRole("list", { name: "Ganadas de cada banda del Radar" }));
    expect(casos.getByText("3 de 6")).toBeInTheDocument();
    expect(casos.getByText("0 de 2")).toBeInTheDocument();

    const tabla = within(screen.getByRole("table", { name: /Calidad del Radar por banda/, hidden: true }));
    expect(within(tabla.getByRole("row", { name: /Caliente/, hidden: true })).getByText("50 %")).toBeInTheDocument();
    const tibia = within(tabla.getByRole("row", { name: /Tibia/, hidden: true }));
    expect(tibia.getByText("aún no · 2/5")).toBeInTheDocument();
    expect(tibia.queryByText("0 %")).not.toBeInTheDocument();
  });

  it("sin ninguna banda sellada lo dice, en vez de una tabla de ceros", () => {
    backend.data = { ...METRICS, radar_quality: null };
    pintar();
    expect(screen.getByText(/ninguna oportunidad guarda la banda/)).toBeInTheDocument();
    expect(screen.queryByRole("table", { hidden: true })).not.toBeInTheDocument();
  });
});
