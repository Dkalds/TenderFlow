"use client";

/**
 * Una familia del checklist Go/No-Go y los requisitos que la componen (S2.3).
 *
 * Todo lo que se pinta aquí viene resuelto de la API: el veredicto, el motivo
 * en castellano, la cita del pliego y el dato de la organización que se usó
 * (`services/go_no_go.py`). Este componente no compara nada ni completa huecos
 * — sólo hay una regla propia, y es defensiva: **un `cumple` sin cita no se
 * pinta como cumplido**. El backend garantiza que no lo emite; si un día
 * llegara, se degrada a «desconocido» diciendo por qué, que es exactamente lo
 * que el módulo de dominio hace con ese caso.
 *
 * La excepción es la misma que admite el backend (v148): un requisito con
 * `fuente: "placsp"` o `"pscp"` sale de la publicación oficial, no del pliego, y su
 * respaldo es esa publicación. No lleva cita y no se degrada; la familia lo
 * dice con su etiqueta de procedencia.
 */

import { CitasPliego } from "./citas-pliego";
import { EnlaceIr } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import type { ChecklistFamiliaResultado, ChecklistItem, ChecklistVeredicto } from "@/hooks/use-pursuit-checklist";
import type { DocumentoSummary } from "@/lib/api-types";

const VEREDICTO_BADGE: Record<ChecklistVeredicto, { label: string; variant: "success" | "destructive" | "neutral" }> = {
  cumple: { label: "Cumple", variant: "success" },
  no_cumple: { label: "No cumple", variant: "destructive" },
  desconocido: { label: "Desconocido", variant: "neutral" },
};

const SIN_CITA =
  "Llegó marcado como cumplido pero sin ninguna cita del pliego que lo respalde, " +
  "así que no se presenta como cumplido.";

/** Donde se completa la capacidad: su panel en la pestaña «Organización» de `/equipo`. */
const COMPLETAR_CAPACIDAD = "/equipo?tab=organizacion#capacidad";

/** La plataforma de la publicación oficial de la que sale, o `null` si sale del pliego. */
function plataforma(fuente: ChecklistItem["fuente"]): string | null {
  return fuente === "placsp" || fuente === "pscp" ? fuente.toUpperCase() : null;
}

/** El veredicto que se puede defender con lo que trae el propio ítem. */
export function veredictoDeItem(item: ChecklistItem): ChecklistVeredicto {
  const sinRespaldo = plataforma(item.fuente) == null && (item.evidencia ?? []).length === 0;
  if (item.veredicto === "cumple" && sinRespaldo) return "desconocido";
  return item.veredicto;
}

/** Por qué ese veredicto: el motivo de la API o, si se degradó, que le falta la cita. */
export function motivoDeItem(item: ChecklistItem): string {
  return veredictoDeItem(item) !== item.veredicto ? SIN_CITA : item.motivo;
}

/**
 * Sin dato de la organización no se puede contrastar: lo que falta está de
 * nuestro lado de la mesa, y el sitio de rellenarlo es el perfil de capacidad.
 */
export function faltaDatoPropio(item: ChecklistItem): boolean {
  return veredictoDeItem(item) === "desconocido" && !item.dato_organizacion;
}

/**
 * El peor veredicto de la familia, con la misma degradación aplicada.
 *
 * No es una agregación nueva: el backend ya manda `familia.veredicto` y es el
 * que se usa. Sólo se baja a «desconocido» cuando alguno de sus ítems se ha
 * degradado, para que la cabecera no diga «Cumple» encima de un requisito que
 * el detalle presenta como no verificado.
 */
function veredictoDeFamilia(familia: ChecklistFamiliaResultado): ChecklistVeredicto {
  const items = familia.items ?? [];
  if (familia.veredicto === "cumple" && items.some((item) => veredictoDeItem(item) !== "cumple")) {
    return "desconocido";
  }
  return familia.veredicto;
}

