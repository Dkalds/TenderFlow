import type { LabelProps } from "recharts";

/**
 * El nombre de una burbuja, en una línea y a su lado. La etiqueta propia de
 * recharts lo parte al ancho del punto y lo apila sobre las vecinas.
 */
export function etiquetaBurbuja(puntos: readonly { etiqueta: string; aLaIzquierda: boolean }[]) {
  return function EtiquetaBurbuja({ index, viewBox }: LabelProps) {
    const punto = index == null ? undefined : puntos[index];
    if (!punto?.etiqueta || !viewBox || !("x" in viewBox)) return null;
    const { x = 0, y = 0, width = 0, height = 0 } = viewBox;
    return (
      <text
        x={punto.aLaIzquierda ? x - 5 : x + width + 5}
        y={y + height / 2}
        textAnchor={punto.aLaIzquierda ? "end" : "start"}
        dominantBaseline="central"
        fontSize={11}
        className="fill-foreground pointer-events-none"
      >
        {punto.etiqueta}
      </text>
    );
  };
}
