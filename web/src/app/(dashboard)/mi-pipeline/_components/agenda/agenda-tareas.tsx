"use client";

import * as React from "react";
import { toast } from "@/lib/toast";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { PanelError, SectionTitle } from "@/components/console/panel";
import { useActiveOrganizationId, useOrganizationMembers, usePuedeEscribir } from "@/hooks/use-organization";
import { cn, formatDate } from "@/lib/utils";
import {
  tareaAbierta,
  useActualizarTarea,
  useCrearTarea,
  usePursuitTasks,
  type PursuitTask,
} from "@/hooks/use-pursuit-tasks";

function CamposPlan({ tareas, tarea }: { tareas: PursuitTask[]; tarea?: PursuitTask }) {
  const horasId = React.useId();
  const miembros = useOrganizationMembers(useActiveOrganizationId());
  const opciones = miembros.data?.filter((m) => m.status === "active") ?? [];
  const previas = tareas.filter((t) => t.id !== tarea?.id && (tareaAbierta(t) || tarea?.dependencias?.includes(t.id)));
  return (
    <div className="text-tf-meta space-y-2 py-2">
      <label className="block" htmlFor={horasId}>
        Horas estimadas
        <Input
          id={horasId}
          type="number"
          name="horas"
          min="0.01"
          max="10000"
          step="0.01"
          defaultValue={tarea?.horas_estimadas ?? ""}
        />
      </label>
      <label className="block">
        Responsable de la tarea
        <select
          className="border-input bg-background h-9 w-full rounded-md border px-2"
          name="persona"
          key={opciones.length}
          defaultValue={tarea?.responsable_user_id ?? ""}
          disabled={!miembros.data}
        >
          <option value="">Sin asignar</option>
          {tarea?.responsable_user_id && !opciones.some((m) => m.user_id === tarea.responsable_user_id) ? (
            <option value={tarea.responsable_user_id} disabled>
              {tarea.responsable_name ?? "Miembro inactivo"}
            </option>
          ) : null}
          {opciones.map((m) => (
            <option key={m.user_id} value={m.user_id}>
              {m.display_name ?? m.email}
            </option>
          ))}
        </select>
      </label>
      {miembros.error && <p role="alert">No se pudieron cargar los miembros.</p>}
      {previas.length > 0 && (
        <fieldset className="space-y-1">
          <legend>Depende de</legend>
          {previas.map((t) => (
            <label key={t.id} className="flex items-start gap-2">
              <input
                type="checkbox"
                name="previa"
                aria-label={t.titulo}
                value={t.id}
                defaultChecked={tarea?.dependencias?.includes(t.id)}
              />
              {t.titulo}
            </label>
          ))}
        </fieldset>
      )}
    </div>
  );
}

function datosPlan(form: HTMLFormElement, tarea?: PursuitTask) {
  const datos = new FormData(form);
  const horas = Number(datos.get("horas"));
  const persona = Number(datos.get("persona"));
  const dependencias = datos.getAll("previa").map(Number);
  return {
    ...(horas ? { horas_estimadas: horas } : tarea?.horas_estimadas ? { limpiar_horas: true } : {}),
    ...(persona && persona !== tarea?.responsable_user_id ? { responsable_user_id: persona } : {}),
    ...(datos.get("persona") === "" && tarea?.responsable_user_id ? { limpiar_responsable: true } : {}),
    ...(tarea || dependencias.length ? { dependencias } : {}),
  };
}

