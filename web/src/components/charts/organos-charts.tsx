"use client";

import {
  BarChart,
  Bar,
  CartesianGrid,
  Cell,
  LabelList,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { ALTO_MAPA } from "@/components/charts/alturas";
import { CAJA_TOOLTIP } from "@/components/charts/chart-tooltip";
import { HOLGURA_LOG, sinChoques, type Cuadrante } from "@/components/charts/cuadrantes";
import { etiquetaBurbuja } from "@/components/charts/etiqueta-burbuja";
import { LienzoGrafico } from "@/components/charts/lienzo-grafico";
import { marcasDeCuadrantes } from "@/components/charts/marcas-cuadrantes";
import { formatCompactCurrency, formatCurrency, formatNumber } from "@/lib/utils";
import { CHART_SERIES } from "@/lib/chart-colors";
import { chartClickField } from "@/lib/chart-interaction";

/* ── Types ─────────────────────────────────────────────────────── */

export interface PuntoMapaOrgano {
  organo: string;
  count: number;
  importe: number;
  /** Importe medio por licitación: el tamaño del punto. */
  medio: number;
  /** Nombre corto junto al punto; vacío en los que no destacan. */
  etiqueta: string;
  seleccionado: boolean;
}

interface AdjudicatarioEntry {
  nombre: string;
  count: number;
  importe: number;
}

interface EstacionalidadEntry {
  mes_numero: number;
  count: number;
}

const MONTH_LABELS = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"];

/* ── Mapa de compradores ───────────────────────────────────────── */

const CUADRANTES: Record<Cuadrante, string> = {
  arribaDerecha: "Grandes compradores",
  arribaIzquierda: "Pocos contratos, de importe alto",
  abajoDerecha: "Muchos contratos, de importe bajo",
  abajoIzquierda: "Compradores ocasionales",
};

/**
 * Cada órgano es un punto: licitaciones en horizontal, importe en vertical y el
 * importe medio por licitación como tamaño. Las medianas de los órganos
 * dibujados parten el plano en cuatro perfiles de comprador; el cuadrante de
 * arriba a la derecha lleva un tinte porque es el que se busca.
 *
 * Los dos ejes son logarítmicos: unos pocos órganos (ministerios, servicios de
 * salud) suman cien veces más que la mediana, y en lineal dejaban al resto
 * apelotonado contra el origen. Un eje logarítmico no tiene cero, así que los
 * puntos sin licitaciones o sin importe no llegan aquí (los filtra el panel).
 */
export function OrganosMapaChart({
  puntos,
  medianaCount,
  medianaImporte,
  onOrganoClick,
}: {
  puntos: PuntoMapaOrgano[];
  medianaCount: number | null;
  medianaImporte: number | null;
  onOrganoClick: (organo: string) => void;
}) {
  // Una mediana de 0 no tiene sitio en un eje logarítmico.
  const conMedianas = medianaCount != null && medianaImporte != null && medianaCount > 0 && medianaImporte > 0;
  const colocados = sinChoques(puntos, ({ count, importe }) => ({ x: Math.log10(count), y: Math.log10(importe) }));
  return (
    <LienzoGrafico alto={ALTO_MAPA}>
      <ScatterChart accessibilityLayer margin={{ top: 12, right: 28, bottom: 8, left: 8 }}>
        <CartesianGrid />
        {/* `allowDataOverflow` y dominio explícito, no `auto`: con `auto`,
            recharts añade un tick de 0 a un eje logarítmico. */}
        <XAxis
          type="number"
          dataKey="count"
          name="Licitaciones"
          scale="log"
          domain={HOLGURA_LOG}
          allowDataOverflow
          tick={{ fontSize: 11 }}
          tickFormatter={(v: number) => formatNumber(v)}
        />
        <YAxis
          type="number"
          dataKey="importe"
          name="Importe"
          scale="log"
          domain={HOLGURA_LOG}
          allowDataOverflow
          tick={{ fontSize: 11 }}
          tickFormatter={(v: number) => formatCompactCurrency(v)}
          width={72}
        />
        <ZAxis type="number" dataKey="medio" name="Importe medio" range={[60, 480]} />
        {conMedianas && marcasDeCuadrantes(medianaCount, medianaImporte, CUADRANTES, "arribaDerecha")}
        <Tooltip
          cursor={{ strokeDasharray: "3 3" }}
          content={({ payload }) => {
            if (!payload?.[0]) return null;
            const punto = payload[0].payload as PuntoMapaOrgano;
            return (
              <div className={CAJA_TOOLTIP}>
                <p className="max-w-[22rem] font-medium text-pretty">{punto.organo}</p>
                <p className="tf-tnum text-muted-foreground">
                  {formatNumber(punto.count)} licitaciones · {formatCurrency(punto.importe)}
                </p>
                <p className="tf-tnum text-muted-foreground">Importe medio {formatCurrency(punto.medio)}</p>
              </div>
            );
          }}
        />
        <Scatter
          data={colocados}
          shape="circle"
          legendType="none"
          className="cursor-pointer"
          onClick={(punto: unknown) => {
            const organo = chartClickField(punto, "organo");
            if (organo) onOrganoClick(organo);
          }}
        >
          <LabelList dataKey="etiqueta" content={etiquetaBurbuja(colocados)} />
          {puntos.map((punto) => (
            <Cell
              key={punto.organo}
              fill={punto.seleccionado ? "hsl(var(--primary))" : CHART_SERIES[0]}
              fillOpacity={punto.seleccionado ? 1 : 0.75}
              stroke={punto.seleccionado ? "hsl(var(--primary))" : "none"}
              strokeWidth={punto.seleccionado ? 3 : 0}
            />
          ))}
        </Scatter>
      </ScatterChart>
    </LienzoGrafico>
  );
}

/* ── Perfil: top adjudicatarios ────────────────────────────────── */

export function OrganosAdjudicatariosChart({ data }: { data: AdjudicatarioEntry[] }) {
  return (
    <LienzoGrafico alto={280}>
      <BarChart accessibilityLayer data={data.slice(0, 10).reverse()} layout="vertical" margin={{ left: 120 }}>
        <CartesianGrid />
        <XAxis type="number" tick={{ fontSize: 11 }} tickFormatter={(v: number) => formatCompactCurrency(v)} />
        <YAxis
          dataKey="nombre"
          type="category"
          width={120}
          tick={{ fontSize: 11 }}
          tickFormatter={(v: string) => (v.length > 18 ? v.slice(0, 18) + "…" : v)}
        />
        <Tooltip
          formatter={(value) => [formatCurrency(value as number), "Importe"]}
          labelFormatter={(label) => label}
        />
        <Bar dataKey="importe" fill={CHART_SERIES[0]} radius={[0, 4, 4, 0]} />
      </BarChart>
    </LienzoGrafico>
  );
}

/* ── Perfil: estacionalidad mensual ────────────────────────────── */

export function OrganosEstacionalidadChart({ data, height = 200 }: { data: EstacionalidadEntry[]; height?: number }) {
  return (
    <LienzoGrafico alto={height}>
      <BarChart accessibilityLayer data={data}>
        <CartesianGrid />
        <XAxis
          dataKey="mes_numero"
          tick={{ fontSize: 12 }}
          tickFormatter={(m: number) => MONTH_LABELS[m - 1] ?? String(m)}
        />
        <YAxis tick={{ fontSize: 12 }} />
        <Tooltip
          labelFormatter={(m) => MONTH_LABELS[(m as number) - 1] ?? String(m)}
          formatter={(v) => [formatNumber(v as number), "Licitaciones"]}
        />
        <Bar dataKey="count" fill={CHART_SERIES[0]} radius={[4, 4, 0, 0]} />
      </BarChart>
    </LienzoGrafico>
  );
}
