import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { cleanup, render, screen, fireEvent, within } from "@testing-library/react";
import type { PursuitMetrics } from "@/hooks/use-pursuits";
import type { RangoPeriodo } from "@/lib/periodo";

/**
 * Rendimiento (Oportunidades → Rendimiento; hasta 2026-09-20, «Embudo» de Mi
 * Pipeline).
 *
 * Lo que fija este suite:
 *
 * 1. **El periodo vive en la URL y llega al backend.** El selector escribe
 *    `?periodo=` sin navegar —ni router ni petición RSC— conservando el resto
 *    del ámbito, y la ventana que se le pide a `GET /pursuits/metrics` sale de
 *    ahí. El histórico —el valor por defecto— no ensucia el enlace y viaja sin
 *    `period_from`.
 * 2. **La ventana la declara el payload**, no la elección: se pinta
 *    `period_from`/`period_to` tal como los devolvió el backend, que es lo
 *    único que dice de verdad sobre qué se calculó.
 * 3. **Las dos tasas de conversión salen de cifras del mismo payload** y se
 *    presentan con su denominador al lado.
 * 4. **La calidad del Radar enseña el hueco** por debajo del mínimo que declara
 *    el backend, en vez de un porcentaje sobre dos casos.
 */

// URL de jsdom y el doble de `next/navigation` que la lee como Next: el
// periodo se escribe sin navegar y la vista tiene que enterarse igual.
vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

const backend = vi.hoisted(() => ({
  data: undefined as unknown,
  isPending: false,
  rangos: [] as { desde: string | null; hasta: string | null }[],
}));
vi.mock("../_hooks/use-metricas-periodo", () => ({
  useMetricasPeriodo: (rango: RangoPeriodo) => {
    backend.rangos.push(rango);
    return { data: backend.data, isPending: backend.isPending, error: null, refetch: vi.fn() };
  },
}));

import Vista from "../_components/rendimiento-view";
import { irA, router } from "@/test/navegacion-superficial";

function query(): URLSearchParams {
  return new URLSearchParams(window.location.search);
}

