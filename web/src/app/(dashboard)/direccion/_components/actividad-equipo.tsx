"use client";

/**
 * F4.5 — Actividad del equipo, en Dirección y en Equipo → Actividad.
 *
 * Equipo lo monta para todos los roles: un miembro no entra en Dirección, y
 * el backend ya le quita los eventos de administración, así que el componente
 * no filtra nada por rol.
 *
 * El feed entero, del más reciente al más antiguo, paginado por el cursor que
 * devuelve el backend y agrupado por día. Cada línea dice qué cambió
 * (`cambios`: etapa, decisión, resultado, motivo), no sólo que algo cambió.
 * La pantalla no cuenta ni agrega eventos (ADR-014): coloca las filas que
 * llegan y dice cuándo no hay más.
 *
 * La persona filtrada vive en `?persona=`, como la vista en `?vista=`: «lo que
 * hizo Ana» es un enlace que se puede pegar. Se escribe sin navegar
 * (`reemplazarQuery`): ningún Server Component lee `persona`.
 */
import * as React from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  Building2,
  Euro,
  FileCheck2,
  Flag,
  FolderPlus,
  Gavel,
  ListChecks,
  MessageCircleQuestion,
  MoveRight,
  PencilLine,
  ScrollText,
  UserRound,
  type LucideIcon,
} from "lucide-react";

import { Panel, PanelEmpty, PanelError } from "@/components/console/panel";
import { iniciales } from "@/components/pursuits/pursuit-presenters";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useOrganizationMembers, type OrganizacionActiva } from "@/hooks/use-organization";
import { agruparPorDia } from "@/lib/agrupar-por-dia";
import type { Schemas } from "@/lib/api-types";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";
import { formatHoraMinuto } from "@/lib/utils";
import { useActividadEquipo } from "../_hooks/use-actividad-equipo";
import { cambiosSinRepetir, etiquetaCambio, pasoDeEvento, tramosSeguidos, verboDeEvento } from "../_lib/actividad";

type ItemActividad = Schemas["ItemActividad"];

const TODOS = "todos";

const ICONO: Record<string, LucideIcon> = {
  outcome: Flag,
  decision: Gavel,
  status: MoveRight,
  "pursuit.created": FolderPlus,
  checklist_evaluated: ListChecks,
  kit_item_marcado: FileCheck2,
  fila_acta_confirmada: Building2,
  "pursuit.costs_updated": Euro,
  obligacion_contrato: ScrollText,
  pregunta_organo: MessageCircleQuestion,
};

/** `?persona=7` → 7; cualquier otra cosa, sin filtro. */
function personaDeUrl(valor: string | null): number | null {
  const id = valor != null ? Number(valor) : Number.NaN;
  return Number.isInteger(id) && id > 0 ? id : null;
}

/** Solo la hora: el día lo dice el encabezado del grupo. */
function Hora({ item }: { item: ItemActividad }) {
  return (
    <time dateTime={item.cuando} className="tf-tnum text-muted-foreground text-tf-meta flex-none">
      {formatHoraMinuto(item.cuando)}
    </time>
  );
}

/** El mismo orden que el verbo: resultado, decisión, etapa y, si no, el tipo del evento. */
function IconoEvento({ item }: { item: ItemActividad }) {
  const campo = (["outcome", "decision", "status"] as const).find((c) =>
    item.cambios?.some((cambio) => cambio.campo === c),
  );
  const Icono = ICONO[campo ?? item.evento] ?? PencilLine;
  return <Icono aria-hidden="true" className="text-muted-foreground mt-0.5 size-4 flex-none" />;
}

function Detalle({ item }: { item: ItemActividad }) {
  const detalle = cambiosSinRepetir(item.cambios ?? []);
  if (detalle.length === 0) return null;
  return (
    <ul className="text-tf-meta text-muted-foreground flex flex-wrap gap-x-3 gap-y-0.5" aria-label="Qué cambió">
      {detalle.map((cambio) => (
        <li key={cambio.campo}>{etiquetaCambio(cambio)}</li>
      ))}
    </ul>
  );
}

