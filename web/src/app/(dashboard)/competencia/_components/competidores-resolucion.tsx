"use client";

/**
 * Aviso de cobertura de la resolución de entidades, junto a las cuotas.
 *
 * Las cuotas, el HHI y el top de esta pantalla reparten lo adjudicado entre
 * empresas. Lo que el maestro no ha resuelto sólo se junta con su empresa si
 * coincide el NIF o el nombre normalizado, así que con poca cobertura una misma
 * empresa puede quedar partida en varias filas. Hasta 2026-09-25 el aviso sólo
 * salía en Empresas, que es donde se arregla, y no aquí, que es donde se nota.
 * Desde 2026-10 la cola es la vista Revisión de este mismo espacio.
 *
 * Sin dato, o con la cobertura por encima del umbral, no pinta nada. Es una
 * advertencia, no un indicador de estado.
 */

import { useSyncExternalStore } from "react";

import { Aviso, EnlaceIr } from "@/components/console/panel";
import { UMBRAL_IMPORTE_RESUELTO, importeResueltoBajoUmbral, useEmpresasStats } from "@/hooks/use-empresas-stats";
import { formatPercent } from "@/lib/utils";

const sinSuscripcion = () => () => {};

export function CompetidoresResolucion() {
  const { data } = useEmpresasStats();
  // La página pide la misma consulta para el contador de su pestaña, y esta
  // vista llega diferida: puede hidratarse con el dato ya en caché, cuando el
  // servidor no pintó nada. En ese primer render tampoco se pinta.
  const hidratado = useSyncExternalStore(sinSuscripcion, () => true, () => false);
  if (!hidratado || !data || !importeResueltoBajoUmbral(data)) return null;

  return (
    <Aviso
      tone="warning"
      role="note"
      title="Cuotas aproximadas"
      action={<EnlaceIr href="/competencia?vista=revision">Revisar coincidencias</EnlaceIr>}
    >
      Solo el {formatPercent(data.pct_importe)} del importe adjudicado está resuelto a una empresa del maestro, y el
      umbral es el {formatPercent(UMBRAL_IMPORTE_RESUELTO, 0)}. Mientras no llegue, una misma empresa puede aparecer
      repartida en varias filas, con menos cuota de la que tiene.
    </Aviso>
  );
}
