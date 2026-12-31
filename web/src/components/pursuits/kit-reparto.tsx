"use client";

import * as React from "react";
import { AvatarResponsable, diaYMes } from "@/components/pursuits/pursuit-piezas";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { OrganizationMember } from "@/hooks/use-organization";
import { useAsignarKitItem, type ItemKit } from "@/hooks/use-pursuit-kit";
import { toast } from "@/lib/toast";
import { cn, daysLeft } from "@/lib/utils";

const dia = (iso: string) => {
  const { dia: numero, mes } = diaYMes(iso);
  return `${numero}\u00a0${mes}`;
};

/** Cómo va un documento, en una o dos palabras. */
function estadoDe({ listo, revisar, marcado_en, tarea_vence: vence }: ItemKit): { texto: string; vencido: boolean } {
  if (listo) return { texto: marcado_en ? `Listo, ${dia(marcado_en)}` : "Listo", vencido: false };
  if (revisar) return { texto: "Revisar", vencido: true };
  if (!vence) return { texto: "Sin fecha", vencido: false };
  const vencido = (daysLeft(vence) ?? 0) < 0;
  return { texto: `${vencido ? "Venció el " : ""}${dia(vence)}`, vencido };
}

/**
 * Quién lleva un documento y para cuándo.
 *
 * El responsable es el de su **tarea** (C6.1): elegirlo crea la tarea «Kit: …» o
 * cambia la que ya había. Así el reparto sale también en la agenda y en la
 * próxima acción de la oportunidad, y no en una columna que nadie más lee.
 */
export function KitReparto({
  item,
  pursuitId,
  miembros,
  editable,
}: {
  item: ItemKit;
  pursuitId: number;
  miembros: readonly OrganizationMember[];
  editable: boolean;
}) {
  const [abierto, setAbierto] = React.useState(false);
  const { texto, vencido } = estadoDe(item);
  const visible = (
    <>
      <span
        className={cn(
          // El mismo ancho en todas las filas: las citas de al lado quedan en columna.
          "tf-tnum text-tf-meta text-right sm:min-w-22",
          vencido ? "text-destructive font-medium" : "text-muted-foreground",
        )}
      >
        {texto}
      </span>
      <AvatarResponsable nombre={item.responsable_name} />
    </>
  );
  if (!editable) return <span className="flex items-center gap-2">{visible}</span>;
  return (
    <Popover open={abierto} onOpenChange={setAbierto}>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={`Repartir ${item.nombre}: ${texto}, ${item.responsable_name ?? "sin responsable"}`}
          className="tf-pressable hover:bg-muted -my-1 -mr-1.5 flex min-h-9 cursor-pointer items-center gap-2 rounded-md py-1 pr-1.5 pl-2 max-md:min-h-11"
        >
          {visible}
        </button>
      </PopoverTrigger>
      <PopoverContent aria-label={`Repartir ${item.nombre}`} className="w-72 p-3">
        <Formulario item={item} pursuitId={pursuitId} miembros={miembros} onHecho={() => setAbierto(false)} />
      </PopoverContent>
    </Popover>
  );
}

function Formulario({
  item,
  pursuitId,
  miembros,
  onHecho,
}: {
  item: ItemKit;
  pursuitId: number;
  miembros: readonly OrganizationMember[];
  onHecho: () => void;
}) {
  const asignar = useAsignarKitItem(pursuitId);
  const [quien, setQuien] = React.useState(item.responsable_user_id ? String(item.responsable_user_id) : "");
  const [vence, setVence] = React.useState(item.tarea_vence?.slice(0, 10) ?? "");
  const id = React.useId();
  return (
    <form
      className="space-y-3"
      onSubmit={(evento) => {
        evento.preventDefault();
        asignar.mutate(
          { clave: item.clave, responsable_user_id: Number(quien), vence: vence || null },
          {
            onSuccess: () => {
              toast.success(item.tarea_id ? "Reparto guardado" : "Reparto guardado: tarea creada");
              onHecho();
            },
          },
        );
      }}
    >
      <Field label="Quién lo lleva" htmlFor={`${id}-quien`}>
        <Select value={quien} onValueChange={setQuien}>
          <SelectTrigger id={`${id}-quien`}>
            <SelectValue placeholder="Elige a alguien" />
          </SelectTrigger>
          <SelectContent>
            {miembros.map((miembro) => (
              <SelectItem key={miembro.user_id} value={String(miembro.user_id)}>
                {miembro.display_name ?? miembro.email ?? `Usuario ${miembro.user_id}`}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </Field>
      <Field
        label="Para cuándo"
        htmlFor={`${id}-vence`}
        hint={item.tarea_id ? "Es la fecha de su tarea." : "Al guardar se crea una tarea con su nombre."}
      >
        {/* Vaciarla no quita la que ya tiene la tarea: se cambia por otra. */}
        <Input
          id={`${id}-vence`}
          type="date"
          value={vence}
          required={item.tarea_vence != null}
          onChange={(evento) => setVence(evento.target.value)}
        />
      </Field>
      <Button type="submit" size="sm" disabled={!quien || asignar.isPending}>
        {asignar.isPending ? "Guardando…" : "Guardar"}
      </Button>
    </form>
  );
}
