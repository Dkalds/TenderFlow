"use client";

import * as React from "react";
import { Button } from "@/components/ui/button";
import type { OpcionesDescarte } from "@/hooks/use-radar";
import { formatFechaExpediente } from "@/lib/utils";
import type { RadarConsola } from "../_hooks/use-radar-consola";

type Condicion = NonNullable<OpcionesDescarte["revisar_si"]>;
const CONDICIONES: Record<Condicion, string> = {
  plazo: "Plazo",
  presupuesto: "Presupuesto",
  solvencia: "Solvencia",
  documentos: "Documentos",
  tecnologia: "Tecnología",
  lotes: "Lotes",
  capacidad: "Capacidad de la organización",
};

function DescarteConMotivo({ consola }: { consola: RadarConsola }) {
  const [equipo, setEquipo] = React.useState(false);
  const [motivo, setMotivo] = React.useState("");
  const [condicion, setCondicion] = React.useState<Condicion | null>(null);
  const etiquetaMotivo = equipo ? "Motivo (visible para el equipo)" : "Motivo (privado)";
  const { active, decisiones, dismiss } = consola;
  if (!active || !decisiones || decisiones.ids.includes(active.id_externo)) return null;
  return (
    <details>
      <summary className="text-primary cursor-pointer py-1.5 font-medium">Descartar con motivo</summary>
      <form
        className="grid gap-2 pb-3"
        onSubmit={(event) => {
          event.preventDefault();
          dismiss(active, { equipo, motivo: motivo.trim(), revisar_si: condicion });
        }}
      >
        <p className="text-foreground font-medium wrap-anywhere">{active.titulo ?? active.id_externo}</p>
        {decisiones.puede_decidir_equipo && (
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              aria-label="Descartar para todo el equipo"
              checked={equipo}
              onChange={(event) => setEquipo(event.target.checked)}
            />
            Descartar para todo el equipo
          </label>
        )}
        <label className="grid gap-1">
          {etiquetaMotivo}
          <input
            aria-label={etiquetaMotivo}
            className="border-border bg-card text-campo md:text-tf-body rounded-md border px-2 py-1.5"
            required
            maxLength={500}
            value={motivo}
            onChange={(event) => setMotivo(event.target.value)}
          />
        </label>
        <label className="grid gap-1">
          Aviso en Radar si cambia
          <select
            aria-label="Aviso en Radar si cambia"
            className="border-border bg-card text-campo md:text-tf-body min-w-0 rounded-md border px-2 py-1.5"
            value={condicion ?? ""}
            onChange={(event) => setCondicion((event.target.value || null) as Condicion | null)}
          >
            <option value="">Sin aviso</option>
            {Object.entries(CONDICIONES).map(([clave, texto]) => (
              <option key={clave} value={clave}>
                {texto}
              </option>
            ))}
          </select>
        </label>
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" type="submit" disabled={!motivo.trim()}>
            {equipo ? "Descartar para el equipo" : "Descartar solo para mí"}
          </Button>
          El aviso no restaura la señal.
        </div>
      </form>
    </details>
  );
}

export function RadarDescartes({ consola }: { consola: RadarConsola }) {
  const { active, decisiones, restaurar } = consola;
  if (!decisiones) return null;
  const historial = decisiones.historial ?? [];
  const aviso = historial.find((d) => d.cambio);
  return (
    <div className="border-divider text-tf-meta text-muted-foreground max-h-[45vh] shrink-0 overflow-auto border-b px-3 md:px-3.5">
      <DescarteConMotivo key={active?.id_externo} consola={consola} />
      {historial.length > 0 && (
        <details>
          <summary className="cursor-pointer py-1.5 font-medium">
            Historial de descartes
            {aviso && (
              <span role="status" className="text-warning">
                {" "}
                · Hay cambios por revisar
              </span>
            )}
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
                {d.vigente && (!d.equipo || decisiones.puede_decidir_equipo) && (
                  <Button type="button" variant="outline" size="sm" onClick={() => restaurar(d.id_externo, d.equipo)}>
                    {d.equipo ? "Restaurar para el equipo" : "Restaurar para mí"}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
