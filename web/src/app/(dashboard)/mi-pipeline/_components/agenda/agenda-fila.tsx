"use client";

/**
 * Un compromiso de la agenda.
 *
 * La fila declara **qué clase de fecha** es la del chip (`metaLinea`): un «3 d»
 * suelto no distingue el plazo de presentación de una licitación, la tarea que
 * alguien se apuntó y la ventana en la que se espera la relicitación de un
 * contrato ya ganado. Tres relojes distintos, y hasta ahora los tres se pintaban
 * igual.
 *
 * **Y qué día es**, debajo del chip: «3 d» dice cuánto falta pero no que cae en
 * domingo, y una agenda sin fechas obligaba a seleccionar la fila para ver la
 * suya en el inspector — que por debajo de `xl` no existe.
 *
 * **Por debajo de `md` deja de ser fila de tabla**: mirar la agenda en el móvil
 * es el otro caso de uso en movilidad, y una lista comprimida en cinco columnas
 * de 384 px obliga a scroll horizontal para llegar a la acción. Los envoltorios
 * se disuelven con `md:contents`, así que fila y ficha son el mismo árbol.
 *
 * `anidada` es la tarea que va justo debajo de su oportunidad: no repite de
 * quién es ni el importe de la licitación, que ya están en la fila de encima.
 *
 * **El aviso** (`avisoDeFila`) va delante de la línea de contexto y en ámbar:
 * «5 d» y, dos puntos más allá y en gris, «Identificada» eran dos datos
 * sueltos; juntos son que el plazo cae esta semana y nadie ha decidido si se
 * va. Es lo único de la línea que no puede perderse al recortarla.
 */

import { filaQueSeCierra } from "@/lib/movimiento";
import { cn, EMPTY, formatCompactCurrency } from "@/lib/utils";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { AgendaAccion, type AccionesFila } from "./agenda-accion";
import {
  type AgendaContador,
  claseChip,
  FORMA_CHIP_PLAZO,
  claseDeIcono,
  etiquetaKind,
  GRID,
  ICONOS,
} from "./agenda-meta";
import { avisoDeFila, fechaDeFila, importeDe, metaLinea, plazoChip, tituloDe } from "./agenda-texto";

