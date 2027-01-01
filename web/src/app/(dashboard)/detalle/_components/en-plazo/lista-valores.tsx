"use client";

import { useId, useMemo, useState } from "react";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Pista } from "@/components/ui/pista";
import { cn, foldText, formatNumber } from "@/lib/utils";
import { DIMENSION } from "../../_lib/en-plazo/catalogo";
import { conValor, type Dimension } from "../../_lib/en-plazo/filtros";
import { cuantas } from "../../_lib/en-plazo/orden";
import { valoresDe } from "../../_lib/en-plazo/repartos";
import { enFrase } from "../../_lib/en-plazo/titular";
import type { Mesa } from "../../_hooks/use-mesa";
import { CAMPO_DE_MENU } from "./columnas";

/** Hay más de quinientos órganos: a partir de aquí se busca, no se recorre. */
const TOPE = 60;
/** Con menos, el buscador sobra. */
const CON_BUSCADOR = 8;
/** Con más letras puede no caber, y lleva una pista con el nombre entero. */
const LARGO = 24;

/**
 * Todos los valores de una columna, para elegir los que se quieren dentro y los que no.
 * El orden es el del total y no cambia al marcar: el siguiente sigue donde estaba.
 */
export function ListaValores({ mesa, d, className }: { mesa: Mesa; d: Dimension; className?: string }) {
  const { todas, casan, filtros, rotulo, filtrar, estado } = mesa;
  const [buscado, setBuscado] = useState("");
  const base = useId();
  const valores = useMemo(() => valoresDe(todas, filtros, d, casan), [todas, filtros, d, casan]);
  const encajan = useMemo(() => {
    const texto = foldText(buscado.trim());
    return texto ? valores.filter(({ valor }) => foldText(rotulo(d, valor)).includes(texto)) : valores;
  }, [valores, buscado, rotulo, d]);

  return (
    <div className={cn("min-w-0", className)}>
      {valores.length > CON_BUSCADOR && (
        <Input
          type="search"
          value={buscado}
          onChange={(event) => setBuscado(event.target.value)}
          placeholder="Buscar en la lista"
          aria-label={`Buscar en ${enFrase(d)}`}
          className={cn("mb-1", CAMPO_DE_MENU)}
        />
      )}
      {/* El alto deja media fila a la vista: se nota que la lista sigue. */}
      <ul className="max-h-[19rem] overflow-y-auto max-md:max-h-none">
        {encajan.slice(0, TOPE).map(({ valor, n, dentro, fuera }, i) => {
          const nombre = rotulo(d, valor);
          return (
            <li key={valor} className="hover:bg-accent flex items-center gap-2 rounded-md pr-1 pl-2">
              <Checkbox
                id={`${base}-${i}`}
                aria-label={`${nombre}, ${cuantas(n)}`}
                checked={dentro}
                onCheckedChange={() => filtrar(conValor(estado.filtros, d, valor, "alterna"))}
              />
              <Pista contenido={nombre.length > LARGO && nombre}>
                <label
                  htmlFor={`${base}-${i}`}
                  className={cn(
                    "text-tf-body min-w-0 flex-1 cursor-pointer py-1.5 max-md:py-3",
                    fuera && "text-muted-foreground line-through",
                  )}
                >
                  {/* El recorte, dentro del relleno: con él en la misma caja asoma la tercera línea. */}
                  <span className={DIMENSION[d].largos ? "line-clamp-2 leading-snug" : "block truncate"}>{nombre}</span>
                </label>
              </Pista>
              <span className={cn("tf-tnum text-tf-meta", n ? "text-muted-foreground" : "text-muted-foreground/60")}>
                {formatNumber(n)}
              </span>
              <button
                type="button"
                aria-pressed={fuera}
                aria-label={fuera ? `Dejar de excluir ${nombre}` : `Excluir ${nombre}`}
                onClick={() => filtrar(conValor(estado.filtros, d, valor, "excluye"))}
                className={cn(
                  "tf-pressable text-tf-micro h-6 flex-none rounded-sm px-1.5 font-medium max-md:h-11",
                  fuera
                    ? "bg-foreground text-background"
                    : "text-muted-foreground hover:bg-secondary hover:text-foreground",
                )}
              >
                {fuera ? "Fuera" : "Excluir"}
              </button>
            </li>
          );
        })}
      </ul>
      {encajan.length > TOPE && (
        <p className="text-tf-meta text-muted-foreground px-2 pt-1.5">
          Hay {formatNumber(encajan.length - TOPE)} más. Escribe arriba para encontrarlos.
        </p>
      )}
      {encajan.length === 0 && (
        <p className="text-tf-meta text-muted-foreground px-2 py-2">Ninguno contiene «{buscado.trim()}».</p>
      )}
    </div>
  );
}
