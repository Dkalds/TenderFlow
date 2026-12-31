"use client";

/** Un campo de búsqueda sobre la banda, con sus resultados debajo: abiertas en «Qué busco», empresas la primera vez. */

import { type KeyboardEvent, type ReactNode, useRef } from "react";
import { Search } from "lucide-react";
import { ETIQUETA_CAMPO } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

export interface Resultado {
  id: string;
  titulo: ReactNode;
  detalle: ReactNode;
}

export function BuscadorDeBanda({
  id,
  etiqueta,
  placeholder,
  texto,
  onTexto,
  resultados,
  abierto,
  error,
  vacio,
  onElegir,
}: {
  id: string;
  etiqueta: string;
  placeholder: string;
  texto: string;
  onTexto: (texto: string) => void;
  /** Sin ellos, se está buscando. */
  resultados: readonly Resultado[] | undefined;
  abierto: boolean;
  error: unknown;
  vacio: string;
  onElegir: (id: string) => void;
}) {
  const campo = useRef<HTMLInputElement>(null);
  const cerrarConEscape = (e: KeyboardEvent) => {
    if (e.key !== "Escape") return;
    onTexto("");
    // Los resultados desaparecen: el foco no puede quedarse en uno.
    campo.current?.focus();
  };
  return (
    <search className="relative w-full max-w-100 min-w-0">
      <label htmlFor={id} className={ETIQUETA_CAMPO}>
        {etiqueta}
      </label>
      <div className="relative mt-1.5">
        <Search
          className="text-rail-muted pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2"
          aria-hidden="true"
        />
        <Input
          ref={campo}
          id={id}
          onKeyDown={cerrarConEscape}
          type="search"
          autoComplete="off"
          placeholder={placeholder}
          value={texto}
          onChange={(e) => onTexto(e.target.value)}
          className="border-rail-line bg-rail-hover h-10 pl-9"
        />
      </div>
      {abierto && (
        <div className="border-border bg-popover absolute top-full right-0 left-0 z-20 mt-1 rounded-md border p-1 shadow-md">
          {resultados?.length ? (
            <ul aria-label="Resultados">
              {resultados.map((r) => (
                <li key={r.id}>
                  <button
                    type="button"
                    onClick={() => onElegir(r.id)}
                    onKeyDown={cerrarConEscape}
                    className="hover:bg-accent focus-visible:bg-accent w-full cursor-pointer rounded-sm px-2.5 py-2 text-left"
                  >
                    <span className="text-tf-body block truncate font-semibold">{r.titulo}</span>
                    <span className="text-tf-meta text-muted-foreground block truncate">{r.detalle}</span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p role="status" className={cn("text-tf-meta px-2.5 py-2", Boolean(error) && "text-destructive")}>
              {error ? "No se pudo buscar. Vuelve a intentarlo." : resultados ? vacio : "Buscando…"}
            </p>
          )}
        </div>
      )}
    </search>
  );
}
