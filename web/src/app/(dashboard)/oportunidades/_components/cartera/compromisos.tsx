"use client";

/**
 * A qué obliga el contrato elegido y cómo va cada cosa. Aquí se ve; se registra
 * en la hoja de obligaciones, que pide la fecha y el resultado de la revisión.
 */
import { Check, CircleAlert, X } from "lucide-react";
import { PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { type Obligacion, useObligaciones } from "@/hooks/use-obligaciones";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { fechaCorta } from "@/lib/adjudicacion-prevista";
import { cn } from "@/lib/utils";

type Marcha = "al-dia" | "toca" | "no-cumple" | "sin-revisar";

/** Lo que manda es la última revisión, salvo que ya toque otra. La API da la más reciente primero. */
function comoVa({ revisiones, proxima_revision, revision_sin_registrar }: Obligacion, hoy: string): Marcha {
  if (revision_sin_registrar || (proxima_revision != null && proxima_revision <= hoy)) return "toca";
  const ultima = revisiones?.at(0);
  if (!ultima) return "sin-revisar";
  return ultima.cumple ? "al-dia" : "no-cumple";
}

const MARCHA: Record<Marcha, { texto: string; icono: typeof Check | null; punto: string; tono: string }> = {
  "al-dia": {
    texto: "Al día",
    icono: Check,
    punto: "border-primary bg-primary text-primary-foreground",
    tono: "text-muted-foreground",
  },
  toca: { texto: "Toca revisarla", icono: CircleAlert, punto: "border-warning text-warning", tono: "text-warning" },
  "no-cumple": {
    texto: "No se cumple",
    icono: X,
    punto: "border-destructive text-destructive",
    tono: "text-destructive",
  },
  "sin-revisar": { texto: "Sin revisar", icono: null, punto: "border-input", tono: "text-muted-foreground" },
};

/** El botón que abre la hoja: al cerrarla recoge el foco si se llegó por un enlace. */
export const ID_ABRIR_OBLIGACIONES = "abrir-obligaciones";

export function Compromisos({
  carteraId,
  hoy,
  onAbrir,
}: {
  carteraId: number;
  hoy: string;
  /** Abre la hoja de obligaciones de este contrato. */
  onAbrir: () => void;
}) {
  const { data, isPending, error, refetch } = useObligaciones(carteraId);
  const puedeEscribir = usePuedeEscribir();
  const vigentes = (data?.vigentes ?? []).map((obligacion) => ({ obligacion, marcha: comoVa(obligacion, hoy) }));
  const propuestas = data?.propuestas?.length ?? 0;
  const alDia = vigentes.filter(({ marcha }) => marcha === "al-dia").length;
  return (
    <div>
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="font-display text-tf-lede font-semibold">A qué te comprometiste</h3>
        {vigentes.length ? (
          <p className="tf-tnum text-tf-body text-primary font-semibold whitespace-nowrap">
            {alDia} de {vigentes.length} <span className="sr-only">al día</span>
          </p>
        ) : null}
      </div>

      {error ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar las obligaciones"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : isPending ? (
        <div className="mt-3 space-y-2" role="status" aria-label="Cargando las obligaciones">
          <Skeleton className="h-9 w-full rounded-md" />
          <Skeleton className="h-9 w-full rounded-md" />
        </div>
      ) : (
        <>
          {vigentes.length ? (
            <ul className="divide-divider mt-2 divide-y">
              {vigentes.map(({ obligacion, marcha }) => {
                const { texto, icono: Icono, punto, tono } = MARCHA[marcha];
                const proxima = obligacion.proxima_revision;
                return (
                  <li key={obligacion.clave}>
                    <button
                      type="button"
                      onClick={onAbrir}
                      className="hover:bg-muted -mx-2 flex min-h-11 w-[calc(100%+1rem)] cursor-pointer items-center gap-3 rounded-md px-2 py-2 text-left transition-colors"
                    >
                      <span
                        aria-hidden="true"
                        className={cn("grid size-6 flex-none place-items-center rounded-full border-2", punto)}
                      >
                        {Icono ? <Icono className="size-3.5" /> : null}
                      </span>
                      <span className="text-tf-body min-w-0 flex-1 font-medium wrap-anywhere">{obligacion.titulo}</span>
                      <span className={cn("text-tf-meta flex-none text-right", tono)}>
                        {texto}
                        {proxima && marcha !== "toca" ? (
                          <span className="tf-tnum text-muted-foreground block">Revisar el {fechaCorta(proxima)}</span>
                        ) : null}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="text-tf-body text-muted-foreground mt-2">
              {propuestas || !puedeEscribir
                ? "Nada en seguimiento todavía."
                : "Nada en seguimiento. Apunta lo que exige el contrato."}
            </p>
          )}
          <Button
            id={ID_ABRIR_OBLIGACIONES}
            type="button"
            variant="outline"
            className="mt-3 max-md:h-11 max-sm:w-full"
            onClick={onAbrir}
          >
            {!puedeEscribir
              ? "Ver las obligaciones"
              : propuestas
                ? `Revisar ${propuestas} ${propuestas === 1 ? "propuesta" : "propuestas"} del pliego`
                : vigentes.length
                  ? "Registrar una revisión"
                  : "Añadir obligaciones"}
          </Button>
        </>
      )}
    </div>
  );
}
