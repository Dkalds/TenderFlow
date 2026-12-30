"use client";

import * as React from "react";
import { toast } from "@/lib/toast";
import { PanelError, PanelLoading, ROTULO_DATO } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { useActualizarTarea, useProximaAccion } from "@/hooks/use-pursuit-tasks";
import { esTerminal, useUpdatePursuit, type Pursuit } from "@/hooks/use-pursuits";
import { cn } from "@/lib/utils";

interface Accion {
  texto: string;
  vence: string | null;
}

/**
 * Qué toca hacer aquí y cuándo.
 *
 * Con tareas abiertas, la próxima acción **es** la primera de ellas: editarla
 * cambia esa tarea y completarla da paso a la siguiente. Solo sin tareas se
 * escribe `next_action` a mano; hacerlo con ellas contradecía a la lista y a la
 * Agenda, y se perdía en la siguiente escritura de una tarea.
 *
 * El borde rojo no es decoración: sale de la misma rampa `--urgency-*` que el
 * plazo de la tarjeta, y aparece cuando vence hoy o mañana. Es solo el borde,
 * sobre la superficie de siempre: el énfasis de un panel nunca es un relleno.
 *
 * Si está en edición lo decide la ficha (`editando`), porque también la abre el
 * paso «Próxima acción planificada» del bloque de salida, que vive en la otra
 * columna. Al abrirse, el foco va al primer campo.
 */
export function ProximaAccion({
  pursuit,
  editando,
  onEditar,
}: {
  pursuit: Pursuit;
  editando: boolean;
  onEditar: (abierto: boolean) => void;
}) {
  const { consulta, tarea, texto, vence, previas } = useProximaAccion(pursuit);
  const puedeEscribir = usePuedeEscribir();
  const alGuardar = () => {
    onEditar(false);
    toast.success("Próxima acción guardada");
  };
  const actualizar = useUpdatePursuit(pursuit.id, { errorTitle: "No se pudo guardar la próxima acción" }, alGuardar);
  const actualizarTarea = useActualizarTarea();

  // Cerrada y sin nada pendiente, no toca nada: pedir una próxima acción la contradice.
  if (esTerminal(pursuit.status) && !texto && !editando) return null;

  const plazo = plazoVisual(vence);
  const urgente = plazo != null && plazo.dias <= 1;
  // `plazo.texto` habla del plazo de presentación («3 d para cierre»), que no
  // es lo que vence aquí.
  const vencimiento =
    plazo == null
      ? "Sin fecha"
      : plazo.dias < 0
        ? `Vencida hace ${Math.abs(plazo.dias)} d`
        : plazo.dias === 0
          ? "Vence hoy"
          : `Vence en ${plazo.dias} d`;

  const guardar = (accion: Accion, alAbrir: Accion) => {
    if (tarea) {
      // La tarea no lleva versión: mandar lo que no se tocó desharía lo que otra
      // persona cambió mientras esto estaba abierto.
      actualizarTarea.mutate(
        {
          pursuitId: pursuit.id,
          taskId: tarea.id,
          ...(accion.texto !== alAbrir.texto && { titulo: accion.texto }),
          ...(accion.vence !== alAbrir.vence && { vence: accion.vence, limpiar_vence: !accion.vence }),
        },
        { onSuccess: alGuardar },
      );
    } else {
      actualizar.mutate({
        next_action: accion.texto || null,
        next_action_due: accion.vence,
        expected_version: pursuit.version,
      });
    }
  };

  const completar = () => {
    if (!tarea) return;
    const cambio = { pursuitId: pursuit.id, taskId: tarea.id };
    actualizarTarea.mutate(
      { ...cambio, estado: "hecha" },
      {
        onSuccess: () =>
          toast.success("Tarea completada", {
            description: tarea.titulo,
            action: {
              label: "Deshacer",
              onClick: () => actualizarTarea.mutate({ ...cambio, estado: tarea.estado }),
            },
          }),
      },
    );
  };
  const completable = tarea != null && puedeEscribir && previas.length === 0;

  return (
    <section
      id="ficha-proxima-accion"
      tabIndex={-1}
      aria-label="Próxima acción"
      className={cn(
        "bg-card rounded-xl border px-4 py-3 outline-none",
        urgente ? "border-[hsl(var(--urgency-critical)/0.5)]" : "border-divider",
      )}
    >
      {editando ? (
        // Sin la lista no se sabe si lo que se edita es una tarea o el texto a mano.
        consulta.data ? (
          <Formulario
            // A mano, solo vuelve a sembrar los campos si cambió la propia acción:
            // con la versión, guardar otro bloque de la ficha borraba lo escrito.
            key={tarea ? `tarea-${tarea.id}` : JSON.stringify([pursuit.next_action, pursuit.next_action_due])}
            inicial={{ texto: texto ?? "", vence: vence ?? null }}
            deTarea={tarea != null}
            guardando={actualizar.isPending || actualizarTarea.isPending}
            onGuardar={guardar}
            onCancelar={() => onEditar(false)}
          />
        ) : consulta.error ? (
          <PanelError
            variant="inline"
            className="py-0"
            title="No se pudieron cargar las tareas"
            error={consulta.error}
            onRetry={() => void consulta.refetch()}
            action={
              <Button type="button" variant="ghost" size="sm" onClick={() => onEditar(false)}>
                Cancelar
              </Button>
            }
          />
        ) : (
          <PanelLoading height={140} />
        )
      ) : (
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            <p className={cn("mb-1", ROTULO_DATO)}>Próxima acción</p>
            {texto ? (
              <>
                <p className="text-tf-lede font-semibold text-pretty break-words">{texto}</p>
                <p
                  className={cn(
                    "text-tf-meta mt-1",
                    urgente ? "font-medium text-[hsl(var(--urgency-critical))]" : "text-muted-foreground",
                  )}
                >
                  {vencimiento}
                  <span className="text-muted-foreground font-normal">
                    {" "}
                    · {tarea?.responsable_name ?? pursuit.responsible_name ?? "Sin responsable"}
                  </span>
                </p>
                {previas.length > 0 ? (
                  <p className="text-tf-meta text-warning mt-1">
                    Espera a: {previas.map((previa) => previa.titulo).join(", ")}
                  </p>
                ) : null}
                {completable ? (
                  <Button
                    variant={plazo && plazo.dias <= 0 ? "tinted" : "outline"}
                    size="sm"
                    className="mt-2.5"
                    disabled={actualizarTarea.isPending}
                    onClick={completar}
                  >
                    Completar
                  </Button>
                ) : null}
              </>
            ) : (
              <p className="text-muted-foreground text-tf-body">
                Sin próxima acción. Sin ella, nadie sabe qué toca aquí.
              </p>
            )}
          </div>
          <Button variant={completable ? "ghost" : "outline"} size="sm" onClick={() => onEditar(true)}>
            {texto ? "Editar" : "Añadir"}
          </Button>
        </div>
      )}
    </section>
  );
}

