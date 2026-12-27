"use client";

/** Las líneas de coste de la oferta, editables (CU-44). */

import * as React from "react";
import { Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Field, ariaDeField } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { CATEGORIAS, type CategoriaCoste, type ErroresFila, type FilaCoste } from "@/lib/coste-oferta";
import { cn, formatCurrency } from "@/lib/utils";

/** Mismas columnas en la cabecera y en cada fila; en móvil, dos por fila. */
const REJILLA = "grid grid-cols-2 gap-x-2 gap-y-2 md:grid-cols-[9rem_minmax(10rem,1fr)_6.5rem_8rem_7rem_2.25rem]";

/** En escritorio la etiqueta la pone la cabecera; el campo la conserva para quien no ve. */
const ETIQUETA_SOLO_MOVIL = "[&>label]:md:sr-only";

function Linea({
  fila,
  posicion,
  errores,
  onCambio,
  onQuitar,
}: {
  fila: FilaCoste;
  posicion: number;
  errores: ErroresFila;
  onCambio: (cambios: Partial<FilaCoste>) => void;
  onQuitar: () => void;
}) {
  const base = React.useId();
  const campo = (nombre: string) => `${base}-${nombre}`;
  const nombre = fila.concepto.trim() || `línea ${posicion}`;
  // Cambiada, su importe ya no es el que la API sumó: mejor vacío que viejo.
  const cambiar = (cambios: Partial<FilaCoste>) => onCambio({ ...cambios, importe: null });

  return (
    <li className={cn(REJILLA, "items-start border-b border-divider-subtle py-3 last:border-b-0 md:py-2")}>
      <Field label="Tipo" htmlFor={campo("tipo")} className={cn(ETIQUETA_SOLO_MOVIL, "max-md:col-span-2")}>
        {fila.forma === "porcentaje" ? (
          <p id={campo("tipo")} className="flex h-9 items-center text-tf-body">
            Indirectos
          </p>
        ) : (
          <Select value={fila.categoria} onValueChange={(v) => cambiar({ categoria: v as CategoriaCoste })}>
            <SelectTrigger id={campo("tipo")} {...ariaDeField(campo("tipo"), {})}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {(Object.keys(CATEGORIAS) as CategoriaCoste[]).map((categoria) => (
                <SelectItem key={categoria} value={categoria}>
                  {CATEGORIAS[categoria]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      </Field>
      <Field
        label="Concepto"
        htmlFor={campo("concepto")}
        error={errores.concepto}
        className={cn(ETIQUETA_SOLO_MOVIL, "max-md:col-span-2")}
      >
        <Input
          id={campo("concepto")}
          value={fila.concepto}
          maxLength={300}
          placeholder={fila.forma === "porcentaje" ? "Gastos generales" : "Consultor (horas)"}
          onChange={(e) => cambiar({ concepto: e.target.value })}
        />
      </Field>
      {fila.forma === "porcentaje" ? (
        <Field
          label="% sobre el coste directo"
          htmlFor={campo("porcentaje")}
          error={errores.porcentaje}
          className={cn(ETIQUETA_SOLO_MOVIL, "col-span-2")}
        >
          <div className="flex items-center gap-2">
            <Input
              id={campo("porcentaje")}
              inputMode="decimal"
              className="tf-tnum text-right md:w-26"
              value={fila.porcentaje}
              onChange={(e) => cambiar({ porcentaje: e.target.value })}
              {...ariaDeField(campo("porcentaje"), { error: errores.porcentaje })}
            />
            <span aria-hidden="true" className="flex-none text-tf-meta text-muted-foreground">
              % del directo
            </span>
          </div>
        </Field>
      ) : (
        <>
          <Field
            label="Cantidad"
            htmlFor={campo("cantidad")}
            error={errores.cantidad}
            className={ETIQUETA_SOLO_MOVIL}
          >
            <Input
              id={campo("cantidad")}
              inputMode="decimal"
              className="tf-tnum text-right"
              value={fila.cantidad}
              onChange={(e) => cambiar({ cantidad: e.target.value })}
            />
          </Field>
          <Field
            label="Coste unitario (€)"
            htmlFor={campo("coste")}
            error={errores.coste}
            className={ETIQUETA_SOLO_MOVIL}
          >
            <Input
              id={campo("coste")}
              inputMode="decimal"
              className="tf-tnum text-right"
              value={fila.coste}
              onChange={(e) => cambiar({ coste: e.target.value })}
            />
          </Field>
        </>
      )}
      <p className="tf-tnum flex items-center text-tf-body md:h-9 md:justify-end">
        <span className="mr-1.5 text-tf-meta text-muted-foreground md:sr-only">Importe</span>
        {fila.importe != null ? (
          formatCurrency(fila.importe)
        ) : (
          <span className="text-tf-meta text-muted-foreground">Sin guardar</span>
        )}
      </p>
      <Button
        type="button"
        size="icon"
        variant="ghost"
        className="justify-self-end"
        aria-label={`Quitar ${nombre}`}
        onClick={onQuitar}
      >
        <Trash2 aria-hidden="true" />
      </Button>
    </li>
  );
}

export function CosteLineas({
  filas,
  errores,
  onCambio,
}: {
  filas: readonly FilaCoste[];
  /** Por id de fila; vacío hasta que se intenta guardar. */
  errores: Record<string, ErroresFila>;
  onCambio: (filas: FilaCoste[]) => void;
}) {
  return (
    <div>
      <div
        aria-hidden="true"
        className={cn(REJILLA, "border-b border-divider pb-1.5 text-tf-meta font-medium max-md:hidden")}
      >
        <span>Tipo</span>
        <span>Concepto</span>
        <span className="text-right">Cantidad</span>
        <span className="text-right">Coste unitario (€)</span>
        <span className="text-right">Importe</span>
        <span />
      </div>
      <ul aria-label="Líneas de coste">
        {filas.map((fila, i) => (
          <Linea
            key={fila.id}
            fila={fila}
            posicion={i + 1}
            errores={errores[fila.id] ?? {}}
            onCambio={(cambios) =>
              onCambio(filas.map((otra) => (otra.id === fila.id ? { ...otra, ...cambios } : otra)))
            }
            onQuitar={() => onCambio(filas.filter((otra) => otra.id !== fila.id))}
          />
        ))}
      </ul>
    </div>
  );
}
