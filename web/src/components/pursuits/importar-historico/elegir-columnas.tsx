"use client";

import * as React from "react";
import { Field } from "@/components/ui/field";
import { CAMPOS, CLASE_SELECT, type Campo, type Columnas, type Hoja } from "./historico";

/** Qué columna de la hoja es cada dato. Las que se reconocen por su nombre ya vienen puestas. */
export function ElegirColumnas({
  hoja,
  columnas,
  onCambiar,
}: {
  hoja: Hoja;
  columnas: Columnas;
  onCambiar: (columnas: Columnas) => void;
}) {
  const id = React.useId();
  // Lo primero escrito en la columna: es como se ve si es la que toca.
  const ejemplo = (campo: Campo) => {
    const posicion = columnas[campo];
    const celda = posicion === undefined ? "" : hoja.filas.find((fila) => fila.celdas[posicion])?.celdas[posicion];
    return celda ? `Por ejemplo, «${celda.length > 60 ? `${celda.slice(0, 60)}…` : celda}»` : undefined;
  };
  const sinExpediente = columnas.expediente === undefined && columnas.enlace === undefined;
  return (
    <div className="grid gap-x-5 gap-y-4 sm:grid-cols-2">
      {CAMPOS.map(({ campo, etiqueta, ayuda }) => (
        <Field
          key={campo}
          label={etiqueta}
          htmlFor={`${id}-${campo}`}
          hint={ejemplo(campo) ?? ayuda}
          error={
            sinExpediente && campo === "expediente"
              ? "Elige esta columna o la del enlace: sin una de las dos no se puede buscar cada oferta."
              : null
          }
        >
          <select
            id={`${id}-${campo}`}
            value={columnas[campo] ?? ""}
            onChange={({ target }) =>
              onCambiar({ ...columnas, [campo]: target.value === "" ? undefined : Number(target.value) })
            }
            className={CLASE_SELECT}
          >
            <option value="">No está en mi hoja</option>
            {hoja.cabeceras.map((cabecera, posicion) => (
              <option key={posicion} value={posicion}>
                {cabecera}
              </option>
            ))}
          </select>
        </Field>
      ))}
    </div>
  );
}
