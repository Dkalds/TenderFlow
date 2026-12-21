import { filasDesglose } from "@/lib/desglose-score";

const ANCHO_BARRA = 3;
const PASO = 4.5;
const ALTO = 14;

/**
 * La puntuación en un golpe de vista: una barra por dimensión, siempre en el
 * mismo orden, tan alta como la parte de sus puntos que consigue. Dos 79 con
 * distinta huella son dos decisiones distintas.
 *
 * Va con `aria-hidden`: el botón que la contiene abre el desglose con nombres y
 * cifras. En SVG y no con `style`, que la CSP no aplica en el HTML del servidor.
 */
export function HuellaScore({
  desglose,
  pesos,
  className,
}: {
  desglose: Record<string, number> | undefined;
  pesos: Record<string, number> | undefined;
  className?: string;
}) {
  const barras = filasDesglose(desglose, pesos).filter((fila) => fila.maximo != null);
  if (barras.length === 0) return null;
  const ancho = barras.length * PASO - (PASO - ANCHO_BARRA);
  return (
    <svg
      data-slot="huella-score"
      aria-hidden="true"
      width={ancho}
      height={ALTO}
      viewBox={`0 0 ${ancho} ${ALTO}`}
      className={className}
    >
      {barras.map(({ dimension, parte }, i) => {
        // Un mínimo de 1 px: una dimensión a cero se ve como cero, no como hueco.
        const alto = Math.max(1, parte * ALTO);
        return (
          <g key={dimension}>
            <rect x={i * PASO} width={ANCHO_BARRA} height={ALTO} rx={1} className="fill-muted-foreground/20" />
            <rect x={i * PASO} y={ALTO - alto} width={ANCHO_BARRA} height={alto} rx={1} fill="currentColor" />
          </g>
        );
      })}
    </svg>
  );
}
