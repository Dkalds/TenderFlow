"use client";

/**
 * **Una** acción primaria por clase de compromiso.
 *
 * La agenda anterior ofrecía «Abrir» o «Seguir» y ya está: para un contrato cuyo
 * nuevo concurso se acerca, abrir la oportunidad ganada no es lo que toca hacer
 * — lo que toca es preparar la renovación. Cada `kind` tiene un siguiente paso
 * distinto y aquí es donde se decide cuál.
 *
 * La oportunidad ofrece **lo primero que le falta**, en el orden en que el
 * trabajo lo pide: **cerrarla** si ya no admite oferta (y ahí sí van dos
 * botones: el que la retira y el que lleva a la ficha, por si sí hubo oferta y
 * lo que falta es registrarla), **registrar el resultado** si está presentada y
 * la licitación ya se resolvió, **decidir** el GO/NO-GO si nadie lo ha hecho,
 * **apuntar su próxima acción** si no tiene ninguna, y abrir la ficha en el
 * resto. Qué le falta lo dice la API (`banda`, `cuenta_en`,
 * `expediente_cerrado`), no esta pantalla.
 *
 * Decidir va antes que apuntar la acción porque es lo que desbloquea lo demás:
 * de catorce oportunidades creadas, dos llegaron a tener decisión. La excepción
 * es el filtro «Sin próxima acción»: quien lo ha pulsado ha dicho qué viene a
 * hacer, y ahí la fila ofrece apuntarla.
 *
 * El contrato sin fecha de fin ofrece **ponerla**: sin ella no se estima su nuevo
 * concurso, y «Ver contrato» no lo arregla.
 *
 * El tinte dice **cuál toca**, no que el botón exista: solo lo llevan la fila
 * seleccionada, lo vencido y lo de hoy. Con uno por fila, ninguno destacaba.
 *
 * El diálogo de «Preparar renovación» se **importa** del espacio de
 * Oportunidades en vez de duplicarse: es el mismo flujo (`POST
 * /pursuits/cartera/{id}/renovacion`, idempotente) y dos copias
 * divergirían en la primera corrección.
 */

import type { MouseEvent } from "react";
import { ArrowRight, X } from "lucide-react";
import { Button, type ButtonProps } from "@/components/ui/button";
import { PrepararRenovacion } from "@/app/(dashboard)/oportunidades/_components/preparar-renovacion";
import { type Decision, DecidirGoNoGo } from "@/components/pursuits/decidir-go-no-go";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { type AgendaContador, bandaDe, claseDeIcono, esRevisionDeContrato } from "./agenda-meta";
import { tituloDe } from "./agenda-texto";
import { type AccionApuntada, ApuntarAccion } from "./apuntar-accion";
import { FechaFinContrato } from "./fecha-fin-contrato";

export interface AccionesFila {
  /** Falso con el rol de solo lectura: a la fila le queda abrirse. */
  editable: boolean;
  onAbrir: () => void;
  onSeguir: () => void;
  onDescartar: () => void;
  onCompletar: () => void;
  /** Abre la página del pliego donde está el plazo. */
  onVerCita: () => void;
  onEditarAccion: () => void;
  onVerRenovacion: (pursuitId: number) => void;
  /** Pide confirmación para retirar la oportunidad, con su causa. */
  onRetirar: () => void;
  onApuntarAccion: (accion: AccionApuntada, alGuardar: () => void) => void;
  apuntando: boolean;
  onDecidir: (decision: Decision, alGuardar: () => void) => void;
  decidiendo: boolean;
  onFijarFechaFin: (fecha: string, alGuardar: () => void) => void;
  guardandoFechaFin: boolean;
}

