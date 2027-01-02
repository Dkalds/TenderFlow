"use client";

import { useEffect, useId, useMemo, useRef, useState } from "react";
import { CornerDownLeft, Search } from "lucide-react";
import { useDebounce } from "@/hooks/use-debounce";
import { useMetaFilters, type MetaFilters } from "@/hooks/use-meta-filters";
import type { Plazo } from "@/lib/plazo-licitaciones";
import { aplica, DIMENSION } from "../../_lib/en-plazo/catalogo";
import { EJEMPLOS } from "../../_lib/en-plazo/ejemplos";
import { conPlazo } from "../../_lib/en-plazo/estado";
import { DIMENSIONES, pasa, SIN_DATO, sinColumnas, type Dimension, type Filtros } from "../../_lib/en-plazo/filtros";
import { escribirFiltros, MAX_TEXTO } from "../../_lib/en-plazo/filtros-url";
import { leerFrase, sumarLectura } from "../../_lib/en-plazo/frase";
import { cuantas } from "../../_lib/en-plazo/orden";
import { completar, juntarTerminos, terminosDe, type Propuesta, type Termino } from "../../_lib/en-plazo/terminos";
import { NOMBRE_COLUMNA, trozos } from "../../_lib/en-plazo/titular";
import { useCasan } from "../../_hooks/use-en-plazo";
import type { Mesa } from "../../_hooks/use-mesa";
import { enfocarTitular } from "./titular";

/** Lo que se puede pedir aunque hoy no haya ninguna: «negociado» no es un texto que buscar, es un filtro a cero. */
const DEL_CATALOGO: Partial<Record<Dimension, (meta: MetaFilters) => readonly string[]>> = {
  ccaa: (meta) => meta.ccaa,
  provincia: (meta) => (meta.provincia ?? []).map(({ nombre }) => nombre),
  tipo: (meta) => (meta.tipo_contrato ?? []).map(({ codigo }) => codigo),
  procedimiento: (meta) => (meta.procedimiento ?? []).map(({ codigo }) => codigo),
};

const claveDe = ({ d, valor }: { d: Dimension; valor: string }) => `${d}:${valor}`;

/** Los nombres que entiende el campo y cuántas de las licitaciones que se enseñan hay de cada uno. */
function useTerminos({ todas, rotulo, comunidadDe, estado: { plazo } }: Mesa) {
  const meta = useMetaFilters().data;
  return useMemo(() => {
    const peso = new Map<string, number>();
    const terminos = DIMENSIONES.filter((d) => DIMENSION[d].seEscribe && aplica(d, plazo)).flatMap((d): Termino[] => {
      const suyos = new Map<string, number>();
      for (const fila of todas) for (const valor of fila.valores[d]) suyos.set(valor, (suyos.get(valor) ?? 0) + 1);
      for (const [valor, n] of suyos) peso.set(claveDe({ d, valor }), n);
      const valores = new Set([...((meta && DEL_CATALOGO[d]?.(meta)) ?? []), ...suyos.keys()]);
      valores.delete(SIN_DATO);
      // «Madrid» es la comunidad, que trae también las que no dicen su provincia: dos propuestas iguales sobran.
      if (d === "provincia") for (const [suya, comunidad] of comunidadDe) if (suya === comunidad) valores.delete(suya);
      return terminosDe(
        d,
        [...valores].map((valor) => ({ valor, nombre: rotulo(d, valor) })),
      );
    });
    return { terminos, pesoDe: (termino: Termino) => peso.get(claveDe(termino)) ?? 0 };
  }, [todas, rotulo, comunidadDe, meta, plazo]);
}

/** Con menos letras casa media lista, y no dice nada. */
const MINIMO_TEXTO = 3;

/** Cuántas dejarían estos filtros. El texto lo cuenta el servidor, al dejar de escribir; mientras no se sabe, `null`. */
function useCuantasDejan({ todas, estado, cargando }: Mesa, filtros: Filtros, activo: boolean): number | null {
  const q = useDebounce(activo ? filtros.q : "", 400);
  const buscable = q.length >= MINIMO_TEXTO;
  const { etiqueta } = filtros;
  // Sin nada nuevo que buscar se pide lo que ya tiene la lista.
  const texto = useCasan({ q: buscable ? q : estado.filtros.q, etiqueta }, estado.plazo);
  const casan = useMemo(() => (texto.data ? new Set(texto.data) : null), [texto.data]);
  return useMemo(() => {
    if (!activo || cargando) return null;
    const busca = Boolean(filtros.q || etiqueta);
    const pedido = filtros.q === (buscable ? q : estado.filtros.q);
    if (busca && (!casan || !pedido || texto.isPlaceholderData)) return null;
    return todas.filter((fila) => (!busca || casan!.has(fila.id)) && pasa(fila, filtros)).length;
  }, [activo, cargando, filtros, etiqueta, buscable, q, estado.filtros.q, casan, texto.isPlaceholderData, todas]);
}

