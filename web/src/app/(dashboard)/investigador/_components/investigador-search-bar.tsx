"use client";

/**
 * La caja de consulta, arriba de la banda: una sola entrada y, debajo, con qué
 * se buscó de verdad —lo que se entendió de la frase y el ámbito aplicado.
 *
 * No hay selector de modo. Lo que se escribe siempre se busca, y si es una
 * pregunta el asistente la responde además; decidir eso antes de escribir era
 * pedirle a quien busca que conociera la pantalla.
 */

import { useRef, type FormEvent, type ReactNode } from "react";
import { ArrowRight, Search } from "lucide-react";
import { MARCO } from "@/components/layout/marco";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import type { ChipFiltro } from "../_lib/interpretacion";
import type { Filtro } from "../_lib/types";
import type { PreguntasInvestigador } from "../_hooks/use-conversacion";
import { InvestigadorLectura } from "./investigador-lectura";
import { ChipBanda, EnlaceBanda, FILA_DESLIZANTE, FilaFiltros, LADOS } from "./sobre-banda";

/** Lo que admite la búsqueda (`_MAX_Q_LEN` de `api/routes/search.py`). */
export const MAX_CONSULTA = 500;

interface Props {
  texto: string;
  onTextoChange: (texto: string) => void;
  onSubmit: (override?: string) => void;
  /** Hay una búsqueda en camino, aunque se vea la lista de antes. */
  busy: boolean;
  /** Las búsquedas recientes, al lado de un resultado por palabras; en blanco van en el papel. */
  history?: string[];
  /** Sin consulta todavía: la caja va sola, debajo de su titular. */
  enBlanco?: boolean;
  /** Empieza otra consulta. */
  onNueva: () => void;
  /** El ámbito de la barra, en palabras; vacío si no hay ninguno puesto. */
  ambito: string[];
  /** La búsqueda lo está aplicando. */
  ambitoAplicado: boolean;
  onAmbitoAplicadoChange: (aplicado: boolean) => void;
  /** Lo que la frase decía y no se aplicó porque manda el ámbito. */
  avisoAmbito?: string | null;
  /** Los filtros que salieron de la frase, uno por dimensión. */
  entendido: ChipFiltro[];
  onQuitarFiltro: (filtro: Filtro) => void;
  /** Ya se quitó alguno. */
  hayQuitados: boolean;
  /** Las palabras con las que se buscó, si no son las escritas. */
  buscadoComo?: string | null;
  /** La última búsqueda se hizo sin leer filtros en la frase. */
  talCual: boolean;
  onBuscarTalCual: () => void;
  /** Vuelve a leer la frase entera. */
  onLeerFrase: () => void;
  /** Con las preguntas encendidas, la frase la lee la IA. Sin ellas, la caja es la de siempre. */
  preguntas?: PreguntasInvestigador | null;
  /** Lo que sigue en la misma banda. */
  children?: ReactNode;
}

/** Una línea bajo la caja: qué se aplicó y cómo cambiarlo. */
function Linea({ children }: { children: ReactNode }) {
  return <div className="text-tf-body mt-2 flex flex-wrap items-center gap-x-3 gap-y-0.5">{children}</div>;
}

