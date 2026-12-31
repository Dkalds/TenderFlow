"use client";

/**
 * Cada publicación, por su fecha y su importe.
 *
 * Dos arreglos la hacen legible: el eje **logarítmico** y una muestra repartida
 * por toda la ventana. La ventana va en el título porque sin fechas en el ámbito
 * es el último mes, no el histórico que miden los demás paneles de la vista. El
 * pie declara los dos denominadores: cuántos puntos de cuántas publicaciones, y
 * cuántas quedan fuera por no declarar importe.
 */

import { CartesianGrid, Cell, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from "recharts";

import { LienzoGrafico } from "@/components/charts/lienzo-grafico";
import { Muestra } from "@/components/console/dibujos";
import { Panel, PanelError, PanelTitle } from "@/components/console/panel";
import { abrirFicha } from "@/components/ficha/enlace-ficha";
import { estadoLabel } from "@/lib/estados";
import { formatCompactCurrency, formatCurrency, formatFechaExpediente, formatNumber, truncate } from "@/lib/utils";

import { useDispersion, type PuntoDispersion } from "../_hooks/use-dispersion";
import { CuerpoGrafico } from "./cuerpo-grafico";

const ALTO = 340;

/** El tope de filas del endpoint (`_TIMELINE_LIMIT` en `services/analytics/resumen.py`). */
const MAX_PUNTOS = 1000;

export function TendenciasDispersion() {
  const { puntos, leyenda, muestreado, total, sinImporte, ventana, isLoading, error, refetch } = useDispersion();

  return (
    <Panel className="min-w-0">
      <PanelTitle title="Publicaciones por fecha e importe" hint={`Publicadas ${ventana}, en escala logarítmica`} />
      {error ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar las publicaciones"
          error={error}
          onRetry={refetch}
          height={ALTO}
        />
      ) : (
        <CuerpoGrafico
          alto={ALTO}
          isLoading={isLoading}
          vacio={puntos.length === 0}
          titulo="Sin publicaciones con importe en la ventana"
          hint="Amplía las fechas del ámbito para ver la nube."
        >
          <LienzoGrafico alto={ALTO}>
            <ScatterChart accessibilityLayer margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} />
              <XAxis
                dataKey="x"
                type="number"
                domain={["dataMin", "dataMax"]}
                tickFormatter={(value: number) => formatFechaExpediente(new Date(value))}
                name="Fecha"
              />
              {/* Logarítmico: con el 71 % de los importes por debajo de 1.000 €
                  y máximos de 16 M, la escala lineal dejaba la nube entera
                  aplastada contra el eje. */}
              <YAxis
                dataKey="y"
                type="number"
                scale="log"
                // `dataMin`/`dataMax` y no `auto`: con `auto`, recharts añade
                // un tick de 0 € a un eje logarítmico, donde el cero no
                // existe.
                domain={["dataMin", "dataMax"]}
                allowDataOverflow
                tickFormatter={(value: number) => formatCompactCurrency(value)}
                name="Importe"
                width={64}
              />
              <Tooltip
                content={({ payload }) => {
                  if (!payload?.[0]) return null;
                  const punto = payload[0].payload as PuntoDispersion;
                  return (
                    <div className="border-border bg-popover text-tf-meta rounded-md border p-2 shadow-md">
                      <p className="font-medium">{truncate(punto.titulo, 50)}</p>
                      <p className="tf-tnum">{formatCurrency(punto.y)}</p>
                      <p className="text-muted-foreground">{estadoLabel(punto.estado)}</p>
                    </div>
                  );
                }}
              />
              <Scatter
                data={puntos}
                shape="circle"
                legendType="none"
                className="cursor-pointer"
                onClick={(punto: unknown) => {
                  const nodo = punto as { id?: string; payload?: { id?: string } } | undefined;
                  const id = nodo?.id ?? nodo?.payload?.id;
                  if (id) abrirFicha(id);
                }}
              >
                {puntos.map((punto) => (
                  <Cell key={punto.id} fill={punto.fill} />
                ))}
              </Scatter>
            </ScatterChart>
          </LienzoGrafico>

          <ul className="text-tf-micro text-muted-foreground mt-2 flex flex-wrap items-center gap-x-3 gap-y-1">
            {leyenda.map(([codigo, color]) => (
              <li key={codigo} className="flex items-center gap-1.5">
                <Muestra color={color} />
                {estadoLabel(codigo)}
              </li>
            ))}
          </ul>

          <p className="text-tf-micro text-muted-foreground mt-2">
            {muestreado ? (
              <>
                Muestra de <strong className="font-semibold">{formatNumber(puntos.length)}</strong> de{" "}
                {formatNumber(total)} publicaciones, repartida por toda la ventana {ventana}: se dibujan como mucho{" "}
                {formatNumber(MAX_PUNTOS)} puntos.
              </>
            ) : (
              <>
                Las {formatNumber(total || puntos.length)} publicaciones {ventana}, sin recortar.
              </>
            )}
            {sinImporte > 0
              ? ` ${formatNumber(sinImporte)} no declaran importe y una escala logarítmica no puede dibujarlos.`
              : ""}
          </p>
        </CuerpoGrafico>
      )}
    </Panel>
  );
}
