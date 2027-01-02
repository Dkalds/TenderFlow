/**
 * Los dibujos mínimos de la consola: la barra de proporción, la del intervalo,
 * la de un reparto, el ala de un gráfico mariposa y la muestra de una leyenda.
 *
 * Son SVG con el ancho en el propio `rect`, sin `style` en línea, y sin
 * transición: es una medida, no algo que se mueva. Salvo `BarraReparto`, son
 * decorativos para el lector de pantalla (`aria-hidden`): la cifra va al lado.
 */

import { cn, formatPercent } from "@/lib/utils";

const acotar = (pct: number) => Math.max(0, Math.min(100, pct));

/** Barra de proporción sobre su carril: cuánto de 100. */
export function BarraPct({
  pct,
  color = "hsl(var(--primary))",
  className,
}: {
  pct: number;
  color?: string;
  className?: string;
}) {
  return (
    <svg
      aria-hidden="true"
      className={cn("h-2 w-full overflow-hidden rounded-full", className)}
      viewBox="0 0 100 10"
      preserveAspectRatio="none"
    >
      <rect width="100" height="10" className="fill-muted" />
      <rect width={acotar(pct)} height="10" fill={color} />
    </svg>
  );
}

/**
 * Un intervalo sobre su carril, con la mediana marcada si merece enseñarse. Todo
 * en puntos de 0 a `tope`: lo que pase del tope se queda en el borde.
 */
export function BarraIntervalo({
  desde,
  hasta,
  mediana,
  tope,
}: {
  desde: number;
  hasta: number;
  mediana?: number;
  tope: number;
}) {
  const escala = (valor: number) => acotar((valor / tope) * 100);
  const inicio = escala(desde);
  return (
    <svg aria-hidden="true" className="block h-3 w-full" viewBox="0 0 100 12" preserveAspectRatio="none">
      <rect y="2" width="100" height="8" className="fill-muted" />
      <rect x={inicio} y="2" width={Math.max(escala(hasta) - inicio, 1.5)} height="8" className="fill-primary-ramp-2" />
      {mediana != null && <rect x={Math.min(escala(mediana), 99)} width="1" height="12" className="fill-primary" />}
    </svg>
  );
}

export interface Tramo {
  clave: string;
  pct: number;
  color: string;
}

/** Un reparto de 100 en una sola barra, con un hueco entre tramos. */
export function BarraTramos({ tramos, className }: { tramos: readonly Tramo[]; className?: string }) {
  return (
    <svg
      aria-hidden="true"
      className={cn("block h-2 w-full overflow-hidden rounded-full", className)}
      viewBox="0 0 100 10"
      preserveAspectRatio="none"
    >
      <rect width="100" height="10" className="fill-muted" />
      {tramos.map((tramo, i) => (
        <rect
          key={tramo.clave}
          x={tramos.slice(0, i).reduce((suma, previo) => suma + previo.pct, 0)}
          width={Math.max(tramo.pct - (i < tramos.length - 1 ? 0.6 : 0), 0)}
          height="10"
          fill={tramo.color}
        />
      ))}
    </svg>
  );
}

/** El reparto de un perfil: barra alta que se anuncia entera; la leyenda va debajo. */
export function BarraReparto({ tramos }: { tramos: { nombre: string; pct: number; color: string }[] }) {
  return (
    <svg
      role="img"
      aria-label={tramos.map((t) => `${t.nombre}: ${formatPercent(t.pct, 0)}`).join(", ")}
      className="h-5 w-full rounded-md"
      viewBox="0 0 100 8"
      preserveAspectRatio="none"
    >
      {tramos.map((t, i) => (
        <rect
          key={t.nombre}
          x={tramos.slice(0, i).reduce((suma, previo) => suma + previo.pct, 0)}
          y="0"
          width={Math.max(0, t.pct - 0.4)}
          height="8"
          fill={t.color}
        />
      ))}
    </svg>
  );
}

/** Un ala de la mariposa: crece desde el centro hacia su lado. */
export function Ala({ pct, lado, color }: { pct: number; lado: "izquierda" | "derecha"; color: string }) {
  const ancho = acotar(pct);
  return (
    <svg aria-hidden="true" className="h-3 w-full" viewBox="0 0 100 10" preserveAspectRatio="none">
      <rect x={lado === "izquierda" ? 100 - ancho : 0} y="0" width={ancho} height="10" fill={color} />
    </svg>
  );
}

/** La muestra de color de una entrada de leyenda. */
export function Muestra({ color, className }: { color: string; className?: string }) {
  return (
    <svg aria-hidden="true" className={cn("h-2.5 w-2.5 flex-none", className)} viewBox="0 0 10 10">
      <rect width="10" height="10" rx="2" fill={color} />
    </svg>
  );
}
