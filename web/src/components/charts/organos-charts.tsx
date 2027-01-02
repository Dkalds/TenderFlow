"use client";

import {
  CartesianGrid,
  Cell,
  LabelList,
  ReferenceLine,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { ALTO_MAPA } from "@/components/charts/alturas";
import { CAJA_TOOLTIP } from "@/components/charts/chart-tooltip";
import { HOLGURA_LOG, sinChoques } from "@/components/charts/cuadrantes";
import { etiquetaBurbuja } from "@/components/charts/etiqueta-burbuja";
import { LienzoGrafico } from "@/components/charts/lienzo-grafico";
import { formatCompactCurrency, formatCurrency, formatNumber } from "@/lib/utils";
import { SERIE_PRINCIPAL, SERIE_RESTO } from "@/lib/chart-colors";
import { chartClickField } from "@/lib/chart-interaction";

export interface PuntoMapaOrgano {
  organo: string;
  count: number;
  importe: number;
  /** Nombre corto junto al punto; vacío en los que no destacan. */
  etiqueta: string;
  seguido: boolean;
  seleccionado: boolean;
}

/** Cómo se pinta cada punto. `talla` es su área: 11, 14 y 18 px de diámetro. */
const PINTA = {
  resto: { color: SERIE_RESTO, opacidad: 0.6, talla: 95 },
  seguido: { color: SERIE_PRINCIPAL, opacidad: 1, talla: 154 },
  elegido: { color: "hsl(var(--foreground))", opacidad: 1, talla: 254 },
};
const pintaDe = ({ seguido, seleccionado }: PuntoMapaOrgano) =>
  PINTA[seleccionado ? "elegido" : seguido ? "seguido" : "resto"];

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
 * Cada órgano es un punto: licitaciones en horizontal, importe en vertical y dos líneas en
 * las medianas de los dibujados. Los que sigue el equipo van en primario, por encima del
 * resto, y el elegido, en tinta y por encima de todos.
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
  const enX = dominioLog(puntos.map((p) => p.count));
  const enY = dominioLog(puntos.map((p) => p.importe));
  // Quien más destaca elige antes el sitio de su nombre, y se dibuja el último: en SVG, encima.
  const colocados = sinChoques(
    puntos.map((punto) => ({ ...punto, talla: pintaDe(punto).talla })).toSorted((a, b) => b.talla - a.talla),
    ({ count, importe }) => ({ x: Math.log10(count), y: Math.log10(importe) }),
    { x: [Math.log10(enX[0]), Math.log10(enX[1])], y: [Math.log10(enY[0]), Math.log10(enY[1])] },
  ).reverse();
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
        {/* El área que trae el punto, tal cual: dominio y rango iguales. */}
        <ZAxis
          type="number"
          dataKey="talla"
          domain={[PINTA.resto.talla, PINTA.elegido.talla]}
          range={[PINTA.resto.talla, PINTA.elegido.talla]}
        />
        {medianaCount != null && (
          <ReferenceLine x={medianaCount} strokeDasharray="4 4" className="stroke-muted-foreground" />
        )}
        {medianaImporte != null && (
          <ReferenceLine y={medianaImporte} strokeDasharray="4 4" className="stroke-muted-foreground" />
        )}
        <Tooltip
          cursor={{ strokeDasharray: "3 3" }}
          content={({ payload }) => {
            if (!payload?.[0]) return null;
            const punto = payload[0].payload as PuntoMapaOrgano;
            const debajo = puntos.filter((p) => p.count === punto.count && p.importe === punto.importe).length - 1;
            return (
              <div className={CAJA_TOOLTIP}>
                <p className="max-w-[22rem] font-medium text-pretty">{punto.organo}</p>
                <p className="tf-tnum text-muted-foreground">
                  {formatNumber(punto.count)} {punto.count === 1 ? "licitación" : "licitaciones"},{" "}
                  {formatCurrency(punto.importe)}
                </p>
                {debajo > 0 && (
                  <p className="text-muted-foreground">y {formatNumber(debajo)} más con las mismas cifras</p>
                )}
              </div>
            );
          }}
        />
        <Scatter
          data={colocados}
          shape="circle"
          legendType="none"
          className="cursor-pointer"
          // Al elegir otro punto cambia el orden de dibujo: animado, los puntos se cruzarían.
          isAnimationActive={false}
          onClick={(punto: unknown) => {
            const organo = chartClickField(punto, "organo");
            if (organo) onOrganoClick(organo);
          }}
        >
          <LabelList dataKey="etiqueta" content={etiquetaBurbuja(colocados)} />
          {colocados.map((punto) => (
            <Cell
              key={punto.organo}
              fill={pintaDe(punto).color}
              fillOpacity={pintaDe(punto).opacidad}
              // Un filete del color del papel separa los puntos que se pisan.
              stroke="hsl(var(--card))"
              strokeWidth={1}
            />
          ))}
        </Scatter>
      </ScatterChart>
    </LienzoGrafico>
  );
}
