"use client";

import { Fragment, useId, useState, type ReactNode } from "react";
import { Input } from "@/components/ui/input";
import { cn, foldText } from "@/lib/utils";
import { porFamilias, type Opcion } from "../../_lib/en-plazo/catalogo";
import { NOMBRE_COLUMNA } from "../../_lib/en-plazo/titular";
import { CAMPO_DE_MENU } from "./columnas";

export const nombreDeOpcion = (opcion: Opcion): string => (opcion === "etiqueta" ? "Etiqueta" : NOMBRE_COLUMNA[opcion]);

/**
 * Las columnas por familias, con un buscador encima: son más de treinta. Lo de `primero`
 * va delante y no se repite en su familia. Buscar por la familia las trae todas: «dinero».
 */
export function Familias<O extends Opcion>({
  opciones,
  primero,
  buscar,
  className,
  children,
}: {
  opciones: readonly O[];
  primero?: { nombre: string; opciones: readonly O[] };
  /** Lo que se busca: «un filtro», «una columna». */
  buscar: string;
  /** De los títulos. */
  className?: string;
  /** `vaciar`, si al elegirla sale de la lista: lo buscado ya no la encontraría. */
  children: (opcion: O, vaciar: () => void) => ReactNode;
}) {
  const [buscado, setBuscado] = useState("");
  const id = useId();
  // También sin nada buscado: la casilla pulsada desaparece con el foco dentro.
  const vaciar = () => {
    setBuscado("");
    document.getElementById(id)?.focus();
  };
  const texto = foldText(buscado.trim());
  // Al buscar, cada una en su familia: «dinero» trae también el importe, esté o no en la tabla.
  const delante = texto ? undefined : primero;
  const grupos = [
    ...(delante ? [delante] : []),
    ...porFamilias(opciones.filter((opcion) => !delante?.opciones.includes(opcion))),
  ]
    .map(({ nombre, opciones: suyas }) => ({
      nombre,
      opciones: foldText(nombre).includes(texto)
        ? suyas
        : suyas.filter((opcion) => foldText(nombreDeOpcion(opcion)).includes(texto)),
    }))
    .filter((grupo) => grupo.opciones.length > 0);
  return (
    <>
      <Input
        id={id}
        type="search"
        value={buscado}
        onChange={(event) => setBuscado(event.target.value)}
        placeholder={`Buscar ${buscar}`}
        aria-label={`Buscar ${buscar}`}
        className={cn("mb-1", CAMPO_DE_MENU)}
      />
      {grupos.map(({ nombre, opciones: suyas }, i) => (
        <div key={nombre} role="group" aria-labelledby={`${id}-${i}`}>
          <h3 id={`${id}-${i}`} className={cn("text-tf-meta text-muted-foreground px-2 pt-2 pb-1", className)}>
            {nombre}
          </h3>
          {suyas.map((opcion) => (
            <Fragment key={opcion}>{children(opcion, vaciar)}</Fragment>
          ))}
        </div>
      ))}
      {grupos.length === 0 && (
        <p className="text-tf-meta text-muted-foreground px-2 py-2">Nada con «{buscado.trim()}».</p>
      )}
    </>
  );
}
