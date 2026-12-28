import { ReferenceArea, ReferenceLine } from "recharts";
import { ladosDe, type Cuadrante } from "@/components/charts/cuadrantes";
import { CHART_SERIES } from "@/lib/chart-colors";

const POSICION_ETIQUETA = {
  arribaIzquierda: "insideTopLeft",
  arribaDerecha: "insideTopRight",
  abajoIzquierda: "insideBottomLeft",
  abajoDerecha: "insideBottomRight",
} as const;

/** Las dos medianas y los cuatro cuartos que dejan, con el rótulo de cada uno; el destacado lleva un tinte. */
export function marcasDeCuadrantes(
  medianaX: number,
  medianaY: number,
  rotulos: Record<Cuadrante, string>,
  destacado: Cuadrante,
) {
  return (
    <>
      {(Object.keys(rotulos) as Cuadrante[]).map((cuadrante) => (
        <ReferenceArea
          key={cuadrante}
          {...ladosDe(cuadrante, medianaX, medianaY)}
          fill={CHART_SERIES[0]}
          fillOpacity={cuadrante === destacado ? 0.06 : 0}
          stroke="none"
          label={{
            value: rotulos[cuadrante],
            position: POSICION_ETIQUETA[cuadrante],
            fontSize: 11,
            className: cuadrante === destacado ? "fill-primary" : "fill-muted-foreground",
          }}
        />
      ))}
      <ReferenceLine x={medianaX} strokeDasharray="4 4" className="stroke-muted-foreground" />
      <ReferenceLine y={medianaY} strokeDasharray="4 4" className="stroke-muted-foreground" />
    </>
  );
}
