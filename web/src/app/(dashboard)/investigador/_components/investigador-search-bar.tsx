"use client";

/**
 * Caja de consulta: una sola entrada, las búsquedas recientes y, debajo, con
 * qué se buscó de verdad —el ámbito aplicado y lo que se entendió de la frase.
 *
 * No hay selector de modo. Lo que se escribe siempre se busca, y si es una
 * pregunta el asistente la responde además; decidir eso antes de escribir era
 * pedirle a quien busca que conociera la pantalla. Las búsquedas recientes son
 * botones de verdad, no `Badge` con `role="button"`.
 */

import { useRef, type FormEvent, type ReactNode } from "react";
import { Search, X } from "lucide-react";
import { ROTULO_DATO, Panel } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { ChipFiltro } from "../_lib/interpretacion";
import type { Filtro } from "../_lib/types";
import type { PreguntasInvestigador } from "../_hooks/use-conversacion";
import { InvestigadorLectura } from "./investigador-lectura";

/** Lo que admite la búsqueda (`_MAX_Q_LEN` de `api/routes/search.py`). */
export const MAX_CONSULTA = 500;

interface Props {
  texto: string;
  onTextoChange: (texto: string) => void;
  onSubmit: (override?: string) => void;
  /** Hay una búsqueda en camino, aunque se vea la lista de antes. */
  busy: boolean;
  history: string[];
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
  /** El pie del panel: ejemplos o asistente, y las opciones avanzadas. */
  children?: ReactNode;
}

/** Una línea bajo la caja: un rótulo y lo que se aplicó. */
function Linea({ children }: { children: ReactNode }) {
  return <div className="mt-3 flex flex-wrap items-center gap-1.5">{children}</div>;
}

export function InvestigadorSearchBar({
  texto,
  onTextoChange,
  onSubmit,
  busy,
  history,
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
  const enPlazo = entendido.some((f) => f.filtro === "en_plazo");

  return (
    <Panel>
      <form role="search" onSubmit={enviar} className="flex gap-2">
        <div className="relative min-w-0 flex-1">
          <Search
            className="text-muted-foreground pointer-events-none absolute top-1/2 left-3.5 size-4 -translate-y-1/2"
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
            className="h-12 pl-10"
          />
        </div>
        <Button type="submit" size="lg" className="h-12 px-5 sm:px-8" disabled={busy || !texto.trim()} aria-busy={busy}>
          {busy ? "Buscando…" : preguntas ? "Preguntar" : "Buscar"}
        </Button>
      </form>

      {preguntas && (
        <InvestigadorLectura
          preguntas={preguntas}
          sinTexto={!texto.trim()}
          hayAmbito={ambito.length > 0}
          onNueva={() => {
            preguntas.nueva();
            caja.current?.focus();
          }}
        />
      )}

      {history.length > 0 && (
        <div role="group" aria-label="Búsquedas recientes" className="mt-3 flex flex-wrap items-center gap-1.5">
          <span className={ROTULO_DATO} aria-hidden="true">
            Recientes
          </span>
          {history.map((h) => (
            <Button
              key={h}
              type="button"
              variant="secondary"
              size="sm"
              onClick={() => onSubmit(h)}
              className="max-w-full"
            >
              <span className="truncate">{h}</span>
            </Button>
          ))}
        </div>
      )}

      {/* El ámbito de la barra, a la vista y con su salida al lado: también
          cuando no se aplica, porque la barra lo sigue enseñando puesto. */}
      {ambito.length > 0 && preguntas?.modo !== "pregunta" && (
        <Linea>
          <span className={ROTULO_DATO}>{ambitoAplicado ? "Ámbito aplicado" : "Ámbito sin aplicar"}</span>
          {ambitoAplicado &&
            ambito.map((f) => (
              <Badge key={f} variant="outline" size="sm">
                {f}
              </Badge>
            ))}
          <Button type="button" variant="ghost" size="sm" onClick={() => onAmbitoAplicadoChange(!ambitoAplicado)}>
            {ambitoAplicado ? "Buscar sin el ámbito" : "Aplicarlo"}
          </Button>
          {avisoAmbito && <span className="text-tf-meta text-muted-foreground">{avisoAmbito}</span>}
        </Linea>
      )}

      {/* Lo que se leyó en la frase como filtro. Un filtro que se aplica sin
          decirlo es un resultado que falta sin explicación; por eso se enseña,
          y se quita uno a uno o todos a la vez. */}
      {(entendido.length > 0 || buscadoComo || hayQuitados) && (
        <Linea>
          <span className={ROTULO_DATO}>Entendido de tu frase</span>
          {/* Con qué palabras se buscó: las de petición («puedes mirar…») y
              las que eran filtros no se buscan, y sin decirlo una lista vacía
              no se explica. */}
          {buscadoComo && (
            <Badge variant="outline" size="sm">
              Se buscó «{buscadoComo}»
            </Badge>
          )}
          {entendido.map(({ filtro, texto: dice }) => (
            <Button
              key={filtro}
              type="button"
              variant="tinted"
              size="sm"
              onClick={() => onQuitarFiltro(filtro)}
              aria-label={`Quitar el filtro «${dice}»`}
              className="max-w-full"
            >
              <span className="truncate">{dice}</span>
              <X aria-hidden="true" />
            </Button>
          ))}
          {/* «Tal cual» deshace los filtros leídos, no la limpieza de palabras. */}
          {entendido.length > 0 && (
            <Button type="button" variant="ghost" size="sm" onClick={onBuscarTalCual}>
              Buscar el texto tal cual
            </Button>
          )}
          {hayQuitados && (
            <Button type="button" variant="ghost" size="sm" onClick={onLeerFrase}>
              Recuperar los quitados
            </Button>
          )}
          {enPlazo && (
            <span className="text-tf-meta text-muted-foreground">
              «En plazo» deja fuera lo que no publica su fecha límite.
            </span>
          )}
        </Linea>
      )}
      {talCual && (
        <Linea>
          <span className="text-tf-meta text-muted-foreground">
            Buscando el texto tal cual, sin leer filtros en la frase.
          </span>
          <Button type="button" variant="ghost" size="sm" onClick={onLeerFrase}>
            Volver a leerlos
          </Button>
        </Linea>
      )}
      {children}
    </Panel>
  );
}
