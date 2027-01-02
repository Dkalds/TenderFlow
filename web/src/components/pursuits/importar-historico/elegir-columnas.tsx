"use client";

import * as React from "react";
import { Field } from "@/components/ui/field";
import { CAMPOS, CLASE_SELECT, nombrarPestanas, type Campo, type Columnas, type Hoja } from "./historico";

/** Las pestañas del libro que se han quedado fuera: sin decirlo, sus ofertas parecerían leídas. */
export function PestanasSinLeer({ pestanas }: { pestanas: readonly string[] }) {
  if (pestanas.length === 0) return null;
  return (
    <p className="text-tf-body max-w-prose break-words">
      No hemos leído {nombrarPestanas(pestanas)}. Solo se juntan las que tienen las mismas columnas, hasta diez: si{" "}
      {pestanas.length === 1 ? "esta tiene ofertas, súbela" : "alguna de estas tiene ofertas, súbela"} en otro fichero.
    </p>
  );
}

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
