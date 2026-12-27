/**
 * Lo que comparten las colas de Ops (solicitudes, duplicados, órganos, errores
 * de la ingesta, reportes): cuántas hay esperando, si la lista de abajo las
 * enseña todas y, en las tres del dato, los botones para decidir.
 */

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatNumber } from "@/lib/utils";

/**
 * Una decisión de sí o no que pide confirmación. `armada` es la que espera el
 * segundo clic: la guarda la tarjeta para que solo haya una en toda la lista,
 * porque con dos un clic distraído ejecuta la que no se miraba.
 */
export function BotonesDecision({
  opciones,
  sujeto,
  armada,
  ocupado,
  onArmar,
  onConfirmar,
}: {
  opciones: ReadonlyArray<{ aceptar: boolean; pedir: string; confirmar: string }>;
  /** Sobre qué se decide, para quien no ve la fila. */
  sujeto: string;
  armada: boolean | null;
  ocupado: boolean;
  onArmar: (aceptar: boolean | null) => void;
  onConfirmar: (aceptar: boolean) => void;
}) {
  const visibles = armada === null ? opciones : opciones.filter((o) => o.aceptar === armada);
  return (
    <div className="flex flex-wrap items-center gap-2">
      {armada !== null && <span className="text-tf-meta text-warning">¿Confirmar?</span>}
      {visibles.map(({ aceptar, pedir, confirmar }) => {
        const pidiendo = armada === aceptar;
        return (
          <Button
            key={pedir}
            size="sm"
            variant={pidiendo ? "destructive" : aceptar ? "outline" : "ghost"}
            disabled={ocupado}
            aria-label={pidiendo ? `Confirmar: ${pedir.toLowerCase()} (${sujeto})` : `${pedir}: ${sujeto}`}
            onClick={() => (pidiendo ? onConfirmar(aceptar) : onArmar(aceptar))}
          >
            {pidiendo ? confirmar : pedir}
          </Button>
        );
      })}
      {armada !== null && (
        <Button size="sm" variant="ghost" onClick={() => onArmar(null)}>
          Cancelar
        </Button>
      )}
    </div>
  );
}

/** «1 pendiente», «12 pendientes», «200+ pendientes». Sin dato no se pinta. */
export function InsigniaPendientes({ n, truncado = false }: { n: number | null | undefined; truncado?: boolean }) {
  if (n == null) return null;
  return (
    <Badge variant={n > 0 ? "warning" : "neutral"} size="sm">
      {formatNumber(n)}
      {truncado ? "+" : ""} {n === 1 && !truncado ? "pendiente" : "pendientes"}
    </Badge>
  );
}

/** Cuando la cola es más larga que la página que se pidió, se dice. */
export function AvisoRecorte({
  mostrados,
  total,
  nota,
}: {
  mostrados: number;
  total: number | null | undefined;
  /** Cómo se llega al resto. */
  nota: string;
}) {
  if (total == null || total <= mostrados) return null;
  return (
    <p className="tf-tnum mt-3 text-tf-meta text-muted-foreground">
      Se enseñan {formatNumber(mostrados)} de {formatNumber(total)}. {nota}
    </p>
  );
}