const METRICS: PursuitMetrics = {
  organization_id: 1,
  unidad_de_conteo: "oportunidad",
  pursuits_identified: 10,
  pursuits_submitted: 5,
  pursuits_won: 2,
  pursuits_lost: 3,
  pursuits_desiertas: 2,
  pipeline_plazo_vencido: 0,
  win_rate: 0.4,
  awarded_amount_eur: 250000,
  median_decision_time_hours: 72,
  pipeline_value_eur: 120000,
  pipeline_sin_importe: 1,
  perdidas_n_minimo: 5,
  perdidas_por_motivo: [],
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

beforeEach(() => {
  vi.clearAllMocks();
  irA("/oportunidades?vista=rendimiento");
  backend.data = METRICS;
  backend.isPending = false;
  backend.rangos = [];
});
afterEach(cleanup);

describe("RendimientoView · periodo", () => {
  it("sin parámetro pide el histórico: ni `period_from` ni `period_to`", () => {
    render(<Vista />);

    expect(backend.rangos.at(-1)).toEqual({ desde: null, hasta: null });
    expect(screen.getByRole("button", { name: "Histórico" })).toHaveAttribute("aria-pressed", "true");
    // El selector ya lo dice: no se repite al lado.
    expect(screen.queryByText(/Histórico completo/)).not.toBeInTheDocument();
  });

  it("elegir «Este año» lo escribe en la URL sin navegar ni perder la vista", () => {
    const entradas = window.history.length;
    render(<Vista />);
    fireEvent.click(screen.getByRole("button", { name: "Este año" }));

    expect(router.replace).not.toHaveBeenCalled();
    expect(router.push).not.toHaveBeenCalled();
    expect(query().get("periodo")).toBe("anio");
    expect(query().get("vista")).toBe("rendimiento");
    expect(window.history.length).toBe(entradas);
    // `useSearchParams` ya la ve: el botón queda pulsado y la ventana nueva
    // —desde el 1 de enero— es la que se le pide al backend.
    expect(screen.getByRole("button", { name: "Este año" })).toHaveAttribute("aria-pressed", "true");
    expect(backend.rangos.at(-1)?.desde).toMatch(/^\d{4}-01-01T00:00:00\.000Z$/);
  });

  it("volver al histórico quita el parámetro en vez de escribirlo", () => {
    irA("/oportunidades?vista=rendimiento&periodo=anio");
    render(<Vista />);
    fireEvent.click(screen.getByRole("button", { name: "Histórico" }));

    expect(query().has("periodo")).toBe(false);
    expect(query().get("vista")).toBe("rendimiento");
    expect(screen.getByRole("button", { name: "Histórico" })).toHaveAttribute("aria-pressed", "true");
    expect(backend.rangos.at(-1)).toEqual({ desde: null, hasta: null });
  });

  it("con `?periodo=12m` la ventana llega al backend y el botón queda pulsado", () => {
    irA("/oportunidades?periodo=12m");
    render(<Vista />);

    const rango = backend.rangos.at(-1)!;
    expect(rango.desde).toMatch(/^\d{4}-\d{2}-\d{2}T00:00:00\.000Z$/);
    expect(rango.hasta).toBeNull();
    expect(screen.getByRole("button", { name: "12 meses" })).toHaveAttribute("aria-pressed", "true");
  });

  it("la ventana que se enseña es la que devolvió el backend", () => {
    irA("/oportunidades?periodo=anio");
    backend.data = { ...METRICS, period_from: "2026-01-01T00:00:00Z", period_to: null };
    render(<Vista />);

    expect(screen.getByText("Desde el 1 ene 2026")).toBeInTheDocument();
  });

  it("sin muestra en pérdidas ni en retiradas, una frase y no dos paneles", () => {
    backend.data = {
      ...METRICS,
      perdidas_por_motivo: [],
      retiradas_por_motivo: [],
      perdidas_n_minimo: 5,
    };
    render(<Vista />);

    expect(screen.getByText("Pérdidas y retiradas por motivo")).toBeInTheDocument();
    expect(screen.queryByText("Pérdidas por motivo")).not.toBeInTheDocument();
    expect(screen.getByText(/Cada reparto sale a partir de 5 cierres/)).toBeInTheDocument();
  });
});

describe("RendimientoView · funnel", () => {
  it("añade las dos conversiones con su denominador al lado", () => {
    render(<Vista />);

    expect(screen.getByText("50 % de las identificadas")).toBeInTheDocument();
    expect(screen.getByText("40 % de las presentadas")).toBeInTheDocument();
  });

  it("sin identificadas no inventa tasas: enseña el vacío", () => {
    backend.data = { ...METRICS, pursuits_identified: 0, pursuits_submitted: 0, pursuits_won: 0 };
    render(<Vista />);

    expect(screen.queryByText(/de las identificadas/)).not.toBeInTheDocument();
    expect(screen.getByText("Todavía no hay oportunidades")).toBeInTheDocument();
    // Y sin embudo tampoco hay paneles de detalle que sostener.
    expect(screen.queryByText("Calidad del Radar")).not.toBeInTheDocument();
  });

  it("con un periodo elegido, cero no se cuenta como que no hay ninguna", () => {
    irA("/oportunidades?vista=rendimiento&periodo=12m");
    backend.data = { ...METRICS, pursuits_identified: 0, pursuits_submitted: 0, pursuits_won: 0 };
    render(<Vista />);

    expect(screen.getByText("Ninguna oportunidad en este periodo")).toBeInTheDocument();
    expect(screen.queryByText("Todavía no hay oportunidades")).not.toBeInTheDocument();
  });
});

describe("RendimientoView · previsión", () => {
  it("el reparto por trimestre vive aquí, con los supuestos con los que se ponderó", () => {
    // Es la única pantalla que lo pinta (Dirección enlaza aquí): la ve
    // cualquier miembro, no solo un owner o un admin.
    backend.data = {
      ...METRICS,
      prevision_trimestral: { "2027-Q1": 20000, "2026-Q4": 30000 },
      probabilidades_etapa_usadas: { identified: 10 },
    };
    render(<Vista />);

    expect(screen.getByText("Previsión por trimestre")).toBeInTheDocument();
    expect(screen.getByText("Valor ponderado del pipeline")).toBeInTheDocument();
    expect(screen.getByLabelText("Probabilidad por etapa")).toBeInTheDocument();
    expect(screen.getAllByRole("listitem").length).toBeGreaterThanOrEqual(2);
  });
});

describe("RendimientoView · calidad del Radar", () => {
  it("pinta el acierto de la banda que llega al mínimo y el hueco de la que no", () => {
    render(<Vista />);

    const tabla = screen.getByRole("table", { name: /Calidad del Radar por banda/ });
    const caliente = within(tabla).getByRole("row", { name: /Caliente/ });
    expect(within(caliente).getByText("50 %")).toBeInTheDocument();

    const tibia = within(tabla).getByRole("row", { name: /Tibia/ });
    expect(within(tibia).getByText("aún no · 2/5")).toBeInTheDocument();
    expect(within(tibia).queryByText("0 %")).not.toBeInTheDocument();
  });

  it("sin ninguna banda sellada lo dice, en vez de una tabla de ceros", () => {
    backend.data = { ...METRICS, radar_quality: null };
    render(<Vista />);

    expect(screen.getByText(/ninguna oportunidad guarda la banda/)).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: /Calidad del Radar por banda/ })).not.toBeInTheDocument();
  });
});