export function AgendaAccion({
  item,
  acciones,
  activa = false,
  filtro = null,
  enFicha,
}: {
  item: PipelineAgendaItem;
  acciones: AccionesFila;
  /** La fila está seleccionada: su paso es el que lleva el tinte. */
  activa?: boolean;
  /** El contador que filtra la lista: dice qué ha venido a hacer quien mira. */
  filtro?: AgendaContador | null;
  /** En la vista por días: el aspecto lo elige ella, y su título ya enlaza a la oportunidad. */
  enFicha?: ButtonProps["variant"];
}) {
  const banda = bandaDe(item);
  const variante = enFicha ?? (activa || banda === "vencida" || banda === "hoy" ? "tinted" : "quiet");

  const detener = (fn: () => void) => (event: MouseEvent) => {
    event.stopPropagation();
    fn();
  };

  const paso = (etiqueta: string, fn: () => void) => (
    <Button type="button" variant={variante} size="sm" onClick={detener(fn)} className="truncate">
      {etiqueta}
    </Button>
  );

  /**
   * Con una acción propia delante, la ficha queda a un botón de icono: con el
   * inspector al lado, la fila solo se abre con doble clic o ⏎, y eso no se ve.
   * En móvil sobra: allí la abre pulsar la fila.
   */
  const abrirConIcono = (nombre: string) =>
    enFicha ? null : (
      <Button
        type="button"
        variant="ghost"
        size="icon-sm"
        // Con el título: el mismo icono se repite en cada fila.
        aria-label={`${nombre}: ${tituloDe(item)}`}
        onClick={detener(acciones.onAbrir)}
        className="text-muted-foreground flex-none max-md:hidden"
      >
        <ArrowRight aria-hidden="true" />
      </Button>
    );

  // Los plazos del pliego y las renovaciones ya preparadas no escriben nada: siguen abajo.
  if (!acciones.editable && item.kind !== "hito" && item.renovacion_pursuit_id == null) {
    return paso(
      item.kind === "contrato" || esRevisionDeContrato(item) ? "Ver contrato" : "Abrir ficha",
      acciones.onAbrir,
    );
  }

  if (item.kind === "pursuit") {
    const abrirFicha = abrirConIcono("Abrir ficha");
    if (banda === "plazo_pasado") {
      return (
        // 8 px entre los dos: uno cierra la oportunidad y el otro solo la abre.
        <span className="flex items-center gap-2">
          {paso("No nos presentamos", acciones.onRetirar)}
          {abrirFicha}
        </span>
      );
    }
    if (banda === "en_resolucion" && item.expediente_cerrado) {
      // La licitación ya se resolvió: lo pendiente es decir cómo quedó. El
      // cierre (ganada o perdida, con su motivo) vive en la ficha, que además
      // propone el resultado cruzando los NIF de los adjudicatarios.
      return paso("Registrar resultado", acciones.onAbrir);
    }
    const cuenta = item.cuenta_en ?? [];
    const sinPaso = cuenta.includes("sin_paso");
    if (cuenta.includes("go_no_go") && !(filtro === "sin_paso" && sinPaso)) {
      return (
        <span className="flex items-center gap-2">
          <DecidirGoNoGo guardando={acciones.decidiendo} onGuardar={acciones.onDecidir} variant={variante} />
          {abrirFicha}
        </span>
      );
    }
    if (sinPaso) {
      return (
        <span className="flex items-center gap-2">
          <ApuntarAccion variant={variante} guardando={acciones.apuntando} onGuardar={acciones.onApuntarAccion} />
          {abrirFicha}
        </span>
      );
    }
    return paso("Abrir ficha", acciones.onAbrir);
  }

  // Cerrarla aquí dejaría el contrato sin saber si cumplió.
  if (esRevisionDeContrato(item)) return paso("Registrar revisión", acciones.onAbrir);

  if (item.kind === "tarea") {
    // Sin `tarea_id` la fila es la `next_action` manual del pursuit: no hay
    // tarea que cerrar, así que la acción es editarla donde se escribió.
    return item.tarea_id == null
      ? paso("Editar acción", acciones.onEditarAccion)
      : paso("Completar", acciones.onCompletar);
  }

  if (item.kind === "hito") {
    // El plazo lo leyó una máquina: lo primero es poder ir a comprobarlo.
    return item.hito?.cita ? (
      <span className="flex items-center gap-2">
        {paso("Ver en el pliego", acciones.onVerCita)}
        {abrirConIcono("Abrir ficha")}
      </span>
    ) : (
      paso("Abrir ficha", acciones.onAbrir)
    );
  }

  if (item.kind === "contrato") {
    if (item.renovacion_pursuit_id != null) {
      const destino = item.renovacion_pursuit_id;
      return paso("Ver renovación", () => acciones.onVerRenovacion(destino));
    }
    // La fecha es la del nuevo concurso justo mientras nadie ha preparado la
    // renovación: se espera o ya se puede presentar (ver `_contrato_item`).
    if (claseDeIcono(item) === "relicitacion" && item.cartera_id != null) {
      return (
        // El diálogo trae su propio disparador (el mismo `Button` `sm`). No se
        // detiene la propagación: que pulsarlo seleccione además la fila es lo
        // que el usuario espera, y el diálogo se abre igual.
        <PrepararRenovacion
          carteraId={item.cartera_id}
          licitacionVigente={item.licitacion_id}
          titulo={tituloDe(item)}
          publicado={item.relicitacion_licitacion_id}
          variant={enFicha ?? "outline"}
        />
      );
    }
    if (item.fecha_fin_efectiva == null && item.cartera_id != null) {
      return (
        <span className="flex items-center gap-2">
          <FechaFinContrato
            etiqueta="Poner fecha de fin"
            variant={variante}
            guardando={acciones.guardandoFechaFin}
            onGuardar={acciones.onFijarFechaFin}
          />
          {abrirConIcono("Ver contrato")}
        </span>
      );
    }
    return paso("Ver contrato", acciones.onAbrir);
  }

  return (
    // 8 px y no 4 entre abrir y la X: son la acción contraria, pegadas, y en
    // móvil se pulsan con el pulgar.
    <span className="flex items-center gap-2">
      {paso(item.kind === "renovacion" ? "Anticipar" : "Abrir oportunidad", acciones.onSeguir)}
      {item.kind === "senal" && (
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label="Descartar señal"
          onClick={detener(acciones.onDescartar)}
          className="text-muted-foreground hover:text-destructive flex-none"
        >
          <X aria-hidden="true" />
        </Button>
      )}
    </span>
  );
}
