"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import type { Schemas } from "@/lib/api-types";
import { toast } from "@/lib/toast";
import { formatFechaExpediente as fecha } from "@/lib/utils";
import { useGuardarDisponibilidad } from "../_hooks/use-carga-equipo";

export function DisponibilidadPersona({ persona, org }: { persona: Schemas["PersonaPlan"]; org: number }) {
  const guardar = useGuardarDisponibilidad(org);
  const [dias, setDias] = useState(persona.ausencias);
  const [dia, setDia] = useState("");
  return (
    <form
      className="space-y-3 pt-3"
      onSubmit={(e) => {
        e.preventDefault();
        const horas = new FormData(e.currentTarget).get("horas");
        const ausencias = dia && !dias.includes(dia) ? [...dias, dia] : dias;
        guardar.mutate(
          { user_id: persona.user_id, horas_semanales: horas ? Number(horas) : null, ausencias },
          {
            onSuccess: (datos) => {
              setDias(datos.ausencias);
              setDia("");
              toast.success("Disponibilidad guardada");
            },
          },
        );
      }}
    >
      <div className="flex flex-wrap items-end gap-3">
        <Field label="Horas semanales" htmlFor="horas-semanales" className="w-32">
          <Input
            id="horas-semanales"
            name="horas"
            type="number"
            min="0"
            step="0.01"
            max="120"
            defaultValue={persona.horas_semanales ?? ""}
          />
        </Field>
        <Field label="Día de ausencia" htmlFor="dia-ausencia" className="w-44">
          <Input id="dia-ausencia" type="date" value={dia} onChange={(e) => setDia(e.target.value)} />
        </Field>
        <Button
          type="button"
          variant="ghost"
          disabled={!dia || dias.includes(dia)}
          onClick={() => {
            setDias([...dias, dia].sort());
            setDia("");
          }}
        >
          Añadir día
        </Button>
      </div>
      {dias.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {dias.map((d) => (
            <Button
              key={d}
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setDias(dias.filter((i) => i !== d))}
            >
              Quitar {fecha(d)}
            </Button>
          ))}
        </div>
      )}
      <Button type="submit" size="sm" disabled={guardar.isPending}>
        Guardar disponibilidad
      </Button>
    </form>
  );
}
