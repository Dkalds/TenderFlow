"use client";

import { useSearchParams } from "next/navigation";
import { PeriodoSelector } from "@/components/console/periodo-selector";
import { PERIODO_POR_DEFECTO, periodoDeUrl, type PeriodoClave } from "@/lib/periodo";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";

function cambiarPeriodo(siguiente: PeriodoClave) {
  const search = queryActual();
  // El histórico es el valor por defecto: se quita del enlace en vez de
  // escribirlo, para que la URL canónica de la vista siga siendo la corta.
  if (siguiente === PERIODO_POR_DEFECTO) search.delete("periodo");
  else search.set("periodo", siguiente);
  reemplazarQuery(search);
}

/**
 * El periodo de «Resultados», en la cabecera del espacio: así sigue a mano
 * mientras carga la vista y si falla. Vive en `?periodo=` y se escribe con
 * `replace`, sin pasar por el servidor (`lib/url-superficial.ts`).
 */
export function RendimientoAcciones() {
  const periodo = periodoDeUrl(useSearchParams().get("periodo"));
  return (
    <div data-fila-propia="" className="max-md:[&_button]:h-11">
      <PeriodoSelector periodo={periodo} onChange={cambiarPeriodo} />
    </div>
  );
}
