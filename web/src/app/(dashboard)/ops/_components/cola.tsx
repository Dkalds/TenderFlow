/**
 * Las dos piezas que comparten las colas de Ops (solicitudes, duplicados,
 * órganos, errores de la ingesta, reportes): cuántas hay esperando y si la
 * lista de abajo las enseña todas.
 */

import { Badge } from "@/components/ui/badge";
import { formatNumber } from "@/lib/utils";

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
