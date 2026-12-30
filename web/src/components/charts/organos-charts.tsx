"use client";

import {
  BarChart,
  Bar,
  CartesianGrid,
  Cell,
  LabelList,
  ReferenceArea,
  ReferenceLine,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { ALTO_MAPA } from "@/components/charts/alturas";
import { BarrasRanking } from "@/components/charts/barras-ranking";
import { CAJA_TOOLTIP } from "@/components/charts/chart-tooltip";
import { HOLGURA_LOG, ladosDe, sinChoques } from "@/components/charts/cuadrantes";
import { etiquetaBurbuja } from "@/components/charts/etiqueta-burbuja";
import { LienzoGrafico } from "@/components/charts/lienzo-grafico";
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

export interface EstacionalidadEntry {
  mes_numero: number;
  /** La media redondeada a un entero: solo se pinta si falta `media`. */
  count: number;
  /** La media sin redondear; una API anterior al campo no la trae. */
  media?: number | null;
}

const MONTH_LABELS = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"];

/* ── Mapa de compradores ───────────────────────────────────────── */

/** Por debajo de 1024 los rótulos pisan burbujas y medianas: el plano se lee por los ejes y las medianas. */
const ETIQUETA_CUADRANTE = {
  fontSize: 12,
  offset: 10,
  className: "fill-muted-foreground max-lg:hidden",
} as const;

const dominioLog = (valores: number[]): [number, number] => [
  HOLGURA_LOG[0](Math.min(...valores)),
  HOLGURA_LOG[1](Math.max(...valores)),
];

/** Marcas redondas (1, 3, 10, 30…): las que elige recharts en logarítmico son 7, 9, 11, 21… */
function marcasLog([min, max]: [number, number]): number[] {
  const marcas: number[] = [];
  // Desde 0 la década no crece nunca: sin esta guarda el bucle no termina.
  if (!(min > 0)) return marcas;
  for (let decada = 10 ** Math.floor(Math.log10(min)); decada <= max; decada *= 10) {
    marcas.push(...[decada, decada * 3].filter((v) => v >= min && v <= max));
  }
  return marcas;
}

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
  const enX = dominioLog(puntos.map((p) => p.count));
  const enY = dominioLog(puntos.map((p) => p.importe));
  const colocados = sinChoques(puntos, ({ count, importe }) => ({ x: Math.log10(count), y: Math.log10(importe) }), {
    x: [Math.log10(enX[0]), Math.log10(enX[1])],
    y: [Math.log10(enY[0]), Math.log10(enY[1])],
  });
  return (
    <LienzoGrafico alto={ALTO_MAPA}>
      <ScatterChart accessibilityLayer margin={{ top: 12, right: 28, bottom: 8, left: 8 }}>
        <CartesianGrid vertical={false} />
        {/* `allowDataOverflow` y dominio explícito, no `auto`: con `auto`,
            recharts añade un tick de 0 a un eje logarítmico. */}
        <XAxis
          type="number"
          dataKey="count"
          name="Licitaciones"
          scale="log"
          domain={enX}
          ticks={marcasLog(enX)}
          allowDataOverflow
          tickFormatter={(v: number) => formatNumber(v)}
        />
        <YAxis
          type="number"
          dataKey="importe"
          name="Importe"
          scale="log"
          domain={enY}
          ticks={marcasLog(enY)}
          allowDataOverflow
          tickFormatter={(v: number) => formatCompactCurrency(v)}
          width={64}
        />
        <ZAxis type="number" dataKey="medio" name="Importe medio" range={[60, 480]} />
        {conMedianas && (
          <>
            <ReferenceArea
              {...ladosDe("arribaDerecha", medianaCount, medianaImporte)}
              fill={CHART_SERIES[0]}
              // La leyenda de `organos-mapa.tsx` lleva este mismo tinte.
              fillOpacity={0.15}
              stroke="none"
              label={{
                value: "Grandes compradores",
                // Los grandes van en diagonal hacia arriba: la esquina de abajo es la que queda libre.
                position: "insideBottomRight",
                ...ETIQUETA_CUADRANTE,
                className: "fill-foreground font-medium max-lg:hidden",
              }}
            />
            <ReferenceArea
              {...ladosDe("arribaIzquierda", medianaCount, medianaImporte)}
              fillOpacity={0}
              stroke="none"
              label={{ value: "Pocos contratos, de importe alto", position: "insideTopLeft", ...ETIQUETA_CUADRANTE }}
            />
            <ReferenceArea
              {...ladosDe("abajoDerecha", medianaCount, medianaImporte)}
              fillOpacity={0}
              stroke="none"
              label={{
                value: "Muchos contratos, de importe bajo",
                position: "insideBottomRight",
                ...ETIQUETA_CUADRANTE,
              }}
            />
            <ReferenceArea
              {...ladosDe("abajoIzquierda", medianaCount, medianaImporte)}
              fillOpacity={0}
              stroke="none"
              label={{ value: "Compradores ocasionales", position: "insideBottomLeft", ...ETIQUETA_CUADRANTE }}
            />
            <ReferenceLine x={medianaCount} strokeDasharray="4 4" className="stroke-muted-foreground" />
            <ReferenceLine y={medianaImporte} strokeDasharray="4 4" className="stroke-muted-foreground" />
          </>
        )}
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
              fill={CHART_SERIES[0]}
              fillOpacity={punto.seleccionado ? 1 : 0.6}
              // Un filete del color del papel separa las burbujas que se pisan.
              stroke={punto.seleccionado ? "hsl(var(--foreground))" : "hsl(var(--card))"}
              strokeWidth={punto.seleccionado ? 2 : 1}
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
    <BarrasRanking
      // La API los ordena por contratos; aquí se comparan por importe.
      data={data.slice(0, 10).sort((a, b) => b.importe - a.importe)}
      categoria="nombre"
      valor="importe"
      serie="Importe"
      formato={formatCompactCurrency}
      detalle={(a) => formatCurrency(a.importe)}
      anchoCategoria={144}
      altoFila={28}
    />
  );
}

/* ── Perfil: estacionalidad mensual ────────────────────────────── */

/** La media de licitaciones de cada mes del año: puede traer un decimal y bajar de 1. */
export function OrganosEstacionalidadChart({ data, height = 200 }: { data: EstacionalidadEntry[]; height?: number }) {
  return (
    <LienzoGrafico alto={height}>
      <BarChart accessibilityLayer data={data} margin={{ top: 8, right: 0, bottom: 0, left: 0 }}>
        <CartesianGrid vertical={false} />
        <XAxis dataKey="mes_numero" tickFormatter={(m: number) => MONTH_LABELS[m - 1] ?? String(m)} />
        <YAxis width={32} tickFormatter={(v: number) => formatNumber(v)} tickCount={4} />
        <Tooltip
          labelFormatter={(m) => MONTH_LABELS[(m as number) - 1] ?? String(m)}
          formatter={(v) => [formatNumber(v as number), "Media de licitaciones"]}
        />
        <Bar
          dataKey={(mes: EstacionalidadEntry) => mes.media ?? mes.count}
          fill={CHART_SERIES[0]}
          maxBarSize={24}
          radius={[4, 4, 0, 0]}
        />
      </BarChart>
    </LienzoGrafico>
  );
}
