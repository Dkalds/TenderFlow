import type { ReactElement } from "react";
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { CalendarioDowChart, CalendarioMonthlyChart } from "@/components/charts/calendario-charts";
import { CalidadCompletenessChart } from "@/components/charts/calidad-datos-charts";
import { CompetidoresMapaChart, type PuntoMapaCompetidor } from "@/components/charts/competitors-charts";
import { GeografiaBarChart, GeografiaPieChart } from "@/components/charts/geografia-charts";
import {
  OrganosAdjudicatariosChart,
  OrganosEstacionalidadChart,
  OrganosMapaChart,
  type PuntoMapaOrgano,
} from "@/components/charts/organos-charts";
import {
  TecnologiasBarChart,
  TecnologiasDonutChart,
  TecnologiasEvolutionChart,
  TecnologiasGeoBarChart,
} from "@/components/charts/tecnologias-charts";
import { WaterfallChart } from "@/components/charts/waterfall-chart";

const nada = () => {};
type Medianas = [number, number] | [null, null];

function competidor(nombre: string, over: Partial<PuntoMapaCompetidor> = {}): PuntoMapaCompetidor {
  const punto = { nombre, x: 12, y: 75_000, cuota: 8, etiqueta: nombre, seleccionado: false, vigilada: false };
  const empresa = { nombre, count: 12, importe: 900_000, cuota: 8, contratos_por_anio: 3, importe_medio: 75_000 };
  return { ...punto, empresa: { ...empresa, n_organos: 4, pct_top_organo: 40, es_agrupacion: false }, ...over };
}
const COMPETIDORES = [
  competidor("A", { seleccionado: true }),
  competidor("B", { x: 4, y: 20_000, vigilada: true }),
  competidor("C", { x: 6 }),
];
const mapaCompetidores = (lente: "precio" | "clientes", [x, y]: Medianas, puntos = COMPETIDORES) => (
  <CompetidoresMapaChart puntos={puntos} lente={lente} medianaX={x} medianaY={y} onEmpresaClick={nada} />
);

function organo(nombre: string, count: number, importe: number, seleccionado = false): PuntoMapaOrgano {
  return { organo: nombre, count, importe, medio: importe / count, etiqueta: seleccionado ? nombre : "", seleccionado };
}
const ORGANOS = [organo("Servicio Andaluz de Salud", 148, 61_400_000, true), organo("Consorci Sanitari", 2, 0)];
const mapaOrganos = ([x, y]: Medianas) => (
  <OrganosMapaChart puntos={ORGANOS} medianaCount={x} medianaImporte={y} onOrganoClick={nada} />
);

const CCAA = [
  { ccaa: "Madrid", count: 100, importe: 900_000, pct: 40 },
  { ccaa: "Cataluña", count: 80, importe: 700_000, pct: 30 },
];
const TECHS = ["IA", "Cloud"];
const TECNOLOGIAS = TECHS.map((tecnologia) => ({
  tecnologia,
  count: 30,
  importe: 500_000,
  importe_medio: 16_000,
  pct: 40,
  pct_adjudicado: 20,
  _color: "#4f46e5",
}));
const EVOLUCION = [
  { mes: "Ene", IA: 5, Cloud: 3 },
  { mes: "Feb", IA: 8, Cloud: 6 },
];
// Los tres tramos de color: >= 90, >= 70 y el resto.
const COMPLETITUD = [95, 78, 42].map((pct) => ({ columna: `columna ${pct}`, pct }));

const GRAFICOS: Record<string, ReactElement> = {
  "calendario por mes": <CalendarioMonthlyChart data={[{ mes: "2024-01", count: 12, importe: 100_000 }]} />,
  "calendario por día": <CalendarioDowChart data={[{ dia: "Lun", promedio: 4.5 }]} />,
  completitud: <CalidadCompletenessChart data={COMPLETITUD} />,
  "completitud sin datos": <CalidadCompletenessChart data={[]} />,
  "competidores por precio, con su eje logarítmico": mapaCompetidores("precio", [8, 47_500]),
  "competidores por clientes": mapaCompetidores("clientes", [3, 50]),
  "un competidor solo, sin medianas": mapaCompetidores("precio", [null, null], [competidor("A")]),
  "competidores sin puntos": mapaCompetidores("precio", [null, null], []),
  "barras por comunidad": <GeografiaBarChart data={CCAA} />,
  "barras por comunidad que filtran": <GeografiaBarChart data={CCAA} onSelect={nada} />,
  "tarta por comunidad": <GeografiaPieChart data={CCAA} />,
  "tarta por comunidad que filtra": <GeografiaPieChart data={CCAA} onSelect={nada} />,
  "mapa de órganos con medianas y cuadrantes": mapaOrganos([96, 61_400_000]),
  "mapa de órganos sin medianas": mapaOrganos([null, null]),
  adjudicatarios: <OrganosAdjudicatariosChart data={[{ nombre: "Indra", count: 12, importe: 18_200_000 }]} />,
  estacionalidad: <OrganosEstacionalidadChart data={[{ mes_numero: 11, count: 12 }]} height={150} />,
  "evolución por volumen": <TecnologiasEvolutionChart data={EVOLUCION} techs={TECHS} trendMetric="count" />,
  "evolución por importe": <TecnologiasEvolutionChart data={EVOLUCION} techs={TECHS} trendMetric="importe" />,
  "tecnologías por volumen": <TecnologiasBarChart data={TECNOLOGIAS} metrica="count" />,
  "tecnologías por importe": <TecnologiasBarChart data={TECNOLOGIAS} metrica="importe" />,
  "reparto de tecnologías": <TecnologiasDonutChart data={TECNOLOGIAS} />,
  "tecnologías por comunidad": <TecnologiasGeoBarChart data={[{ ccaa: "Madrid", IA: 10, Cloud: 6 }]} techs={TECHS} />,
};

it.each(Object.entries(GRAFICOS))("%s: se pinta sin caer en su frontera de error", (_nombre, grafico) => {
  render(grafico);
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

describe("WaterfallChart", () => {
  it("shows an empty-state message when data is empty", () => {
    render(<WaterfallChart data={[]} aria-label="Variación" />);
    expect(screen.getByRole("status")).toHaveTextContent("No hay meses que comparar");
  });

  it("renders an accessible chart container when data is provided", () => {
    const data = [
      { period: "2023", delta: 100, cumulative: 100 },
      { period: "2024", delta: -30, cumulative: 70 },
    ];
    render(<WaterfallChart data={data} aria-label="Variación" />);
    expect(screen.getByRole("img", { name: "Variación" })).toBeInTheDocument();
  });
});
