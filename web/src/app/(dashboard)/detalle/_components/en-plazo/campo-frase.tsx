"use client";

import { useId, useMemo, useState } from "react";
import { CornerDownLeft, Search } from "lucide-react";
import { DIMENSIONES, MAX_TEXTO, SIN_DATO } from "../../_lib/en-plazo/filtros";
import { leerFrase, sumarLectura, terminosDe } from "../../_lib/en-plazo/frase";
import { trozos } from "../../_lib/en-plazo/titular";
import type { Mesa } from "../../_hooks/use-mesa";

const EJEMPLOS = [
  "SAP en Madrid de más de 100 mil",
  "calientes que cierran en 15 días",
  "ciberseguridad sin Cataluña",
  "mantenimiento de aplicaciones",
];

/**
 * Escribir el filtro en vez de montarlo. Mientras se escribe dice qué ha entendido y qué
 * va a buscar como texto; al pulsar Intro se suma a los filtros que hubiera.
 */
export function CampoFrase({ mesa }: { mesa: Mesa }) {
  const { todas, rotulo, hoy, estado, filtrar } = mesa;
  const [frase, setFrase] = useState("");
  const [abierto, setAbierto] = useState(false);
  const id = useId();
  const terminos = useMemo(
    () =>
      DIMENSIONES.flatMap((d) => {
        const valores = new Set(todas.flatMap((fila) => fila.valores[d]));
        valores.delete(SIN_DATO);
        return terminosDe(
          d,
          [...valores].map((valor) => ({ valor, nombre: rotulo(d, valor) })),
        );
      }),
    [todas, rotulo],
  );
  const escrito = frase.trim();
  const lectura = useMemo(() => leerFrase(escrito, terminos, hoy), [escrito, terminos, hoy]);
  const entendido = trozos({ ...lectura.filtros, q: "" }, rotulo, hoy);

  const aplicar = (texto: string) => {
    filtrar(sumarLectura(estado.filtros, leerFrase(texto, terminos, hoy)));
    setFrase("");
    setAbierto(false);
  };

  /** Para el campo y lo que se despliega: salir de los dos, o Escape, lo cierra. */
  const cierra = {
    onBlur: (event: React.FocusEvent<HTMLInputElement | HTMLButtonElement>) => {
      if (!event.currentTarget.form?.contains(event.relatedTarget)) setAbierto(false);
    },
    onKeyDown: (event: React.KeyboardEvent) => {
      if (event.key !== "Escape" || !abierto) return;
      event.preventDefault();
      setAbierto(false);
    },
  };

  return (
    <form
      role="search"
      className="relative min-w-0 flex-1 md:max-w-[35rem] md:min-w-40"
      onSubmit={(event) => {
        event.preventDefault();
        if (escrito) aplicar(escrito);
      }}
    >
      <Search aria-hidden="true" className="text-rail absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2" />
      <input
        {...cierra}
        type="search"
        data-search-input
        maxLength={MAX_TEXTO}
        value={frase}
        disabled={mesa.cargando}
        onFocus={() => setAbierto(true)}
        onChange={(event) => {
          setFrase(event.target.value);
          setAbierto(true);
        }}
        aria-label="Filtrar escribiendo"
        aria-describedby={abierto && escrito ? id : undefined}
        placeholder="Escríbelo: SAP en Madrid"
        className="text-campo md:text-tf-body bg-rail-foreground text-rail placeholder:text-rail/75 focus-visible:ring-ring h-11 w-full truncate rounded-md pr-3 pl-9 focus-visible:ring-2 focus-visible:outline-none md:h-9"
      />
      {abierto && (
        <div
          id={id}
          className="bg-popover text-popover-foreground border-divider text-tf-body absolute inset-x-0 top-full z-30 mt-1 rounded-xl border p-2 shadow-md"
        >
          {escrito ? (
            <div className="space-y-1.5 px-2 py-1">
              {entendido.length > 0 && (
                <p>
                  <span className="text-muted-foreground">Entiendo: </span>
                  {entendido.map(({ union, texto }) => `${union} ${texto}`.trim()).join(", ")}
                </p>
              )}
              {lectura.filtros.q && (
                <p>
                  <span className="text-muted-foreground">Busco el texto: </span>«{lectura.filtros.q}»
                </p>
              )}
              <button
                {...cierra}
                type="submit"
                className="text-primary text-tf-meta tf-pressable flex min-h-6 items-center gap-1.5 font-medium max-md:min-h-11"
              >
                <CornerDownLeft aria-hidden="true" className="h-3.5 w-3.5" />
                Filtrar
              </button>
            </div>
          ) : (
            <>
              <p className="text-muted-foreground text-tf-meta px-2 pb-1">Por ejemplo</p>
              {EJEMPLOS.map((ejemplo) => (
                <button
                  {...cierra}
                  key={ejemplo}
                  type="button"
                  onClick={() => aplicar(ejemplo)}
                  className="hover:bg-accent block min-h-8 w-full rounded-md px-2 text-left transition-colors max-md:min-h-11"
                >
                  {ejemplo}
                </button>
              ))}
            </>
          )}
        </div>
      )}
    </form>
  );
}