export function AgendaFila({
  item,
  activa,
  anidada = false,
  rowPad,
  filtro = null,
  onSeleccionar,
  onLeer,
  acciones,
}: {
  item: PipelineAgendaItem;
  activa: boolean;
  anidada?: boolean;
  rowPad: string;
  /** El contador que filtra la lista; decide qué paso ofrece la fila primero. */
  filtro?: AgendaContador | null;
  onSeleccionar: () => void;
  /** Solo donde no hay inspector que llenar: pulsar la fila va a donde vive el compromiso. */
  onLeer?: () => void;
  acciones: AccionesFila;
}) {
  // La flecha es de la tarea; el plazo del pliego conserva su icono, que es lo
  // que dice que no lo apuntó nadie del equipo.
  const Icono = ICONOS[anidada && item.kind === "tarea" ? "anidada" : claseDeIcono(item)];
  const fecha = fechaDeFila(item);
  const aviso = avisoDeFila(item);
  const importe = importeDe(item);

  return (
    <div
      ref={filaQueSeCierra}
      data-active={activa || undefined}
      className={cn(
        "border-divider-subtle relative flex flex-col gap-2 border-b px-3 py-3 transition-colors",
        "md:grid md:items-center md:py-0",
        GRID,
        rowPad,
        activa ? "bg-primary-selected" : "hover:bg-secondary/60",
      )}
    >
      {/* Seleccionar es un botón EN CAPA, hermano de la acción y no su
          ancestro: con la fila entera `role="button"` y botones dentro era
          `nested-interactive` (el mismo arreglo que la fila del Radar). La
          acción sube con `relative z-10`; un clic en el título sigue cayendo
          en la capa. */}
      <button
        type="button"
        // Nombre explícito y no el texto que la fila contiene: sin él, el nombre
        // accesible era la concatenación de todo lo de dentro —chip, importe y
        // la etiqueta del botón de acción incluidos—, así que un lector de
        // pantalla anunciaba «… 940 mil € Preparar renovación» antes de saber
        // de qué contrato hablaba. Lleva la línea entera aunque la fila vaya
        // anidada: quien no ve la de encima no sabe de quién es.
        aria-label={`${etiquetaKind(item)}: ${tituloDe(item)}. ${aviso ? `${aviso}. ` : ""}${metaLinea(item)}${fecha ? `. ${fecha}` : ""}`}
        onClick={onLeer ?? onSeleccionar}
        // Con `onLeer` el primer clic ya abre: el segundo no puede hacer otra cosa.
        onDoubleClick={onLeer ? undefined : acciones.onAbrir}
        onKeyDown={(event) => {
          // Espacio lo resuelve el click nativo. Intro abre, como en la fila de
          // antes; `preventDefault` evita su click sintético.
          if (event.key !== "Enter") return;
          event.preventDefault();
          (onLeer ?? acciones.onAbrir)();
        }}
        className="focus-visible:ring-primary-line-strong absolute inset-0 cursor-pointer focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset"
      />
      {/* Envoltorios de la ficha: `md:contents` los disuelve
          y sus hijos vuelven a las columnas de la tabla, en
          el mismo orden. Un árbol, dos presentaciones. */}
      <div className="flex min-w-0 items-center gap-2 md:contents">
        <span className="flex w-[72px] flex-none flex-col items-start gap-0.5 md:w-auto">
          <span className={cn(FORMA_CHIP_PLAZO, claseChip(item))}>{plazoChip(item)}</span>
          {fecha && <span className="tf-tnum text-tf-micro text-muted-foreground whitespace-nowrap">{fecha}</span>}
        </span>
        <Icono className="text-muted-foreground h-3.5 w-3.5 flex-none" aria-hidden="true" />
        <div className="min-w-0 flex-1">
          {/* Dos líneas en móvil, una en la tabla: el
              título de un expediente no cabe en 240 px. */}
          {/* El icono va `aria-hidden` porque la clase de compromiso ya está en
              el `aria-label` de la fila: repetirla la anunciaría dos veces. */}
          <p
            className={cn("text-tf-body line-clamp-2 md:line-clamp-1", anidada ? "text-foreground/90" : "font-medium")}
          >
            {/* En una tarea o un plazo del pliego el título no es el del expediente. */}
            {item.kind === "tarea" || item.hito ? (
              tituloDe(item)
            ) : (
              <TituloLicitacion titulo={tituloDe(item)} unaLinea="md" />
            )}
          </p>
          {/* La de un plazo del pliego no se recorta: de qué se ha calculado y
              que es orientativo es lo que dice si uno se puede fiar. */}
          <p className={cn("text-tf-micro text-muted-foreground", !item.hito && "truncate")}>
            {aviso && (
              <>
                <span className="text-warning font-semibold">{aviso}</span>
                {" · "}
              </>
            )}
            {metaLinea(item, { anidada })}
          </p>
        </div>
      </div>

      <div className="border-divider-subtle flex items-center justify-between gap-3 border-t pt-2 md:contents">
        <span className="tf-tnum text-tf-meta text-foreground/85 md:text-right">
          {/* El importe es de la licitación: va una vez, en su fila, y no en
              cada tarea suya (tres tareas no son tres veces 2,3 M €). */}
          {anidada ? null : importe != null ? formatCompactCurrency(importe) : EMPTY}
        </span>
        <span className="relative z-10 flex min-w-0 flex-none justify-end">
          <AgendaAccion item={item} acciones={acciones} activa={activa} filtro={filtro} />
        </span>
      </div>
    </div>
  );
}