function VeredictoBadge({ veredicto }: { veredicto: ChecklistVeredicto }) {
  const badge = VEREDICTO_BADGE[veredicto];
  return (
    <Badge variant={badge.variant} className="flex-none">
      {badge.label}
    </Badge>
  );
}

function ChecklistItemRow({ item, docsById }: { item: ChecklistItem; docsById: Map<number, DocumentoSummary> }) {
  const veredicto = veredictoDeItem(item);
  const evidencia = item.evidencia ?? [];

  return (
    <li className="border-divider bg-background rounded-md border p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="text-tf-body min-w-0 leading-snug font-medium">{item.requisito}</p>
        <VeredictoBadge veredicto={veredicto} />
      </div>

      <p className="text-tf-meta text-muted-foreground mt-1.5 leading-relaxed">{motivoDeItem(item)}</p>

      <p className="text-tf-meta mt-1.5 leading-relaxed">
        <span className="text-muted-foreground">Dato de la organización: </span>
        {item.dato_organizacion ? (
          <span className="font-medium">{item.dato_organizacion}</span>
        ) : (
          <span className="text-muted-foreground">sin declarar</span>
        )}
      </p>

      {evidencia.length > 0 ? (
        <CitasPliego
          citas={evidencia}
          docsById={docsById}
          rotulo={`${evidencia.length} cita${evidencia.length === 1 ? "" : "s"} del pliego`}
          className="text-tf-meta mt-2"
        />
      ) : plataforma(item.fuente) ? (
        <p className="text-tf-meta text-muted-foreground mt-2 leading-relaxed">
          Requisito de la publicación oficial en {plataforma(item.fuente)}: no sale del pliego, así que no lleva cita de
          página.
        </p>
      ) : (
        <p className="text-tf-meta text-muted-foreground mt-2 leading-relaxed">
          Sin cita del pliego para este requisito.
        </p>
      )}
    </li>
  );
}

export function ChecklistFamilia({
  familia,
  docsById,
  abierta = true,
}: {
  familia: ChecklistFamiliaResultado;
  docsById: Map<number, DocumentoSummary>;
  /** Plegada de entrada cuando el panel ya resume el porqué (la ficha). */
  abierta?: boolean;
}) {
  const items = familia.items ?? [];
  const veredicto = veredictoDeFamilia(familia);

  return (
    // Abierta por defecto: lo que hay que ver es *por qué* una familia dice lo
    // que dice, y esconderlo tras un clic convierte el panel en cuatro
    // etiquetas de colores. `abierta` no cambia entre renders, así que React
    // no vuelve a tocar el atributo y plegarla a mano se respeta. Las citas
    // del pliego sí van plegadas, como en la pestaña Pliego.
    <details open={abierta} className="border-divider bg-card rounded-xl border px-3 py-2.5">
      <summary className="flex cursor-pointer flex-wrap items-center gap-2">
        <span className="text-tf-body min-w-0 flex-1 font-semibold">{familia.etiqueta}</span>
        {plataforma(familia.fuente) && (
          <Badge variant="info" size="sm" className="flex-none">
            Publicación oficial ({plataforma(familia.fuente)})
          </Badge>
        )}
        <span className="tf-tnum text-tf-micro text-muted-foreground flex-none">
          {items.length} requisito{items.length === 1 ? "" : "s"}
        </span>
        <VeredictoBadge veredicto={veredicto} />
      </summary>
      <ul className="mt-2.5 space-y-2">
        {items.map((item, index) => (
          <ChecklistItemRow key={`${item.requisito}-${index}`} item={item} docsById={docsById} />
        ))}
      </ul>
      {/* Uno por familia: repetido en cada requisito eran ocho enlaces iguales seguidos. */}
      {items.some(faltaDatoPropio) && (
        <EnlaceIr href={COMPLETAR_CAPACIDAD} className="mt-2.5">
          Completar la capacidad de tu organización (Equipo › Organización)
        </EnlaceIr>
      )}
    </details>
  );
}