export function InvestigadorSearchBar({
  texto,
  onTextoChange,
  onSubmit,
  busy,
  history = [],
  enBlanco = false,
  onNueva,
  ambito,
  ambitoAplicado,
  onAmbitoAplicadoChange,
  avisoAmbito = null,
  entendido,
  onQuitarFiltro,
  hayQuitados,
  buscadoComo = null,
  talCual,
  onBuscarTalCual,
  onLeerFrase,
  preguntas = null,
  children,
}: Props) {
  const caja = useRef<HTMLInputElement>(null);
  const enviar = (evento: FormEvent<HTMLFormElement>) => {
    evento.preventDefault();
    onSubmit();
  };
  const nueva = () => {
    onNueva();
    caja.current?.focus();
  };
  const enPlazo = entendido.some((f) => f.filtro === "en_plazo");
  const enPregunta = preguntas?.modo === "pregunta";
  // La que se está viendo también es reciente, y ofrecerla no lleva a nada.
  const recientes = history.filter((consulta) => consulta !== texto.trim());

  return (
    <div className={cn(MARCO, LADOS, "pt-3 md:pt-4", enBlanco && "pb-5")}>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
        <h1 className={cn("font-display text-tf-title font-semibold", enBlanco && "basis-full")}>Investigador</h1>
        {enBlanco && (
          <h2 className="font-display text-tf-hero md:text-tf-titular [@media(max-height:52rem)]:text-tf-hero mt-1 max-w-[46rem] basis-full font-semibold text-balance">
            ¿Qué quieres encontrar en las licitaciones y sus pliegos?
          </h2>
        )}
        {/* El mismo formulario en los dos estados: si se desmontara al buscar, se perdería el foco. */}
        <form
          key="caja"
          role="search"
          onSubmit={enviar}
          className={cn(
            "flex min-w-0 gap-2 max-md:basis-full",
            enBlanco ? "mt-1 max-w-[61rem] basis-full" : "flex-1 basis-80",
          )}
        >
          <div className="relative min-w-0 flex-1">
            <Search
              className="text-rail/75 pointer-events-none absolute top-1/2 left-4 size-4.5 -translate-y-1/2"
              aria-hidden="true"
            />
            {/* El tope es el de la API: pasarlo era un 422 genérico. */}
            <Input
              ref={caja}
              data-search-input
              aria-label="Busca o pregunta"
              placeholder={
                preguntas
                  ? "Pregunta: licitaciones de SAP en defensa con una baja superior al 20 %…"
                  : "Busca o pregunta: mantenimiento SAP abiertas en Andalucía…"
              }
              value={texto}
              maxLength={MAX_CONSULTA}
              onChange={(e) => onTextoChange(e.target.value)}
              className="bg-rail-foreground text-rail text-tf-lede placeholder:text-rail/75 h-13 border-transparent pr-3 pl-11.5 focus-visible:ring-2"
            />
          </div>
          <Button
            type="submit"
            className="text-tf-lede h-13 px-6 font-semibold max-md:w-13 max-md:px-0"
            disabled={busy || !texto.trim()}
            aria-busy={busy}
          >
            <span className="max-md:sr-only">{busy ? "Buscando…" : preguntas ? "Preguntar" : "Buscar"}</span>
            <ArrowRight className="md:hidden" aria-hidden="true" />
          </Button>
        </form>
      </div>

      {preguntas ? (
        <InvestigadorLectura
          preguntas={preguntas}
          sinTexto={!texto.trim()}
          hayAmbito={ambito.length > 0}
          enBlanco={enBlanco}
          onNueva={nueva}
        />
      ) : (
        enBlanco && (
          <p className="text-tf-body text-rail-muted mt-3 max-w-[61rem] text-pretty">
            El lugar, el importe o «abiertas» se leen como filtros. Si es una pregunta, el asistente la responde y cita
            los expedientes que usa.
          </p>
        )
      )}

      {/* Lo que se leyó en la frase como filtro. Un filtro que se aplica sin
          decirlo es un resultado que falta sin explicación; por eso se enseña,
          y se quita uno a uno o todos a la vez. */}
      {!enBlanco && !enPregunta && (
        <FilaFiltros
          rotulo={entendido.length > 0 || hayQuitados ? "Entendido de tu frase" : ""}
          chips={entendido.map(({ filtro, texto: dice }) => (
            <ChipBanda key={filtro} texto={dice} onQuitar={() => onQuitarFiltro(filtro)} />
          ))}
          salidas={<EnlaceBanda onClick={nueva}>Nueva búsqueda</EnlaceBanda>}
        >
          {/* «Tal cual» deshace los filtros leídos, no la limpieza de palabras. */}
          {entendido.length > 0 && <EnlaceBanda onClick={onBuscarTalCual}>Buscar el texto tal cual</EnlaceBanda>}
          {hayQuitados && <EnlaceBanda onClick={onLeerFrase}>Recuperar los quitados</EnlaceBanda>}
          {talCual && (
            <>
              <span className="text-tf-body">Buscando el texto tal cual, sin leer filtros en la frase.</span>
              <EnlaceBanda onClick={onLeerFrase}>Volver a leerlos</EnlaceBanda>
            </>
          )}
        </FilaFiltros>
      )}
      {/* Con qué palabras se buscó: las de petición («puedes mirar…») y las que
          eran filtros no se buscan, y sin decirlo una lista vacía no se explica. */}
      {(buscadoComo || enPlazo) && (
        <Linea>
          {buscadoComo && <span>Se buscó «{buscadoComo}»</span>}
          {enPlazo && <span>«En plazo» deja fuera lo que no publica su fecha límite.</span>}
        </Linea>
      )}
      {/* El ámbito de la barra, a la vista y con su salida al lado: también
          cuando no se aplica, porque la barra lo sigue enseñando puesto. */}
      {ambito.length > 0 && !enPregunta && (
        <Linea>
          <span>
            {ambitoAplicado ? `Tu ámbito está aplicado: ${ambito.join(", ")}.` : "Tu ámbito no está aplicado."}
          </span>
          <EnlaceBanda onClick={() => onAmbitoAplicadoChange(!ambitoAplicado)}>
            {ambitoAplicado ? "Buscar sin el ámbito" : "Aplicarlo"}
          </EnlaceBanda>
          {avisoAmbito && <span>{avisoAmbito}</span>}
        </Linea>
      )}
      {!enBlanco && !enPregunta && recientes.length > 0 && (
        <div role="group" aria-label="Búsquedas recientes" className={cn(FILA_DESLIZANTE, "mt-2 gap-5")}>
          <span className="text-tf-body text-rail-muted flex-none" aria-hidden="true">
            Recientes
          </span>
          {recientes.map((consulta) => (
            <EnlaceBanda key={consulta} onClick={() => onSubmit(consulta)} className="max-w-64 flex-none">
              <span className="truncate">{consulta}</span>
            </EnlaceBanda>
          ))}
        </div>
      )}
      {children}
    </div>
  );
}
