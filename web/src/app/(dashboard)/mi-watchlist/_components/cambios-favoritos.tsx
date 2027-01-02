"use client";

import { type Ref, useState } from "react";
import {
  ArrowRightLeft,
  CalendarClock,
  CircleSlash,
  CircleX,
  Euro,
  FilePlus,
  Trophy,
  type LucideIcon,
} from "lucide-react";
import { PanelTitle, SUPERFICIE_PANEL } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Button } from "@/components/ui/button";
import type { WatchlistItem } from "@/hooks/use-watchlist-items";
import type { Schemas } from "@/lib/api-types";
import { ICONO_ENTIDAD } from "@/lib/iconos";
import { cn, formatDate, formatNumber, formatRelativeTime } from "@/lib/utils";
import { useAccionesResultado } from "../_hooks/use-acciones-resultado";
import { useMarcarVisto } from "../_hooks/use-desde-ultima-visita";

/** Las clases son el `SubtipoAviso` de `services/avisos.py` más `pursuit`, lo que mueve el equipo (`services/novedades.py`). */
const ICONO: Record<string, LucideIcon> = {
  documento_nuevo: FilePlus,
  plazo_ampliado: CalendarClock,
  plazo_acortado: CalendarClock,
  importe_corregido: Euro,
  adjudicado: Trophy,
  pursuit: ICONO_ENTIDAD.oportunidad,
  anulado: CircleX,
  desierto: CircleSlash,
};

const A_LA_VISTA = 6;

/** Un cambio y, si es en algo que has guardado, el favorito. Lo que mueve el equipo puede no serlo. */
export type Cambio = Schemas["Novedad"] & { favorito?: WatchlistItem };

/** Qué ha cambiado en lo que sigues, y qué ha movido tu equipo, desde la última vez que lo diste por visto. */
export function CambiosFavoritos({
  ref,
  cambios,
  desde,
  recortada = false,
  onVisto,
}: {
  /** Adónde lleva «Ver los cambios». */
  ref: Ref<HTMLElement>;
  cambios: readonly Cambio[];
  /** Desde cuándo se cuenta. */
  desde: string;
  /** La última vez fue antes de `desde`: la API no mira más atrás. */
  recortada?: boolean;
  /** Al darlos por vistos, esta sección se va. */
  onVisto: () => void;
}) {
  const marcarVisto = useMarcarVisto();
  const { puede, abrir, abriendo } = useAccionesResultado();
  const [todos, setTodos] = useState(false);
  return (
    <section ref={ref} tabIndex={-1} aria-label="Cambios en lo que sigues" className="scroll-mt-4 rounded-xl">
      <PanelTitle
        as="h2"
        title={cambios.length === 1 ? "1 cambio" : `${formatNumber(cambios.length)} cambios`}
        hint={`Desde el ${formatDate(desde)}${recortada ? ", que es hasta donde se mira" : ""}. Al marcarlos vistos, el Resumen también empieza a contar de nuevo.`}
        actions={
          <>
            {cambios.length > A_LA_VISTA && (
              <Button variant="outline" size="sm" aria-expanded={todos} onClick={() => setTodos((t) => !t)}>
                {todos ? "Ver menos" : `Ver los ${formatNumber(cambios.length)}`}
              </Button>
            )}
            <Button
              variant="outline"
              size="sm"
              disabled={marcarVisto.isPending}
              onClick={() => marcarVisto.mutate(undefined, { onSuccess: onVisto })}
            >
              Marcar todo visto
            </Button>
          </>
        }
      />
      <ul className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {(todos ? cambios : cambios.slice(0, A_LA_VISTA)).map(({ favorito, ...cambio }, i) => {
          const Icono = ICONO[cambio.subtipo] ?? ArrowRightLeft;
          const delEquipo = cambio.subtipo === "pursuit";
          // En lo del equipo el título ya es el de la licitación, y qué hizo va en el detalle.
          const titulo = delEquipo ? cambio.titulo : (favorito?.titulo ?? cambio.licitacion_id ?? "");
          return (
            <li
              // Con el índice: dos documentos subidos a la vez coinciden en todo lo demás.
              key={`${cambio.licitacion_id}-${cambio.subtipo}-${i}`}
              className={cn(SUPERFICIE_PANEL, "flex min-w-0 flex-col items-start p-4")}
            >
              <div className="flex w-full items-center justify-between gap-2">
                <p className="bg-sol text-sol-foreground text-tf-meta inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 font-semibold">
                  <Icono className="size-3.5 flex-none" aria-hidden="true" />
                  {delEquipo ? "Tu equipo" : cambio.titulo}
                </p>
                {cambio.cuando && (
                  <time dateTime={cambio.cuando} className="text-tf-meta text-muted-foreground flex-none">
                    {formatRelativeTime(cambio.cuando)}
                  </time>
                )}
              </div>
              {cambio.licitacion_id ? (
                <EnlaceFicha
                  idExterno={cambio.licitacion_id}
                  className="text-tf-lede mt-3 line-clamp-2 leading-snug hover:underline"
                >
                  <TituloLicitacion titulo={titulo} />
                </EnlaceFicha>
              ) : (
                <p className="text-tf-lede mt-3 line-clamp-2 leading-snug">
                  <TituloLicitacion titulo={titulo} />
                </p>
              )}
              {cambio.detalle && <p className="text-tf-body mt-1 text-pretty">{cambio.detalle}</p>}
              {puede && favorito && !delEquipo && (
                <Button
                  variant="outline"
                  size="sm"
                  className="mt-4"
                  aria-label={`Abrir oportunidad: ${titulo}`}
                  disabled={abriendo}
                  onClick={() => abrir(favorito)}
                >
                  Abrir oportunidad
                </Button>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