function Formulario({
  inicial,
  deTarea,
  guardando,
  onGuardar,
  onCancelar,
}: {
  inicial: Accion;
  /** Una tarea no puede quedarse sin título; el texto a mano sí se puede borrar. */
  deTarea: boolean;
  guardando: boolean;
  /** `alAbrir` es lo que enseñaba el formulario al abrirse, no lo último del servidor. */
  onGuardar: (accion: Accion, alAbrir: Accion) => void;
  onCancelar: () => void;
}) {
  const [alAbrir] = React.useState(inicial);
  const [texto, setTexto] = React.useState(inicial.texto);
  const [vence, setVence] = React.useState(inicial.vence ?? "");
  const accionId = React.useId();
  const venceId = React.useId();
  const primerCampo = React.useRef<HTMLInputElement>(null);

  React.useEffect(() => primerCampo.current?.focus(), []);

  const alEscape = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Escape") onCancelar();
  };

  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        onGuardar({ texto: texto.trim(), vence: vence || null }, alAbrir);
      }}
    >
      <Field label="Qué toca hacer" htmlFor={accionId}>
        <Input
          ref={primerCampo}
          id={accionId}
          value={texto}
          maxLength={300}
          onChange={(event) => setTexto(event.target.value)}
          onKeyDown={alEscape}
          placeholder="p. ej. convocar el comité de Go/No-Go"
        />
      </Field>
      <Field label="Cuándo vence" htmlFor={venceId}>
        <Input
          id={venceId}
          type="date"
          value={vence}
          onChange={(event) => setVence(event.target.value)}
          onKeyDown={alEscape}
        />
      </Field>
      <div className="flex items-center gap-2">
        <p className="text-muted-foreground text-tf-micro flex-1">
          {deTarea ? "Cambia también en las tareas de la oferta." : null}
        </p>
        <Button type="button" variant="outline" size="sm" onClick={onCancelar}>
          Cancelar
        </Button>
        <Button type="submit" size="sm" disabled={guardando || (deTarea && !texto.trim())}>
          Guardar
        </Button>
      </div>
    </form>
  );
}
