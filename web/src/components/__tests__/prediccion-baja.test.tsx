import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { BajasComparables } from "@/components/bajas-comparables";
import { BajaReal, FichaPrecio, IntervaloBaja } from "@/components/prediccion-baja";
import { adjudicacionesDeCohorte } from "@/lib/cohorte-precio";
import { prediccionKeys } from "@/lib/query-keys";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";

vi.mock("@/components/pliego/simulador-puntuacion", () => ({
  SimuladorPuntuacion: () => <h3>Simulador de puntuación del precio</h3>,
}));

/** Sin `prediccion` ni `escenarios`, la respuesta no ha llegado. */
function pintar(pieza: React.ReactElement, { prediccion, escenarios }: { prediccion?: object; escenarios?: object }) {
  const client = crearQueryClientDePrueba();
  if (prediccion) client.setQueryData(["prediccion-baja", "L1"], prediccion);
  if (escenarios) client.setQueryData([...prediccionKeys.escenarios("L1"), null], escenarios);
  return render(pieza, { wrapper: conProveedores(client) });
}

const intervalo = (prediccion?: object) => pintar(<IntervaloBaja licitacionId="L1" />, { prediccion });
const real = (prediccion: object) => pintar(<BajaReal licitacionId="L1" />, { prediccion });
const parecidos = (escenarios: object) => pintar(<BajasComparables licitacionId="L1" />, { escenarios });

function visibles(...textos: (string | RegExp)[]) {
  for (const texto of textos) expect(screen.getByText(texto)).toBeInTheDocument();
}

const MODELO = { p10: 0.02, p50: 0.1, p90: 0.18, model_version: 8, serving: "modelo" };

describe("IntervaloBaja", () => {
  it("sin predicción no pinta nada, y adjudicado tampoco", () => {
    expect(intervalo().container.firstChild).toBeNull();
    expect(intervalo({ ...MODELO, baja_real: 0.2 }).container.firstChild).toBeNull();
  });

  it("da el intervalo en llano y ninguna cifra única si el modelo no mejora a la mediana", () => {
    intervalo({ ...MODELO, prob_sin_baja: 0.35, computed_at: "2027-01-01T03:00:00Z" });
    visibles("Nuestra estimación", "entre el 2% y el 18%", "35%", /^Calculado el/);
    expect(screen.queryByText("Baja esperada")).not.toBeInTheDocument();
    expect(screen.queryByText("10%")).not.toBeInTheDocument();
  });

  it("la cifra vuelve sola cuando la API dice que la mediana es fiable", () => {
    intervalo({ ...MODELO, p50_fiable: true });
    visibles("Baja esperada", "10%", "entre el 2% y el 18%");
  });

  it("un intervalo demasiado ancho se dice, y no se dibuja", () => {
    const { container } = intervalo({ ...MODELO, p90: 0.37 });
    visibles(/Nos sale entre el 2% y el 37%, demasiado ancho para orientar un precio/);
    expect(container.querySelector("svg")).toBeNull();
    expect(screen.queryByText(/Lo normal aquí/)).not.toBeInTheDocument();
  });

  it("con varios lotes, cada uno sigue la misma regla", () => {
    const lote = { lote_id: 11, lote_numero: "1", p10: 0.1, p50: 0.14, p90: 0.2, serving: "modelo" };
    intervalo({
      ...MODELO,
      lotes: [lote, { ...lote, lote_id: 12, lote_numero: "2", p50_fiable: true, p50: 0.15, p90: 0.5 }],
    });
    visibles("Lote 1", "entre el 10% y el 20%", "Lote 2", "15%", /entre el 10% y el 50%, demasiado ancho/);
    expect(screen.queryByText("14%")).not.toBeInTheDocument();
  });
});

describe("BajaReal", () => {
  it("compara con la cifra estimada solo si era de fiar", () => {
    real({ ...MODELO, p50_fiable: true, p50: 0.12, baja_real: 0.18, importe_adjudicado: 82000 });
    visibles("Baja estimada vs. real", "12,0%", "18,0%", "+6,0% vs. estimado");
  });

  it("si no lo era, dice el intervalo que se estimaba", () => {
    real({ ...MODELO, baja_real: 0.18 });
    visibles("Baja real", "18,0%", "Antes de adjudicarse lo estimábamos entre el 2% y el 18%.");
  });

  it("sin estimación previa enseña la real igual", () => {
    real({ baja_real: 0.2, importe_adjudicado: 40000 });
    visibles("Baja real", "20,0%", "Sin estimación del modelo previa a la adjudicación.");
  });
});

