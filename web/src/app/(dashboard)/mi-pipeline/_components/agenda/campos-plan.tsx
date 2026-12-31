"use client";

import * as React from "react";
import { Input } from "@/components/ui/input";
import { useActiveOrganizationId, useOrganizationMembers } from "@/hooks/use-organization";
import { tareaAbierta, type PursuitTask } from "@/hooks/use-pursuit-tasks";

export function CamposPlan({ tareas, tarea }: { tareas: PursuitTask[]; tarea?: PursuitTask }) {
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

export function datosPlan(form: HTMLFormElement, tarea?: PursuitTask) {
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
