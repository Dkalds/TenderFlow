"use client";

/** «Lo nuevo que es para ti» y «Resumen por correo»: lo que sale de tu perfil. */

import { Aviso, Panel, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { NotificationPreference, NotificationPreferencesResult } from "@/lib/api-types";
import { getErrorMessage } from "@/lib/query-feedback";
import { cn, formatNumber } from "@/lib/utils";
import { useResumenDePrueba } from "../../_hooks/use-avisos-perfil";
import { cambiosDeUmbral, destinoDelResto, umbralDe, type Entrega, type Repaso, type Umbral } from "../../_lib/avisos";
import { Opciones } from "./opciones";

export function LoNuevo({
  prefs,
  repaso,
  onGuardar,
}: {
  prefs: NotificationPreferencesResult;
  repaso: Repaso | undefined;
  onGuardar: (cambios: NotificationPreference[]) => void;
}) {
  const umbral = umbralDe(prefs);
  const cuenta = (n: number | undefined) =>
    n !== undefined && <span className="font-display tf-tnum text-tf-lede font-semibold">{formatNumber(n)}</span>;
  return (
    <Panel>
      <PanelTitle as="h2" title="Lo nuevo que es para ti" />
      <h3 className="text-tf-body font-semibold">Al momento</h3>
      <Opciones<Umbral>
        etiqueta="Al momento"
        valor={umbral}
        onElegir={(elegido) => onGuardar(cambiosDeUmbral(prefs, elegido))}
        opciones={(
          [
            ["calientes", "Solo las calientes", repaso?.calientes],
            ["todas", "Todas", repaso?.total],
            ["ninguna", "Ninguna", repaso && 0],
          ] as const
        ).map(([valor, texto, n]) => ({
          valor,
          texto,
          antes: (
            <span
              aria-hidden="true"
              className={cn(
                "size-4 flex-none rounded-full",
                umbral === valor ? "border-primary border-5" : "border-muted-foreground border-2",
              )}
            />
          ),
          despues: <span className="ml-auto">{cuenta(n)}</span>,
        }))}
        className="mt-2 grid gap-2"
        claseOpcion={(elegida) =>
          cn(
            "min-h-11 gap-3 rounded-md border px-3.5 font-medium",
            elegida ? "border-primary bg-primary-selected" : "border-border hover:bg-primary-hover",
          )
        }
      />
      <p className="text-tf-body text-muted-foreground mt-3 text-pretty">
        {destinoDelResto(umbral, (prefs.entrega?.resumen_dias ?? [1]).length > 0)}
      </p>
    </Panel>
  );
}

const SEMANA = [
  ["L", "Lunes"],
  ["M", "Martes"],
  ["X", "Miércoles"],
  ["J", "Jueves"],
  ["V", "Viernes"],
  ["S", "Sábado"],
  ["D", "Domingo"],
] as const;

const HORAS = [7, 8, 9, 14, 18];

export function Resumen({ entrega, onGuardar }: { entrega: Entrega; onGuardar: (cambios: Partial<Entrega>) => void }) {
  const prueba = useResumenDePrueba();
  const dias = entrega.resumen_dias ?? [];
  const hora = entrega.resumen_hora ?? null;
  const horas = hora === null || HORAS.includes(hora) ? HORAS : [...HORAS, hora].sort((a, b) => a - b);

  return (
    <Panel>
      <PanelTitle as="h2" title="Resumen por correo" />
      <div className="flex flex-wrap items-center gap-3">
        <div role="group" aria-label="Días del resumen" className="flex gap-1">
          {SEMANA.map(([letra, nombre], i) => {
            const dia = i + 1;
            const puesto = dias.includes(dia);
            return (
              <button
                key={nombre}
                type="button"
                aria-label={nombre}
                aria-pressed={puesto}
                onClick={() =>
                  onGuardar({ resumen_dias: puesto ? dias.filter((d) => d !== dia) : [...dias, dia].sort() })
                }
                className={cn(
                  "text-tf-body grid h-10 w-9 cursor-pointer place-items-center rounded-md border font-semibold transition-colors",
                  puesto
                    ? "bg-primary text-primary-foreground hover:bg-primary-solid-hover border-transparent"
                    : "border-border hover:bg-primary-hover",
                )}
              >
                {letra}
              </button>
            );
          })}
        </div>
        <div className="text-tf-body flex items-center gap-2">
          {hora !== null && <span aria-hidden="true">a las</span>}
          <Select
            value={hora === null ? undefined : String(hora)}
            onValueChange={(nueva) => onGuardar({ resumen_hora: Number(nueva) })}
          >
            <SelectTrigger aria-label="Hora del resumen" className="w-auto min-w-24">
              <SelectValue placeholder="Por la mañana" />
            </SelectTrigger>
            <SelectContent>
              {horas.map((h) => (
                <SelectItem key={h} value={String(h)}>
                  {h}:00
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>
      {dias.length === 0 && (
        <p className="text-tf-body text-muted-foreground mt-3 text-pretty">
          Sin días elegidos no hay resumen: lo que esperaría en él se queda en la app.
        </p>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <Button variant="outline" disabled={prueba.isPending} onClick={() => prueba.mutate()}>
          {prueba.isPending ? "Enviando…" : "Enviarme uno de prueba"}
        </Button>
        <span role="status" className="text-tf-body font-medium">
          {prueba.data?.enviado && "Enviado. Mira tu correo."}
        </span>
      </div>
      {(prueba.error || prueba.data?.enviado === false) && (
        <Aviso tone="warning" role="alert" className="mt-3">
          {prueba.error ? getErrorMessage(prueba.error, "accion") : "No ha salido. Prueba otra vez en un rato."}
        </Aviso>
      )}
    </Panel>
  );
}