/** Lo que una persona hizo seguido en una oportunidad: se nombra una vez y cada paso guarda su hora. */
function FilaActividad({ tramo }: { tramo: ItemActividad[] }) {
  const [primero] = tramo;
  const suelto = tramo.length === 1;
  return (
    <li className="border-divider-subtle flex gap-3 border-b py-3 first:pt-0 last:border-b-0 last:pb-0">
      <span
        aria-hidden="true"
        className="bg-primary-soft text-primary font-display text-tf-meta grid size-8 flex-none place-items-center rounded-full font-semibold"
      >
        {primero.actor ? iniciales(primero.actor) : <UserRound className="size-4" />}
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline justify-between gap-3">
          <p className="text-tf-body min-w-0">
            {/* `actor` es null cuando la cuenta se dio de baja: el ledger es
                inmutable y se dice quién fue sin inventar un nombre. */}
            <span className="font-semibold">{primero.actor ?? "Alguien del equipo"}</span>{" "}
            <span className="text-muted-foreground">
              {suelto ? verboDeEvento(primero.evento, primero.cambios ?? []) : "trabajó en"}
            </span>{" "}
            <Link
              href={`/oportunidades/${primero.pursuit_id}`}
              className="hover:text-primary font-medium hover:underline"
            >
              {primero.titulo ?? primero.licitacion_id}
            </Link>
          </p>
          {suelto ? <Hora item={primero} /> : null}
        </div>
        {suelto ? (
          <Detalle item={primero} />
        ) : (
          <ol className="mt-2 space-y-2" aria-label="Paso a paso">
            {tramo.map((item) => (
              <li key={item.id} className="flex items-start gap-2">
                <IconoEvento item={item} />
                <div className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-3 gap-y-0.5">
                  <p className="text-tf-body first-letter:uppercase">{pasoDeEvento(item.evento, item.cambios ?? [])}</p>
                  <Detalle item={item} />
                </div>
                <Hora item={item} />
              </li>
            ))}
          </ol>
        )}
      </div>
    </li>
  );
}

function FiltroPersona({
  organizationId,
  usuario,
  onChange,
}: {
  organizationId: OrganizacionActiva;
  usuario: number | null;
  onChange: (usuario: number | null) => void;
}) {
  const miembros = useOrganizationMembers(organizationId);
  const activos = (miembros.data ?? []).filter((miembro) => miembro.status === "active");
  if (activos.length <= 1) return null;
  return (
    <Select
      value={usuario != null ? String(usuario) : TODOS}
      onValueChange={(valor) => onChange(valor === TODOS ? null : Number(valor))}
    >
      <SelectTrigger className="text-tf-meta h-8 w-56" aria-label="Filtrar por persona">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={TODOS}>Todo el equipo</SelectItem>
        {activos.map((miembro) => (
          <SelectItem key={miembro.user_id} value={String(miembro.user_id)}>
            {miembro.display_name ?? miembro.email ?? `Usuario #${miembro.user_id}`}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

export function ActividadEquipo({ organizationId }: { organizationId: OrganizacionActiva }) {
  const params = useSearchParams();
  const usuario = personaDeUrl(params.get("persona"));
  const setUsuario = React.useCallback((siguiente: number | null) => {
    const search = queryActual();
    if (siguiente == null) search.delete("persona");
    else search.set("persona", String(siguiente));
    reemplazarQuery(search);
  }, []);

  const feed = useActividadEquipo(organizationId, usuario);

  const items = React.useMemo(() => feed.data?.pages.flatMap((pagina) => pagina.items ?? []) ?? [], [feed.data]);
  // eslint-disable-next-line react-hooks/purity -- «Hoy» y «Ayer» se cuentan desde el día en curso
  const dias = React.useMemo(() => agruparPorDia(items, new Date(), (item) => item.cuando), [items]);

  return (
    <section className="flex flex-col gap-4">
      <div className="flex min-h-8 flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <h2 className="font-display text-tf-title font-semibold">Lo último que ha movido el equipo</h2>
        <FiltroPersona organizationId={organizationId} usuario={usuario} onChange={setUsuario} />
      </div>

      {feed.isPending ? (
        <Skeleton className="h-64 w-full rounded-xl" />
      ) : feed.isError ? (
        <PanelError
          title="No se ha podido cargar la actividad"
          error={feed.error}
          onRetry={() => void feed.refetch()}
        />
      ) : items.length === 0 ? (
        <PanelEmpty
          title="Sin actividad"
          hint={
            usuario != null
              ? "Esta persona todavía no ha movido ninguna oportunidad."
              : "Cuando alguien del equipo abra o actualice una oportunidad, aparecerá aquí."
          }
        />
      ) : (
        <>
          <div className="flex flex-col gap-4">
            {dias.map((dia) => (
              // El día al margen en ancho, para recorrer las fechas de un vistazo.
              <section
                key={dia.clave}
                aria-labelledby={`actividad-${dia.clave}`}
                className="grid grid-cols-1 gap-2 md:grid-cols-[8rem_minmax(0,1fr)] md:gap-4"
              >
                <h3 id={`actividad-${dia.clave}`} className="font-display text-tf-lede font-semibold md:pt-4">
                  {dia.etiqueta}
                </h3>
                <Panel>
                  <ol aria-label={`Actividad del equipo, ${dia.etiqueta.toLowerCase()}`}>
                    {tramosSeguidos(dia.eventos).map((tramo) => (
                      <FilaActividad key={tramo[0].id} tramo={tramo} />
                    ))}
                  </ol>
                </Panel>
              </section>
            ))}
          </div>
          {feed.hasNextPage ? (
            <Button
              variant="outline"
              size="sm"
              className="self-start"
              onClick={() => void feed.fetchNextPage()}
              disabled={feed.isFetchingNextPage}
            >
              {feed.isFetchingNextPage ? "Cargando…" : "Cargar más"}
            </Button>
          ) : (
            <p className="text-muted-foreground text-tf-meta">No hay actividad anterior.</p>
          )}
        </>
      )}
    </section>
  );
}
