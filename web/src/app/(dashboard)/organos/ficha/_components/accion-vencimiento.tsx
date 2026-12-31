"use client";

import { Button } from "@/components/ui/button";
import { EnlaceIr } from "@/components/console/panel";
import { useAbrirOportunidad } from "@/hooks/use-abrir-oportunidad";
import { useCartera } from "@/hooks/use-cartera";
import { useLicitacionesConPursuit } from "@/hooks/use-pursuits";
import { truncate } from "@/lib/utils";

/**
 * Crear la oportunidad de una renovación, como en Agenda › Renovaciones, o por qué
 * no hace falta: el contrato ya es tuyo o ya tiene oportunidad. Mientras no se sabe
 * no se ofrece; si esas consultas fallan sí, porque el alta es idempotente.
 */
export function AccionVencimiento({
  contrato,
  puedeEscribir,
}: {
  contrato: { licitacion_id: string; titulo?: string | null };
  puedeEscribir: boolean;
}) {
  const id = contrato.licitacion_id;
  // Una sola consulta de cada para toda la lista: la clave es la misma en cada fila.
  const cartera = useCartera();
  const conPursuit = useLicitacionesConPursuit();
  const { abrir, abriendo } = useAbrirOportunidad(id);
  const oportunidad = conPursuit.data?.get(id);

  if (cartera.isPending || conPursuit.isPending) return null;
  if (cartera.data?.some((propio) => propio.licitacion_id === id)) {
    return <span className="text-tf-meta text-muted-foreground">En tu cartera</span>;
  }
  if (oportunidad != null) return <EnlaceIr href={`/oportunidades/${oportunidad}`}>Ver oportunidad</EnlaceIr>;
  if (!puedeEscribir) return null;
  return (
    <Button
      type="button"
      size="sm"
      variant="outline"
      className="diana-tactil"
      aria-label={`Crear oportunidad para la renovación de ${truncate(contrato.titulo ?? id, 60)}`}
      aria-busy={abriendo}
      disabled={abriendo}
      onClick={() => void abrir()}
    >
      Crear oportunidad
    </Button>
  );
}
