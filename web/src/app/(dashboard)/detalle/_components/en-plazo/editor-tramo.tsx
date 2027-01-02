"use client";

import { useEffect, useEffectEvent, useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { InputImporte } from "@/components/ui/input-importe";
import { useValorDiferido } from "@/hooks/use-valor-diferido";
import { cn, formatNumber } from "@/lib/utils";
import { atajosDe } from "../../_lib/en-plazo/atajos";
import { ladoVacio, MAGNITUD } from "../../_lib/en-plazo/catalogo";
import type { Unidad } from "../../_lib/en-plazo/columna";
import { conSinDato, conTramo, diaDeNumero, diaNumero, pasa, type Magnitud } from "../../_lib/en-plazo/filtros";
import { importeDicho } from "../../_lib/en-plazo/frase-cifras";
import { minuscula } from "../../_lib/en-plazo/titular";
import type { Mesa } from "../../_hooks/use-mesa";
import { CAMPO_DE_MENU } from "./columnas";
import { PerfilTramo } from "./perfil-tramo";

/** Hasta dónde llega lo que se escribe en números y qué se lee junto a «Desde» y «Hasta». */
const NUMEROS: Partial<Record<Unidad, { tope?: number; medida?: string }>> = {
  puntos: { tope: 100 },
  pct: { tope: 100, medida: "%" },
  meses: { medida: "meses" },
  lotes: {},
  ofertas: {},
  esperadas: {},
};

/** Un año a medio escribir («0002» camino de 2027) es una fecha válida para el navegador. */
const PRIMER_DIA = diaNumero("2000-01-01")!;

function Extremo({
  m,
  rotulo,
  valor,
  mesa: { hoy, estado },
  onCambiar,
}: {
  m: Magnitud;
  rotulo: "Desde" | "Hasta";
  valor: number | null;
  mesa: Mesa;
  onCambiar: (valor: number | null) => void;
}) {
  const id = useId();
  const { unidad } = MAGNITUD[m];
  // Ninguna abierta cierra antes de hoy: aplicarlo dejaría la lista vacía.
  const desdeHoy = ladoVacio(m, estado.plazo) === "antes de hoy";
  const primero = desdeHoy ? hoy : unidad === "dia" ? PRIMER_DIA : 0;
  const [sinEntender, setSinEntender] = useState(false);
  // Al dejar de teclear: por tecla, «100000» eran seis filtros y seis pasos que deshacer.
  const campo = useValorDiferido<number | null | undefined>(
    valor,
    (v) => {
      // Lo que no se entiende no toca el filtro que hubiera: vaciarlo enseñaría más licitaciones, no menos.
      setSinEntender(v === undefined);
      if (v === null || (v !== undefined && v >= primero)) onCambiar(v);
    },
    400,
  );
  const aplicar = () => campo.aplicarYa(campo.valor);
  // Cerrar el menú antes de que venza la espera no puede perder lo escrito.
  const alCerrar = useEffectEvent(aplicar);
  useEffect(() => () => alCerrar(), []);
  const pasado = desdeHoy && campo.valor != null && campo.valor >= PRIMER_DIA && campo.valor < hoy;
  const error = pasado
    ? "Ese día ya pasó"
    : sinEntender && campo.valor === undefined
      ? "Escribe 100000 o 100 mil"
      : null;
  const comunes = {
    id,
    "aria-describedby": error ? `${id}-error` : undefined,
    onBlur: aplicar,
    onKeyDown: (event: React.KeyboardEvent) => {
      if (event.key === "Enter") aplicar();
    },
  };
  const numeros = NUMEROS[unidad];
  return (
    <div className="min-w-0 flex-1">
      <label htmlFor={id} className="text-tf-micro text-muted-foreground mb-1 block">
        {rotulo}
        {numeros?.medida && ` (${numeros.medida})`}
      </label>
      {unidad === "euros" ? (
        <InputImporte
          {...comunes}
          valor={campo.valor}
          leer={importeDicho}
          onCambiar={(importe, texto) => campo.cambiar(importe ?? (texto.trim() ? undefined : null))}
          placeholder="€"
          className={CAMPO_DE_MENU}
        />
      ) : numeros ? (
        <Input
          {...comunes}
          type="number"
          min={0}
          max={numeros.tope}
          step="any"
          value={campo.valor ?? ""}
          onChange={({ target }) =>
            campo.cambiar(
              target.value === "" ? null : Math.max(0, Math.min(numeros.tope ?? Infinity, Number(target.value))),
            )
          }
          className={CAMPO_DE_MENU}
        />
      ) : (
        <Input
          {...comunes}
          type="date"
          value={campo.valor == null ? "" : diaDeNumero(campo.valor)}
          onChange={(event) => campo.cambiar(diaNumero(event.target.value))}
          aria-invalid={pasado || undefined}
          className={cn("aria-invalid:border-destructive", CAMPO_DE_MENU)}
        />
      )}
      {error && (
        <p id={`${id}-error`} className="text-tf-micro text-destructive mt-1">
          {error}
        </p>
      )}
    </div>
  );
}

/** Acotar una columna de cifras o fechas: arrastrando el reparto, con un atajo o escribiendo los extremos. */
export function EditorTramo({ mesa, m, className }: { mesa: Mesa; m: Magnitud; className?: string }) {
  const { filas, estado, filtros, hoy, filtrar } = mesa;
  const tramo = estado.filtros.tramos[m];
  const [desde, hasta] = tramo;
  const sinDato = filas.filter((fila) => fila.medidas[m] == null && pasa(fila, filtros, m)).length;
  const conservar = estado.filtros.conSinDato.includes(m);

  return (
    <div className={cn("space-y-3 px-1", className)}>
      <PerfilTramo mesa={mesa} m={m} holgado />
      <div className="flex flex-wrap gap-1.5">
        {atajosDe(m, hoy, estado.plazo).map(([nombre, atajo]) => {
          const puesto = atajo[0] === desde && atajo[1] === hasta;
          return (
            <Button
              key={nombre}
              size="xs"
              variant={puesto ? "tinted" : "quiet"}
              aria-pressed={puesto}
              className="max-md:h-11 max-md:px-3"
              onClick={() => filtrar(conTramo(estado.filtros, m, puesto ? [null, null] : atajo))}
            >
              {nombre}
            </Button>
          );
        })}
      </div>
      {/* Con `key`: lo que queda por aplicar en una columna no puede pasar a la siguiente. */}
      <div key={m} className="flex gap-2">
        <Extremo
          m={m}
          rotulo="Desde"
          mesa={mesa}
          valor={desde}
          onCambiar={(v) => filtrar(conTramo(estado.filtros, m, [v, hasta]))}
        />
        <Extremo
          m={m}
          rotulo="Hasta"
          mesa={mesa}
          valor={hasta}
          onCambiar={(v) => filtrar(conTramo(estado.filtros, m, [desde, v]))}
        />
      </div>
      {(sinDato > 0 || conservar) && (
        <label className="text-tf-meta flex cursor-pointer items-center gap-2">
          <Checkbox checked={conservar} onCheckedChange={(si) => filtrar(conSinDato(estado.filtros, m, si))} />
          {desde != null || hasta != null ? "Incluir también" : "Ver solo"} {formatNumber(sinDato)}{" "}
          {minuscula(MAGNITUD[m].vacio)}
        </label>
      )}
    </div>
  );
}
