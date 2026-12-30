"use client";

import {
  CartesianGrid,
  Cell,
  Label,
  LabelList,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { ALTO_MAPA_COMPETIDORES } from "@/components/charts/alturas";
import { ChartErrorBoundary } from "@/components/charts/chart-error-boundary";
import { CAJA_TOOLTIP } from "@/components/charts/chart-tooltip";
import { HOLGURA_LOG, ladosDe, sinChoques, type Cuadrante } from "@/components/charts/cuadrantes";
import { etiquetaBurbuja } from "@/components/charts/etiqueta-burbuja";
import type { Schemas } from "@/lib/api-types";
import { CHART_SERIES } from "@/lib/chart-colors";
import { cn, formatCompactCurrency, formatCurrency, formatNumber, formatPercent } from "@/lib/utils";

/* ── Mapa de competidores ──────────────────────────────────────── */

export type LenteMapa = "precio" | "clientes";

export interface PuntoMapaCompetidor {
  nombre: string;
  x: number;
  y: number;
  /** Cuota del importe: el tamaño del punto. */
  cuota: number;
  /** Nombre corto junto al punto; vacío en los que no destacan. */
  etiqueta: string;
  seleccionado: boolean;
  vigilada: boolean;
  empresa: Schemas["CompetitorEntry"];
}

/**
 * Qué cruza cada lente y cómo se llama cada cuarto del plano. El cuadrante
 * destacado es el que conviene mirar primero: quien gana contratos grandes
 * bajando mucho el precio, o quien vive de un solo cliente.
 */
const LENTES: Record<
  LenteMapa,
  { ejeX: string; ejeY: string; cuadrantes: Record<Cuadrante, string>; destacado: Cuadrante }
> = {
  precio: {
    ejeX: "Baja media (el eje no empieza en 0)",
    ejeY: "Importe medio (escala logarítmica)",
    cuadrantes: {
      arribaIzquierda: "Contratos grandes, baja contenida",
      arribaDerecha: "Contratos grandes, baja agresiva",
      abajoIzquierda: "Contratos pequeños, baja contenida",
      abajoDerecha: "Contratos pequeños, baja agresiva",
    },
    destacado: "arribaDerecha",
  },
  clientes: {
    ejeX: "Órganos distintos a los que adjudica",
    ejeY: "Peso de su primer cliente",
    cuadrantes: {
      arribaIzquierda: "Pocos clientes y uno manda",
      arribaDerecha: "Muchos clientes y uno manda",
      abajoIzquierda: "Pocos clientes, repartidos",
      abajoDerecha: "Cartera repartida",
    },
    destacado: "arribaIzquierda",
  },
};

const POSICION_ETIQUETA: Record<
  Cuadrante,
  "insideTopLeft" | "insideTopRight" | "insideBottomLeft" | "insideBottomRight"
> = {
  arribaIzquierda: "insideTopLeft",
  arribaDerecha: "insideTopRight",
  abajoIzquierda: "insideBottomLeft",
  abajoDerecha: "insideBottomRight",
};

const CUADRANTES: Cuadrante[] = ["arribaIzquierda", "arribaDerecha", "abajoIzquierda", "abajoDerecha"];

/** Un cliente único es el 100 %: con el techo ahí, el punto salía cortado y encima del rótulo. */
const TECHO_CLIENTES = 112;

/**
 * Lo que mide cada eje. En la baja, el tramo que ocupan las empresas con una
 * quinta parte de aire a cada lado: desde 0 se apelotonaban contra el borde.
 */
function dominios(
  puntos: readonly PuntoMapaCompetidor[],
  lente: LenteMapa,
): { x: [number, number]; y: [number, number] } {
  const xs = puntos.map((punto) => punto.x);
  const ys = puntos.map((punto) => punto.y);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  if (lente === "clientes") return { x: [0, Math.max(maxX, 1)], y: [0, TECHO_CLIENTES] };
  const aire = Math.max((maxX - minX) * 0.2, 1);
  return {
    x: [Math.floor(minX - aire), Math.ceil(maxX + aire)],
    y: [HOLGURA_LOG[0](Math.min(...ys)), HOLGURA_LOG[1](Math.max(...ys))],
  };
}

function TooltipEmpresa({ punto, lente }: { punto: PuntoMapaCompetidor; lente: LenteMapa }) {
  const e = punto.empresa;
  return (
    <div className={CAJA_TOOLTIP}>
      <p className="max-w-[22rem] font-medium text-pretty">{punto.nombre}</p>
      {lente === "precio" ? (
        <p className="tf-tnum text-muted-foreground">
          Baja media {formatPercent(punto.x)} · importe medio {formatCurrency(punto.y)}
        </p>
      ) : (
        <p className="tf-tnum text-muted-foreground">
          {formatNumber(punto.x)} órganos · el primero pesa el {formatPercent(punto.y)}
        </p>
      )}
      <p className="tf-tnum text-muted-foreground">
        Cuota {formatPercent(e.cuota)} · {formatNumber(e.count)} adjudicaciones
      </p>
      {/* Sin dato de ofertantes no hay porcentaje que dar: un «0,0 %» aquí se
          lee como «nunca gana sin competencia», que es lo contrario de «no lo
          sabemos». */}
      <p className="tf-tnum text-muted-foreground">
        Gana sin competencia: {e.pct_monopolio == null ? "sin dato de ofertantes" : formatPercent(e.pct_monopolio)}
      </p>
      {punto.vigilada && <p className="text-foreground font-medium">La vigilas</p>}
    </div>
  );
}

/**
 * Cada empresa es un punto en el plano de la lente, con su cuota como tamaño.
 * Las medianas de los puntos dibujados parten el plano en cuatro perfiles.
 */
export function CompetidoresMapaChart({
  puntos,
  lente,
  medianaX,
  medianaY,
  onEmpresaClick,
}: {
  puntos: PuntoMapaCompetidor[];
  lente: LenteMapa;
  medianaX: number | null;
  medianaY: number | null;
  onEmpresaClick: (nombre: string) => void;
}) {
  const config = LENTES[lente];
  const conMedianas = medianaX != null && medianaY != null;
  const enY = (y: number) => (lente === "precio" ? Math.log10(y) : y);
  const dominio = puntos.length > 0 ? dominios(puntos, lente) : undefined;
  const colocados = sinChoques(
    puntos,
    ({ x, y }) => ({ x, y: enY(y) }),
    dominio && { x: dominio.x, y: [enY(dominio.y[0]), enY(dominio.y[1])] },
  );
  return (
    <ChartErrorBoundary>
      <ResponsiveContainer width="100%" height={ALTO_MAPA_COMPETIDORES}>
        {/* `key`: al cambiar de lente cambian las dos escalas (una es
            logarítmica); el gráfico se monta de nuevo en vez de interpolar
            entre dos planos que no tienen nada que ver. */}
        <ScatterChart key={lente} accessibilityLayer margin={{ top: 12, right: 28, bottom: 26, left: 8 }}>
          <CartesianGrid vertical={false} />
          {lente === "precio" ? (
            <XAxis
              type="number"
              dataKey="x"
              name="Baja media"
              domain={dominio?.x}
              tick={{ fontSize: 11 }}
              tickFormatter={(v: number) => formatPercent(v, 0)}
            >
              <Label value={config.ejeX} position="bottom" offset={6} fontSize={11} className="fill-muted-foreground" />
            </XAxis>
          ) : (
            <XAxis
              type="number"
              dataKey="x"
              name="Órganos"
              domain={[0, "dataMax"]}
              allowDecimals={false}
              tick={{ fontSize: 11 }}
              tickFormatter={(v: number) => formatNumber(v)}
            >
              <Label value={config.ejeX} position="bottom" offset={6} fontSize={11} className="fill-muted-foreground" />
            </XAxis>
          )}
          {lente === "precio" ? (
            <YAxis
              type="number"
              dataKey="y"
              name="Importe medio"
              scale="log"
              domain={HOLGURA_LOG}
              allowDataOverflow
              tick={{ fontSize: 11 }}
              tickFormatter={(v: number) => formatCompactCurrency(v)}
              width={72}
            />
          ) : (
            <YAxis
              type="number"
              dataKey="y"
              name="Peso del primer cliente"
              domain={[0, TECHO_CLIENTES]}
              ticks={[0, 25, 50, 75, 100]}
              tick={{ fontSize: 11 }}
              tickFormatter={(v: number) => formatPercent(v, 0)}
              width={72}
            />
          )}
          <ZAxis type="number" dataKey="cuota" name="Cuota" range={[50, 520]} />
          {conMedianas && (
            <>
              {CUADRANTES.map((cuadrante) => {
                const destacado = cuadrante === config.destacado;
                return (
                  <ReferenceArea
                    key={cuadrante}
                    {...ladosDe(cuadrante, medianaX, medianaY)}
                    fill={CHART_SERIES[0]}
                    fillOpacity={destacado ? 0.1 : 0}
                    stroke="none"
                    label={{
                      value: config.cuadrantes[cuadrante],
                      position: POSICION_ETIQUETA[cuadrante],
                      offset: 10,
                      fontSize: 11,
                      // En móvil los cuatro rótulos se pisan; el que importa va en la leyenda.
                      className: cn(
                        "max-sm:hidden",
                        destacado ? "fill-foreground font-medium" : "fill-muted-foreground",
                      ),
                    }}
                  />
                );
              })}
              <ReferenceLine x={medianaX} strokeDasharray="4 4" className="stroke-muted-foreground" />
              <ReferenceLine y={medianaY} strokeDasharray="4 4" className="stroke-muted-foreground" />
            </>
          )}
          <Tooltip
            cursor={{ strokeDasharray: "3 3" }}
            content={({ payload }) => {
              if (!payload?.[0]) return null;
              return <TooltipEmpresa punto={payload[0].payload as PuntoMapaCompetidor} lente={lente} />;
            }}
          />
          <Scatter
            data={colocados}
            shape="circle"
            legendType="none"
            className="cursor-pointer"
            // Sin animación de entrada: es una medida, no algo que se mueva.
            isAnimationActive={false}
            onClick={(punto: unknown) => {
              const nodo = punto as { nombre?: string; payload?: { nombre?: string } } | undefined;
              const nombre = nodo?.nombre ?? nodo?.payload?.nombre;
              if (nombre) onEmpresaClick(nombre);
            }}
          >
            <LabelList dataKey="etiqueta" content={etiquetaBurbuja(colocados)} />
            {puntos.map((punto) => (
              <Cell
                key={punto.nombre}
                fill={punto.seleccionado ? "hsl(var(--primary))" : CHART_SERIES[0]}
                fillOpacity={punto.seleccionado ? 1 : 0.75}
                stroke={punto.seleccionado ? "hsl(var(--primary))" : punto.vigilada ? "hsl(var(--foreground))" : "none"}
                strokeWidth={punto.seleccionado ? 3 : punto.vigilada ? 2 : 0}
              />
            ))}
          </Scatter>
        </ScatterChart>
      </ResponsiveContainer>
    </ChartErrorBoundary>
  );
}
