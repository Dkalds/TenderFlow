import { usePlotArea, type LabelProps } from "recharts";

interface PuntoEtiquetado {
  etiqueta: string;
  aLaIzquierda: boolean;
  /** El punto abierto: el único que conserva su nombre en un plano estrecho. */
  seleccionado?: boolean;
}

/** Por debajo de este ancho de plano los nombres se pisan y solo queda el del punto abierto. */
const PLANO_ESTRECHO = 400;
/** Ancho medio de una letra a 12 px. */
const ANCHO_LETRA = 6.5;
const SEPARACION = 5;

/** El nombre al lado de su burbuja, sin salirse del plano: si no cabe, se calla. */
function Texto({ punto, desde, hasta, y }: { punto: PuntoEtiquetado; desde: number; hasta: number; y: number }) {
  const plano = usePlotArea();
  const largo = punto.etiqueta.length * ANCHO_LETRA + SEPARACION;
  let aLaIzquierda = punto.aLaIzquierda;
  if (plano) {
    if (plano.width < PLANO_ESTRECHO && !punto.seleccionado) return null;
    const cabeIzquierda = desde - largo >= plano.x;
    const cabeDerecha = hasta + largo <= plano.x + plano.width;
    if (!cabeIzquierda && !cabeDerecha) return null;
    aLaIzquierda = aLaIzquierda ? cabeIzquierda : !cabeDerecha;
  }
  return (
    <text
      x={aLaIzquierda ? desde - SEPARACION : hasta + SEPARACION}
      y={y}
      textAnchor={aLaIzquierda ? "end" : "start"}
      dominantBaseline="central"
      fontSize={12}
      // Halo del color del panel: el nombre se lee aunque caiga sobre otra burbuja.
      stroke="hsl(var(--card))"
      strokeWidth={3}
      paintOrder="stroke"
      className="fill-foreground pointer-events-none"
    >
      {punto.etiqueta}
    </text>
  );
}

/**
 * El nombre de una burbuja, en una línea y a su lado. La etiqueta propia de
 * recharts lo parte al ancho del punto y lo apila sobre las vecinas.
 */
export function etiquetaBurbuja(puntos: readonly PuntoEtiquetado[]) {
  return function EtiquetaBurbuja({ index, viewBox }: LabelProps) {
    const punto = index == null ? undefined : puntos[index];
    if (!punto?.etiqueta || !viewBox || !("x" in viewBox)) return null;
    const { x = 0, y = 0, width = 0, height = 0 } = viewBox;
    return <Texto punto={punto} desde={x} hasta={x + width} y={y + height / 2} />;
  };
}
