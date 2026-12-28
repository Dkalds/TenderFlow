"use client";

import * as React from "react";
import { Search } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { FiltroEtiquetaSelect } from "@/components/etiquetas/filtro-etiqueta";
import { useActiveOrganizationId, useOrganizationMembers } from "@/hooks/use-organization";
import { cn } from "@/lib/utils";
import {
  ACCIONES,
  PLAZOS,
  SIN_RESPONSABLE,
  TODOS_LOS_RESPONSABLES,
  type FiltrosTablero,
} from "../_lib/filtros-tablero";

/**
 * Los controles que gobiernan todas las columnas. Desde `md` van en la cabecera
 * del espacio, no dentro del tablero: filtran todo a la vez, no una columna. En
 * móvil esa cabecera no tiene sitio y los abre el botón «Filtros» del tablero,
 * apilados y con altura de dedo (`enPanel`).
 *
 * Todos filtran **en servidor** (`_lib/filtros-tablero.ts`): texto, etiqueta,
 * responsable, plazo de presentación y próxima acción. El filtro de etiqueta es el compartido
 * con el Radar y Detalle (`components/etiquetas/filtro-etiqueta.tsx`), que
 * desaparece cuando la organización no tiene ninguna; el de responsable, cuando
 * no hay a quién elegir.
 */
export function TableroFiltros({
  filtros,
  onCambiar,
  enPanel = false,
}: {
  filtros: FiltrosTablero;
  onCambiar: (cambio: Partial<FiltrosTablero>) => void;
  enPanel?: boolean;
}) {
  const idBuscador = React.useId();
  const talla = (ancho: string) => (enPanel ? "h-11 w-full text-base" : cn("text-tf-meta h-7", ancho));

  const buscador = (
    <label className={cn("relative block", enPanel ? "w-full" : "w-56 flex-none")} htmlFor={idBuscador}>
      <Search
        className="text-muted-foreground pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2"
        aria-hidden="true"
      />
      <span className="sr-only">Buscar oportunidad</span>
      <Input
        id={idBuscador}
        data-search-input
        className={cn(talla("w-56"), "pl-8")}
        placeholder="Título, referencia o responsable"
        value={filtros.q}
        onChange={(event) => onCambiar({ q: event.target.value })}
      />
    </label>
  );

  return (
    <div
      className={
        enPanel
          ? "grid grid-cols-1 gap-2 min-[360px]:grid-cols-2 [&>label]:col-span-full"
          : "flex flex-none flex-wrap items-center justify-end gap-2"
      }
    >
      {enPanel && buscador}
      <FiltroResponsable
        value={filtros.responsable}
        onChange={(responsable) => onCambiar({ responsable })}
        className={talla("w-44")}
      />
      <Select value={filtros.plazo} onValueChange={(plazo) => onCambiar({ plazo: plazo as FiltrosTablero["plazo"] })}>
        <SelectTrigger className={talla("w-40")} aria-label="Filtrar por plazo de presentación">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {PLAZOS.map((plazo) => (
            <SelectItem key={plazo.value} value={plazo.value}>
              {plazo.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <Select
        value={filtros.accion}
        onValueChange={(accion) => onCambiar({ accion: accion as FiltrosTablero["accion"] })}
      >
        <SelectTrigger className={talla("w-40")} aria-label="Filtrar por próxima acción">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {ACCIONES.map((accion) => (
            <SelectItem key={accion.value} value={accion.value}>
              {accion.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <FiltroEtiquetaSelect
        value={filtros.etiqueta}
        onChange={(etiqueta) => onCambiar({ etiqueta })}
        alcance="en el tablero"
        className={enPanel ? talla("") : undefined}
      />
      {!enPanel && buscador}
    </div>
  );
}

/**
 * Los miembros activos de la organización. Con uno solo —la organización
 * personal, o un equipo recién creado— no hay nada que elegir y el control no
 * aparece, salvo que la URL ya traiga uno puesto: un filtro que actúa tiene que
 * verse. Quien ya no es miembro sigue teniendo su opción por lo mismo.
 */
function FiltroResponsable({
  value,
  onChange,
  className,
}: {
  value: string;
  onChange: (valor: string) => void;
  className: string;
}) {
  const miembros = (useOrganizationMembers(useActiveOrganizationId()).data ?? []).filter(
    (miembro) => miembro.status === "active",
  );
  if (miembros.length < 2 && value === TODOS_LOS_RESPONSABLES) return null;
  const conocido =
    value === TODOS_LOS_RESPONSABLES ||
    value === SIN_RESPONSABLE ||
    miembros.some((miembro) => String(miembro.user_id) === value);
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger className={className} aria-label="Filtrar por responsable">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={TODOS_LOS_RESPONSABLES}>Todos los responsables</SelectItem>
        <SelectItem value={SIN_RESPONSABLE}>Sin responsable</SelectItem>
        {conocido ? null : <SelectItem value={value}>{`Miembro ${value}`}</SelectItem>}
        {miembros.map((miembro) => (
          <SelectItem key={miembro.user_id} value={String(miembro.user_id)}>
            {miembro.display_name || miembro.email || `Miembro ${miembro.user_id}`}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
