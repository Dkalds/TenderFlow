"use client";

/**
 * Editores de fila de lo que acredita la empresa (S2.2). El de documento, con su
 * tipo, vive en `capacidad-documento.tsx`.
 */

import * as React from "react";
import { Plus, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { InputImporte } from "@/components/ui/input-importe";
import type { Schemas } from "@/lib/api-types";

export type Facturacion = Schemas["OrganizationFacturacion"];
export type Referencia = Schemas["OrganizationReferencia"];
export type PerfilEquipo = Schemas["OrganizationTeamProfile"];

export function Campo({
  etiqueta,
  ancho = "min-w-40 flex-1",
  children,
}: {
  etiqueta: string;
  ancho?: string;
  children: React.ReactNode;
}) {
  return (
    // La etiqueta envuelve el control (nombre implícito): son filas repetidas
    // sin id propio. Misma voz que `Field`: 13 px, por debajo del título.
    <label className={`${ancho} text-tf-meta space-y-1.5 font-medium`}>
      <span className="block">{etiqueta}</span>
      {children}
    </label>
  );
}

/** Las filas de una familia, con el botón de añadir y el borrado de cada una. */
export function Filas<T>({
  de,
  filas,
  nueva,
  onChange,
  render,
}: {
  /** Qué familia es, para el nombre de los botones. */
  de: string;
  filas: readonly T[];
  nueva: () => T;
  onChange: (filas: T[]) => void;
  render: (fila: T, actualizar: (cambio: Partial<T>) => void) => React.ReactNode;
}) {
  // Entra en la `key`: al quitar una fila, la siguiente no hereda el texto que
  // `InputImporte` guarda en su estado.
  const [borradas, setBorradas] = React.useState(0);
  return (
    <div className="space-y-4">
      {filas.length === 0 ? <p className="text-tf-body text-muted-foreground">Todavía no hay nada.</p> : null}
      {filas.map((fila, indice) => (
        <div key={`${borradas}-${indice}`} className="border-divider flex flex-wrap items-end gap-2 border-b pb-4">
          {render(fila, (cambio) =>
            onChange(filas.map((actual, i) => (i === indice ? { ...actual, ...cambio } : actual))),
          )}
          <Button
            type="button"
            size="icon"
            variant="ghost"
            aria-label={`Quitar fila ${indice + 1} de ${de}`}
            onClick={() => {
              setBorradas(borradas + 1);
              onChange(filas.filter((_, i) => i !== indice));
            }}
          >
            <Trash2 aria-hidden="true" />
          </Button>
        </div>
      ))}
      <Button type="button" variant="outline" onClick={() => onChange([...filas, nueva()])}>
        <Plus aria-hidden="true" />
        Añadir
      </Button>
    </div>
  );
}

/** Convierte lo tecleado a número; vacío es 0 y no `NaN`. */
function numero(valor: string): number {
  const parsed = Number(valor);
  return Number.isFinite(parsed) ? parsed : 0;
}

export function filaFacturacion(
  fila: Facturacion,
  actualizar: (cambio: Partial<Facturacion>) => void,
): React.ReactNode {
  return (
    <>
      <Campo etiqueta="Ejercicio" ancho="min-w-28">
        <Input
          type="number"
          value={fila.ejercicio}
          onChange={(event) => actualizar({ ejercicio: numero(event.target.value) })}
        />
      </Campo>
      <Campo etiqueta="Importe (€)" ancho="min-w-40 flex-1">
        <InputImporte
          // El cero es «sin rellenar»: escrito en el campo, estorba al teclear.
          valor={fila.importe_eur || null}
          onCambiar={(importe) => actualizar({ importe_eur: importe ?? 0 })}
        />
      </Campo>
    </>
  );
}

export function filaReferencia(fila: Referencia, actualizar: (cambio: Partial<Referencia>) => void): React.ReactNode {
  return (
    <>
      <Campo etiqueta="Órgano" ancho="min-w-56 flex-[2]">
        <Input
          value={fila.organo}
          placeholder="Ayuntamiento de Zaragoza"
          onChange={(event) => actualizar({ organo: event.target.value })}
        />
      </Campo>
      <Campo etiqueta="Año" ancho="min-w-24">
        <Input type="number" value={fila.anio} onChange={(event) => actualizar({ anio: numero(event.target.value) })} />
      </Campo>
      <Campo etiqueta="Importe (€)" ancho="min-w-32">
        <InputImporte valor={fila.importe_eur ?? null} onCambiar={(importe) => actualizar({ importe_eur: importe })} />
      </Campo>
      <Campo etiqueta="Tecnología" ancho="min-w-32">
        <Input
          value={fila.tecnologia ?? ""}
          placeholder="SAP"
          onChange={(event) => actualizar({ tecnologia: event.target.value || null })}
        />
      </Campo>
      <Campo etiqueta="Expediente" ancho="min-w-32">
        <Input
          value={fila.expediente_id ?? ""}
          placeholder="Opcional"
          onChange={(event) => actualizar({ expediente_id: event.target.value || null })}
        />
      </Campo>
    </>
  );
}

export function filaPerfil(fila: PerfilEquipo, actualizar: (cambio: Partial<PerfilEquipo>) => void): React.ReactNode {
  return (
    <>
      <Campo etiqueta="Rol" ancho="min-w-56 flex-[2]">
        <Input
          value={fila.rol}
          placeholder="Jefe de proyecto"
          onChange={(event) => actualizar({ rol: event.target.value })}
        />
      </Campo>
      <Campo etiqueta="Años" ancho="min-w-24">
        <Input
          type="number"
          value={fila.anios}
          onChange={(event) => actualizar({ anios: numero(event.target.value) })}
        />
      </Campo>
      <Campo etiqueta="Personas" ancho="min-w-24">
        <Input
          type="number"
          value={fila.cantidad}
          onChange={(event) => actualizar({ cantidad: numero(event.target.value) })}
        />
      </Campo>
    </>
  );
}