type TeclaDelCampo = React.KeyboardEvent<HTMLInputElement | HTMLButtonElement>;

/** Las flechas van del campo a lo que se despliega y de vuelta. */
function conFlechas(event: TeclaDelCampo) {
  const paso = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  const formulario = event.currentTarget.form;
  if (!paso || !formulario) return;
  // También en los extremos: sin atender, la flecha recorrería la tabla de debajo.
  event.preventDefault();
  const paradas = [...formulario.querySelectorAll<HTMLElement>("input, [data-opcion]")];
  paradas[paradas.indexOf(event.currentTarget) + paso]?.focus();
}

const OPCION =
  "hover:bg-rail/10 focus-visible:bg-rail/10 flex min-h-8 w-full items-center gap-3 rounded-md px-2 text-left transition-colors max-md:min-h-11";

/**
 * Escribir el filtro en vez de montarlo. Mientras se escribe completa los nombres, dice
 * qué ha entendido, qué va a buscar como texto y cuántas quedarían; al pulsar Intro se
 * suma a los filtros que hubiera.
 */
export function CampoFrase({ mesa }: { mesa: Mesa }) {
  const { rotulo, hoy, estado, filtrar, rectificar, comunidadDe, retomado, faltan, sobrantes } = mesa;
  const { plazo } = estado;
  const [frase, setFrase] = useState("");
  const [abierto, setAbierto] = useState(false);
  const campo = useRef<HTMLInputElement>(null);
  const id = useId();
  const { terminos, pesoDe } = useTerminos(mesa);
  const escrito = frase.trim();
  const lectura = useMemo(() => leerFrase(escrito, terminos, hoy, plazo), [escrito, terminos, hoy, plazo]);
  const entendido = [
    ...(lectura.plazo ? [{ union: "", texto: lectura.plazo }] : []),
    ...trozos({ ...lectura.filtros, q: "" }, rotulo, hoy, comunidadDe, lectura.plazo ?? plazo),
  ];
  const propuestas = useMemo(
    () => (abierto ? completar(frase, terminos, pesoDe) : []),
    [abierto, frase, terminos, pesoDe],
  );
  const [corrige, setCorrige] = useState(false);
  // El texto que se está corrigiendo se va aunque lo nuevo ya no sea un texto: «salesfroce» pasa a ser la tecnología Salesforce.
  const base = useMemo(() => (corrige ? { ...estado.filtros, q: "" } : estado.filtros), [corrige, estado.filtros]);
  const deja = useMemo(
    () => sinColumnas(sumarLectura(base, lectura), [...faltan, ...sobrantes]),
    [base, lectura, faltan, sobrantes],
  );
  // Si pide las de otro plazo, no están aquí para contarlas.
  const enEste = (lectura.plazo ?? plazo) === plazo;
  const n = useCuantasDejan(mesa, deja, abierto && escrito !== "" && enEste);

  // El texto buscado vuelve al campo para corregirlo, en vez de escribirlo otra vez entero.
  const [vez, setVez] = useState(retomado.vez);
  if (vez !== retomado.vez) {
    setVez(retomado.vez);
    setFrase(retomado.texto);
    setCorrige(true);
    setAbierto(true);
  }
  const atendida = useRef(retomado.vez);
  useEffect(() => {
    if (atendida.current === retomado.vez) return;
    atendida.current = retomado.vez;
    campo.current?.focus();
  }, [retomado.vez]);

  /** Una frase que pide las de otro plazo, a la espera de sus nombres: entre las abiertas nadie ha ganado nada. */
  const aMedias = useRef<{ texto: string; plazo: Plazo; sobre: Filtros; ya: Termino[]; puestos?: string } | null>(null);
  useEffect(() => {
    const frase = aMedias.current;
    if (frase?.plazo !== plazo) return;
    const puestos = JSON.stringify(escribirFiltros(estado.filtros));
    frase.puestos ??= puestos;
    // Si mientras llegaban se ha tocado algún filtro, manda lo último.
    if (frase.puestos !== puestos) aMedias.current = null;
    else if (!mesa.cargando && mesa.error == null) {
      aMedias.current = null;
      // Con los nombres de antes también: un órgano sin ninguna cerrada sigue siendo ese órgano.
      const lectura = leerFrase(frase.texto, juntarTerminos(frase.ya, terminos), hoy, plazo);
      rectificar(sumarLectura(frase.sobre, lectura));
    }
  }, [plazo, mesa.cargando, mesa.error, estado.filtros, terminos, hoy, rectificar]);

  const aplicar = (texto: string) => {
    // Lo que se ha pulsado desaparece con el desplegable.
    if (document.activeElement !== campo.current) enfocarTitular();
    const leida = leerFrase(texto, terminos, hoy, plazo);
    const sobre = conPlazo({ ...estado, filtros: base }, leida.plazo ?? plazo, hoy).filtros;
    aMedias.current = leida.plazo && leida.plazo !== plazo ? { texto, plazo: leida.plazo, sobre, ya: terminos } : null;
    filtrar(sumarLectura(base, leida), leida.plazo ?? undefined);
    setFrase("");
    setCorrige(false);
    setAbierto(false);
  };
  const completarCon = ({ d, valor, desde }: Propuesta) => {
    setFrase(`${frase.normalize("NFC").slice(0, desde)}${rotulo(d, valor)} `);
    campo.current?.focus();
  };

  /** Para el campo y lo que se despliega: salir de los dos, o Escape, lo cierra. */
  const cierra = {
    // Explícito por Safari, que sin él no da el foco a un botón al pulsarlo: se cerraría antes de atender el clic.
    tabIndex: 0,
    onBlur: (event: React.FocusEvent<HTMLInputElement | HTMLButtonElement>) => {
      if (event.currentTarget.form?.contains(event.relatedTarget)) return;
      setAbierto(false);
      if (!escrito) setCorrige(false);
    },
    onKeyDown: (event: TeclaDelCampo) => {
      conFlechas(event);
      if (event.key !== "Escape" || !abierto) return;
      event.preventDefault();
      campo.current?.focus();
      setAbierto(false);
    },
  };

  return (
    <form
      role="search"
      className="relative min-w-0 flex-1 md:max-w-[35rem] md:min-w-40"
      onSubmit={(event) => {
        event.preventDefault();
        // Vaciar el texto que se estaba corrigiendo lo quita.
        if (escrito || corrige) aplicar(escrito);
      }}
    >
      {/* Lo que se despliega no se anuncia solo: el foco sigue en el campo. */}
      <span role="status" className="sr-only">
        {abierto &&
          escrito &&
          [
            propuestas.length > 0 && cuantas(propuestas.length, "propuesta", "propuestas"),
            n != null && `${n === 1 ? "quedaría" : "quedarían"} ${cuantas(n)}`,
          ]
            .filter(Boolean)
            .join(", ")}
      </span>
      <Search aria-hidden="true" className="text-rail absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2" />
      <input
        {...cierra}
        ref={campo}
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
        autoComplete="off"
        aria-label="Filtrar escribiendo"
        aria-describedby={abierto && escrito ? id : undefined}
        placeholder="Escríbelo: SAP en Madrid"
        // El campo es claro en los dos temas: sin `color-scheme`, el aspa del navegador saldría blanca sobre blanco.
        className="text-campo md:text-tf-body bg-rail-foreground text-rail placeholder:text-rail/75 focus-visible:ring-ring h-11 w-full truncate rounded-md pr-3 pl-9 [color-scheme:light] focus-visible:ring-2 focus-visible:outline-none md:h-9"
      />
      {abierto && (
        // La misma superficie que el campo del que sale, no otro trozo de banda.
        <div className="bg-rail-foreground text-rail text-tf-body absolute inset-x-0 top-full z-30 mt-1 rounded-xl p-2 shadow-md [--ring:var(--rail)]">
          {escrito ? (
            <>
              {propuestas.map((propuesta) => (
                <button
                  {...cierra}
                  key={claveDe(propuesta)}
                  type="button"
                  data-opcion
                  onClick={() => completarCon(propuesta)}
                  className={OPCION}
                >
                  <span className="min-w-0 flex-1 truncate">{rotulo(propuesta.d, propuesta.valor)}</span>
                  <span className="text-rail/75 text-tf-meta flex-none">{NOMBRE_COLUMNA[propuesta.d]}</span>
                </button>
              ))}
              <div
                id={id}
                className={propuestas.length ? "border-rail/15 mt-1 space-y-1 border-t px-2 pt-2" : "space-y-1 px-2"}
              >
                {entendido.length > 0 && (
                  <p>
                    <span className="text-rail/75">Entiendo: </span>
                    {entendido.map(({ union, texto }) => `${union} ${texto}`.trim()).join(", ")}
                  </p>
                )}
                {lectura.filtros.q && (
                  <p>
                    {/* Las de otro plazo traen otros nombres: qué es se sabrá cuando lleguen. */}
                    <span className="text-rail/75">Busco {enEste ? "el texto" : `entre las ${lectura.plazo}`}: </span>«
                    {lectura.filtros.q}»
                  </p>
                )}
              </div>
              <button
                {...cierra}
                type="submit"
                data-opcion
                className="bg-rail text-rail-foreground tf-pressable mt-2 flex min-h-8 w-full items-center gap-2 rounded-md px-3 font-medium max-md:min-h-11"
              >
                <CornerDownLeft aria-hidden="true" className="h-3.5 w-3.5" />
                <span className="tf-tnum">{n == null ? "Filtrar" : `Filtrar · ${cuantas(n)}`}</span>
              </button>
            </>
          ) : (
            <>
              <p className="text-rail/75 text-tf-meta px-2 pb-1">Por ejemplo</p>
              {EJEMPLOS.map((ejemplo) => (
                <button
                  {...cierra}
                  key={ejemplo}
                  type="button"
                  data-opcion
                  onClick={() => aplicar(ejemplo)}
                  className={OPCION}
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
