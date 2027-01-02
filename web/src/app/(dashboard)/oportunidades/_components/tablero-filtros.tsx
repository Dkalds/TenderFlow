"use client";

import * as React from "react";
import { Search } from "lucide-react";
import { FiltroEtiquetaSelect } from "@/components/etiquetas/filtro-etiqueta";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useMiembrosActivos } from "@/hooks/use-miembros-activos";
import {
  ACCIONES,
  FILTROS_VACIOS,
  hayFiltros,
  IMPORTES,
  PLAZOS,
  SIN_RESPONSABLE,
  TODOS_LOS_RESPONSABLES,
  type FiltrosTablero,
} from "../_lib/filtros-tablero";

const TALLA = "h-11 w-full md:h-9";

/**
 * Todos los filtros de «En juego», dentro de la capa que abre «Filtros».
 *
 * Todos filtran **en servidor** (`_lib/filtros-tablero.ts`): texto, etiqueta,
 * responsable, plazo de presentación, próxima acción e importe. El de etiqueta es el
 * compartido con el Radar y Detalle (`components/etiquetas/filtro-etiqueta.tsx`),
 * que desaparece cuando la organización no tiene ninguna; el de responsable,
 * cuando no hay a quién elegir.
 */
export function TableroFiltros({
  filtros,
  onCambiar,
}: {
  filtros: FiltrosTablero;
  onCambiar: (cambio: Partial<FiltrosTablero>) => void;
}) {
  const idBuscador = React.useId();
  const buscador = React.useRef<HTMLInputElement>(null);
  // Radix enfoca el primer control al abrir la capa. La primera vez este contenido
  // aún no ha llegado y el foco se queda en la capa: de ahí pasa al buscador.
  React.useEffect(() => {
    if (document.activeElement?.contains(buscador.current)) buscador.current?.focus();
  }, []);
  return (
    <div className="grid gap-2">
      <label className="relative block" htmlFor={idBuscador}>
        <Search
          className="text-muted-foreground pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2"
          aria-hidden="true"
        />
        <span className="sr-only">Buscar oportunidad</span>
        <Input
          id={idBuscador}
          data-search-input
          ref={buscador}
          className={`${TALLA} pl-8`}
          placeholder="Título, referencia o responsable"
          value={filtros.q}
          onChange={(event) => onCambiar({ q: event.target.value })}
        />
      </label>
      <FiltroResponsable value={filtros.responsable} onChange={(responsable) => onCambiar({ responsable })} />
      <Select value={filtros.plazo} onValueChange={(plazo) => onCambiar({ plazo: plazo as FiltrosTablero["plazo"] })}>
        <SelectTrigger className={TALLA} aria-label="Filtrar por plazo de presentación">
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
        <SelectTrigger className={TALLA} aria-label="Filtrar por próxima acción">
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
      <Select
        value={filtros.importe}
        onValueChange={(importe) => onCambiar({ importe: importe as FiltrosTablero["importe"] })}
      >
        <SelectTrigger className={TALLA} aria-label="Filtrar por importe">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {IMPORTES.map((importe) => (
            <SelectItem key={importe.value} value={importe.value}>
              {importe.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <FiltroEtiquetaSelect
        value={filtros.etiqueta}
        onChange={(etiqueta) => onCambiar({ etiqueta })}
        alcance="en Oportunidades"
        className={TALLA}
      />
      {hayFiltros(filtros) ? (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="justify-self-end"
          onClick={() => onCambiar(FILTROS_VACIOS)}
        >
          Quitar filtros
        </Button>
      ) : null}
    </div>
  );
}

/**
 * Con un solo miembro —la organización personal, o un equipo recién creado— no
 * hay nada que elegir y el control no aparece, salvo que la URL ya traiga uno
 * puesto: un filtro que actúa tiene que verse. Quien ya no es miembro sigue
 * teniendo su opción por lo mismo.
 */
function FiltroResponsable({ value, onChange }: { value: string; onChange: (valor: string) => void }) {
  const miembros = useMiembrosActivos();
  if (miembros.length < 2 && value === TODOS_LOS_RESPONSABLES) return null;
  const conocido =
    value === TODOS_LOS_RESPONSABLES || value === SIN_RESPONSABLE || miembros.some(({ id }) => id === value);
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger className={TALLA} aria-label="Filtrar por responsable">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={TODOS_LOS_RESPONSABLES}>Todos los responsables</SelectItem>
        <SelectItem value={SIN_RESPONSABLE}>Sin responsable</SelectItem>
        {conocido ? null : <SelectItem value={value}>{`Miembro ${value}`}</SelectItem>}
        {miembros.map(({ id, nombre }) => (
          <SelectItem key={id} value={id}>
            {nombre}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