function FilaTarea({
  tarea,
  tareas,
  pursuitId,
  editable,
}: {
  tarea: PursuitTask;
  tareas: PursuitTask[];
  pursuitId: number;
  editable: boolean;
}) {
  const actualizar = useActualizarTarea();
  const [editando, setEditando] = React.useState(false);
  const abierta = tareaAbierta(tarea);
  const etiquetaId = React.useId();
  const vencimientoId = React.useId();
  const previas = tareas.filter((t) => tarea.dependencias?.includes(t.id) && tareaAbierta(t));

  const alternar = () => {
    const estado = abierta ? "hecha" : "pendiente";
    actualizar.mutate({ pursuitId, taskId: tarea.id, estado });
  };

  return (
    <li className="flex items-start gap-2 py-1">
      <Checkbox
        checked={!abierta}
        onCheckedChange={alternar}
        disabled={!editable || actualizar.isPending || (abierta && previas.length > 0)}
        aria-labelledby={etiquetaId}
        className="mt-0.5 h-3.5 w-3.5"
      />
      <div className="min-w-0 flex-1">
        <span
          id={etiquetaId}
          className={cn("text-tf-meta block", abierta ? "text-foreground" : "text-muted-foreground line-through")}
        >
          {tarea.titulo}
        </span>
        {(tarea.vence || tarea.responsable_name || tarea.horas_estimadas) && (
          <span className="text-tf-micro text-muted-foreground block">
            {[
              tarea.vence ? formatDate(tarea.vence) : null,
              tarea.responsable_name,
              tarea.horas_estimadas ? `${tarea.horas_estimadas} h estimadas` : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </span>
        )}
        {previas.length > 0 && (
          <p className="text-tf-meta text-warning">Espera a: {previas.map((t) => t.titulo).join(", ")}</p>
        )}
        {editable && abierta && (
          <button
            className="text-tf-meta text-primary hover:underline"
            type="button"
            aria-expanded={editando}
            onClick={() => setEditando(!editando)}
          >
            {editando ? "Cancelar" : "Planificar"}
          </button>
        )}
        {editando && editable && abierta && (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              const vence = new FormData(event.currentTarget).get("vence")?.toString();
              actualizar.mutate(
                {
                  pursuitId,
                  taskId: tarea.id,
                  ...datosPlan(event.currentTarget, tarea),
                  vence: vence || null,
                  limpiar_vence: !vence,
                },
                { onSuccess: () => setEditando(false) },
              );
            }}
          >
            <label className="text-tf-meta" htmlFor={vencimientoId}>
              Vencimiento
              <Input id={vencimientoId} type="date" name="vence" defaultValue={tarea.vence ?? ""} />
            </label>
            <CamposPlan tareas={tareas} tarea={tarea} />
            <Button type="submit" size="sm" disabled={actualizar.isPending}>
              Guardar tarea
            </Button>
          </form>
        )}
      </div>
    </li>
  );
}

export function AgendaTareas({ pursuitId }: { pursuitId: number }) {
  const editable = usePuedeEscribir();
  const { data, isPending, error, refetch } = usePursuitTasks(pursuitId);
  const crear = useCrearTarea();
  const [titulo, setTitulo] = React.useState("");
  const [vence, setVence] = React.useState("");
  const [planificar, setPlanificar] = React.useState(false);
  const tituloId = React.useId();
  const venceId = React.useId();

  const tareas = data ?? [];
  const abiertas = tareas.filter(tareaAbierta).length;

  const anadir = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    const texto = titulo.trim();
    if (!texto) return;
    crear.mutate(
      { pursuitId, titulo: texto, vence: vence || null, ...datosPlan(form) },
      {
        onSuccess: () => {
          setTitulo("");
          setVence("");
          setPlanificar(false);
          form.reset();
          toast.success("Tarea añadida");
        },
      },
    );
  };

  return (
    <div>
      <SectionTitle hint={tareas.length ? `${abiertas} abiertas` : undefined}>Tareas</SectionTitle>

      {error ? (
        <PanelError
          variant="inline"
          className="py-0"
          title="No se pudieron cargar las tareas"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : isPending ? (
        <p role="status" className="text-tf-micro text-muted-foreground">
          Cargando tareas…
        </p>
      ) : tareas.length === 0 ? (
        <p className="text-tf-meta text-muted-foreground">
          Sin tareas. La primera que añadas pasa a ser la próxima acción.
        </p>
      ) : (
        <ul className="divide-divider-subtle mb-2 divide-y">
          {tareas.map((tarea) => (
            <FilaTarea key={tarea.id} tarea={tarea} tareas={tareas} pursuitId={pursuitId} editable={editable} />
          ))}
        </ul>
      )}

      {editable && (
        <form onSubmit={anadir} className="mt-2 space-y-1.5">
          <label htmlFor={tituloId} className="sr-only">
            Nueva tarea
          </label>
          <Input
            id={tituloId}
            value={titulo}
            onChange={(event) => setTitulo(event.target.value)}
            placeholder="Añadir una tarea"
            maxLength={300}
            className="text-tf-meta h-8"
          />
          <button
            type="button"
            className="text-tf-meta text-primary hover:underline"
            aria-expanded={planificar}
            onClick={() => setPlanificar(!planificar)}
          >
            {planificar ? "Quitar planificación" : "Responsable, horas y dependencias"}
          </button>
          {planificar && <CamposPlan tareas={tareas} />}
          <div className="flex gap-1.5">
            <label htmlFor={venceId} className="sr-only">
              Fecha de la nueva tarea
            </label>
            <Input
              id={venceId}
              type="date"
              value={vence}
              onChange={(event) => setVence(event.target.value)}
              className="text-tf-meta h-8 flex-1"
            />
            <Button
              type="submit"
              variant="outline"
              size="sm"
              disabled={!titulo.trim() || crear.isPending}
              className="border-primary-line bg-primary-selected text-primary hover:bg-primary-soft hover:text-primary flex-none md:h-8"
            >
              {crear.isPending ? "Añadiendo…" : "Añadir"}
            </Button>
          </div>
        </form>
      )}
    </div>
  );
}
