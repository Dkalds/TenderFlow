"use client";

import { Button } from "@/components/ui/button";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { formatFechaExpediente } from "@/lib/utils";
import type { RadarConsola } from "../_hooks/use-radar-consola";
import { CONDICIONES } from "./radar-descarte-motivo";

/**
 * Historial de descartes. Vive en la bandeja «Descartadas», que es donde se
 * viene a buscarlo; un cambio pendiente se marca en su pestaña desde cualquier
 * bandeja (`RadarControles`) y aquí llega ya desplegado.
 */
export function RadarDescartes({ consola }: { consola: RadarConsola }) {
  const { decisiones, restaurar } = consola;
  const puedeEscribir = usePuedeEscribir();
  const historial = decisiones?.historial ?? [];
  const hayCambios = historial.some((d) => d.cambio);
  if (!decisiones || historial.length === 0) return null;
  return (
    <div className="border-divider text-tf-meta text-muted-foreground max-h-[45vh] shrink-0 overflow-auto border-b px-3 md:px-3.5">
      <details open={hayCambios}>
        <summary className="cursor-pointer py-1.5 font-medium">
          Historial de descartes
          {hayCambios && <span className="text-warning"> · Hay cambios por revisar</span>}
        </summary>
        <ul className="divide-divider divide-y">
          {historial.map((d) => (
            <li key={`${d.id_externo}-${d.equipo}-${d.creado}`} className="flex flex-wrap items-center gap-2 py-2">
              <div className="min-w-0 flex-1 basis-48 wrap-anywhere">
                <a
                  className="text-primary font-medium underline"
                  href={`/detalle?lic=${encodeURIComponent(d.id_externo)}`}
                >
                  {d.titulo ?? d.id_externo}
                </a>
                {" · "}
                {d.equipo ? "Equipo" : "Personal"} · {formatFechaExpediente(d.creado)}
                {d.restaurado_at
                  ? ` · Restaurada el ${formatFechaExpediente(d.restaurado_at)}`
                  : d.hasta
                    ? ` · ${d.accion === "posponer" ? "Pospuesta" : "Silenciada"} hasta ${formatFechaExpediente(d.hasta)}`
                    : " · Definitiva"}
                {d.motivo && <p className="text-foreground">{d.motivo}</p>}
                {d.revisar_si && d.vigente && (
                  <p className={d.cambio ? "text-warning font-medium" : undefined}>
                    {CONDICIONES[d.revisar_si]}:{" "}
                    {d.cambio ? "ha cambiado. Revisa la ficha antes de restaurar." : "sin cambios"}
                  </p>
                )}
              </div>
              {puedeEscribir && d.vigente && (!d.equipo || decisiones.puede_decidir_equipo) && (
                <Button type="button" variant="outline" size="sm" onClick={() => restaurar(d.id_externo, d.equipo)}>
                  {d.equipo ? "Restaurar para el equipo" : "Restaurar para mí"}
                </Button>
              )}
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}