const ESCENARIOS = {
  sample_quality: "robusta",
  tender_amount_base: "sin_iva",
  cohort: ["cpv4", "importe"],
  distribution: {
    n: 39,
    p10_discount: 0,
    p25_discount: 0.04,
    p50_discount: 0.11,
    p75_discount: 0.25,
    p90_discount: 0.3,
  },
  comparables: [
    {
      licitacion_id: "H-1",
      titulo: "Soporte de red",
      organo_contratacion: "Ayuntamiento de Getafe",
      lote_numero: "2",
      presupuesto_eur: 80000,
      discount: 0.12,
      fecha_adjudicacion: "2026-11-03",
    },
    { licitacion_id: "H-2", titulo: "Cableado", presupuesto_eur: 60000, discount: 0.05 },
  ],
};

describe("BajasComparables", () => {
  it("dice la horquilla, de cuántas adjudicaciones sale y deja abrirlas", () => {
    parecidos(ESCENARIOS);
    expect(screen.getByText(/La mitad de 39 adjudicaciones parecidas bajó el precio/)).toHaveTextContent(
      "entre el 4% y el 25%",
    );
    visibles(/mismo CPV \(4 dígitos\) · importe parecido/);

    const boton = screen.getByRole("button", { name: "Ver las 2 más recientes" });
    expect(screen.queryByRole("link", { name: "Soporte de red" })).not.toBeInTheDocument();
    fireEvent.click(boton);
    expect(boton).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("link", { name: "Soporte de red" })).toHaveAttribute("href", "/detalle?lic=H-1");
    visibles(/Lote 2 · Ayuntamiento de Getafe/, "12%");
  });

  it("con pocos no da horquilla, y los enseña", () => {
    const pocos = { ...ESCENARIOS.distribution, n: 1 };
    parecidos({ ...ESCENARIOS, sample_quality: "insuficiente", distribution: pocos });
    visibles("Solo hay 1 adjudicación parecida: pocas para dar una horquilla.");
    expect(screen.getByRole("button", { name: "Ver la adjudicación" })).toBeInTheDocument();
  });

  it.each([
    [["cpv4"], "12 adjudicaciones parecidas", "1 adjudicación parecida"],
    [["importe"], "12 adjudicaciones de importe parecido", "1 adjudicación de importe parecido"],
    [["global"], "12 adjudicaciones de todo el mercado", "1 adjudicación de todo el mercado"],
  ])("con %o dice con qué se compara, en plural y en singular", (cohort, varias, una) => {
    expect(adjudicacionesDeCohorte(12, cohort)).toBe(varias);
    expect(adjudicacionesDeCohorte(1, cohort)).toBe(una);
  });

  it.each([
    ["sin_iva", /No consta ninguno adjudicado/],
    ["desconocido", /No consta el presupuesto sin IVA/],
  ])("sin comparables dice por qué (%s)", (tender_amount_base, motivo) => {
    parecidos({ sample_quality: "insuficiente", tender_amount_base });
    visibles("Sin contratos con los que comparar", motivo);
  });

  it.each([
    [0, "sin baja"],
    [0.004, "casi sin baja"],
  ])("si tres de cada cuatro no pasan del %d, no inventa una horquilla de cero a cero", (p75_discount, texto) => {
    const sinBaja = { ...ESCENARIOS.distribution, p25_discount: 0, p50_discount: 0, p75_discount };
    parecidos({ ...ESCENARIOS, distribution: sinBaja });
    visibles(texto);
  });
});

describe("FichaPrecio", () => {
  it("pone delante lo que es un hecho y la estimación al final", () => {
    pintar(<FichaPrecio licitacionId="L1" />, { prediccion: MODELO, escenarios: ESCENARIOS });
    expect(screen.getAllByRole("heading", { level: 3 }).map((titulo) => titulo.textContent)).toEqual([
      "Bajas en contratos parecidos",
      "Simulador de puntuación del precio",
      "Nuestra estimación",
    ]);
  });
});
