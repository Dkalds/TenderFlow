"use client";

/**
 * La búsqueda por palabras. En la banda, cuántos anuncios hay y en qué páginas de los pliegos está
 * lo buscado; en el papel, por qué camino llegaron, en qué orden y qué se puede hacer con ellos
 * (exportarlos, o convertir la búsqueda en una alerta de Mi Watchlist).
 */

import { useState, type ReactNode } from "react";
import { PanelEmpty } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { agrupar, encabezado } from "../_lib/grupos";
import type { AlertaDeBusqueda } from "../_lib/interpretacion";
import type { PaginasPliego } from "../_lib/mural";
import { sourceHint, sourceLabel } from "../_lib/source-label";
import type { Interpretacion, Orden, SearchResult } from "../_lib/types";
import type { ExpedienteMarcado } from "../_hooks/use-investigador";
import { EstadoBanda } from "./estado-banda";
import { InvestigadorError, InvestigadorSkeleton } from "./investigador-feedback";
import { InvestigadorResultCard } from "./investigador-result-card";
import { MuralPliegos } from "./mural-pliegos";
import { ID_TITULAR, Titulo, useAncho } from "./respuesta-comun";
import { HerramientasResultados } from "./resultados-herramientas";
import { Banda, LADOS } from "./sobre-banda";

interface Props {
  /** `null` mientras llega la primera respuesta, o si falló. */
  results: SearchResult[] | null;
  /** En qué páginas de sus pliegos está lo buscado, de los primeros que lo dicen ahí. */
  pliegos?: readonly PaginasPliego[];
  error?: unknown;
  onRetry?: () => void;
  /** Anuncios con todas las palabras, estén o no en la lista; `null` si no se contó. */
  total: number | null;
  interpretacion: Interpretacion | null;
  /** `source` de la respuesta, no del resultado: llega una por búsqueda. */
  source: string | null;
  orden: Orden;
  onOrdenar: (orden: Orden) => void;
  /** «Nueva regla» de Mi Watchlist con esta búsqueda ya puesta, y lo que no cabe en ella. */
  alerta: AlertaDeBusqueda;
  /** La frase traía filtros y se aplicaron: sin resultados, puede ser por eso. */
  hayFiltrosEntendidos: boolean;
  /** El ámbito de la barra está acotando la búsqueda. */
  hayAmbito: boolean;
  onBuscarTalCual: () => void;
  onBuscarSinAmbito: () => void;
  seleccion: ExpedienteMarcado[];
  seleccionLlena: boolean;
  onAlternar: (result: SearchResult) => void;
  /** La búsqueda tenía más de los que se enseñan. */
  hayMas?: boolean;
  /** Pide la siguiente tanda; sin él, no hay más que pedir aquí. */
  onMostrarMas?: (() => void) | null;
  /** La siguiente tanda, o la lista en otro orden, está en camino. */
  cargandoMas?: boolean;
}

/** La tarjeta de un expediente, a la vista y con el foco. */
function irATarjeta(id: string) {
  const tarjeta = document.querySelector<HTMLElement>(`[data-expediente="${CSS.escape(id)}"]`);
  tarjeta?.scrollIntoView({ block: "center" });
  tarjeta?.focus({ preventScroll: true });
}

export function InvestigadorResults({ results, error = null, onRetry, ...props }: Props) {
  const titulo =
    results &&
    encabezado({
      enPantalla: results.length,
      hayMas: props.hayMas ?? false,
      total: props.total,
      source: props.source,
      interpretacion: props.interpretacion,
    });
  return (
    <>
      {/* El recuento se anuncia al llegar, desde una región que ya estaba. El fallo, su panel. */}
      <p role="status" className="sr-only">
        {titulo ? `Resultado: ${titulo}` : error != null ? "" : "Buscando"}
      </p>
      {results && titulo ? (
        <Lista
          results={results}
          titulo={titulo}
          // Repetir la búsqueda puede fallar con la lista de antes a la vista.
          aviso={error != null && <InvestigadorError error={error} onRetry={onRetry} />}
          {...props}
        />
      ) : error != null ? (
        <>
          <EstadoBanda estado="fallo" titulo="No se pudo buscar" />
          <div className={cn(LADOS, "pt-5")}>
            <InvestigadorError error={error} onRetry={onRetry} />
          </div>
        </>
      ) : (
        <>
          <EstadoBanda estado="buscando" titulo="Buscando…" />
          <div aria-hidden="true" className={cn(LADOS, "pt-5")}>
            <InvestigadorSkeleton />
          </div>
        </>
      )}
    </>
  );
}

function Lista({
  results,
  titulo,
  aviso,
  pliegos = [],
  total,
  source,
  orden,
  onOrdenar,
  alerta,
  hayFiltrosEntendidos,
  hayAmbito,
  onBuscarTalCual,
  onBuscarSinAmbito,
  seleccion,
  seleccionLlena,
  onAlternar,
  hayMas = false,
  onMostrarMas = null,
  cargandoMas = false,
}: Omit<Props, "results" | "error" | "onRetry"> & { results: SearchResult[]; titulo: string; aviso: ReactNode }) {
  const ancho = useAncho();
  const [elegido, setElegido] = useState<string | null>(null);
  const activo = elegido && pliegos.some((p) => p.licitacion_id === elegido) ? elegido : pliegos[0]?.licitacion_id;
  const etiqueta = sourceLabel(source);
  const pista = sourceHint(source);
  const marcados = new Set(seleccion.map((s) => s.id));
  const grupos = agrupar(results);
  const partida = grupos.length > 1;
  const titular = (
    <Titulo
      titular={{
        primera: titulo,
        // La página que se cita va en amarillo, aquí y en el mural.
        segunda:
          pliegos.length === 0
            ? null
            : total === 0
              ? "Pero hay pliegos que sí lo dicen."
              : "Y la página donde lo dicen.",
        espera: true,
      }}
    />
  );

  return (
    <section aria-labelledby={ID_TITULAR} className="min-w-0">
      <Banda>
        {ancho && activo ? (
          <MuralPliegos
            pliegos={pliegos}
            resultados={results}
            activo={activo}
            onElegir={(id) => {
              setElegido(id);
              irATarjeta(id);
            }}
          >
            {titular}
          </MuralPliegos>
        ) : (
          titular
        )}
      </Banda>
      <div className={cn(LADOS, "space-y-4 pt-5")}>
        {aviso}
        <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
          <div className="min-w-0 flex-1 basis-80 space-y-1">
            {results.length > 0 && (etiqueta || (total != null && hayMas)) && (
              <p className="text-tf-meta text-muted-foreground flex flex-wrap items-center gap-2">
                {/* La fuente es la que llegó en la respuesta, no la que se esperaba.
                    La explicación va debajo, en texto: un `title` no se lee con el
                    teclado. */}
                {etiqueta && (
                  <Badge variant="outline" size="sm">
                    {etiqueta}
                  </Badge>
                )}
                {total != null && hayMas && <span>Se muestran los {results.length} primeros</span>}
              </p>
            )}
            {pista && results.length > 0 && (
              <p className="text-tf-meta text-muted-foreground max-w-[90ch] text-pretty">{pista}</p>
            )}
          </div>
          <HerramientasResultados {...{ results, source, orden, onOrdenar }} hrefAlerta={alerta.href} />
        </div>
        {alerta.sinGuardar.length > 0 && (
          <p className="text-tf-meta text-muted-foreground">
            Una alerta no guarda {alerta.sinGuardar.map((f) => `«${f}»`).join(", ")}: avisaría también de lo que queda
            fuera.
          </p>
        )}
        {results.length === 0 ? (
          <PanelEmpty
            title="Sin resultados"
            hint={
              hayFiltrosEntendidos
                ? "Los filtros que se leyeron en tu frase pueden estar dejándolo todo fuera: quita alguno, arriba."
                : hayAmbito
                  ? "El ámbito puede estar dejándolo todo fuera. Prueba sin él, o con otras palabras."
                  : "Prueba con otras palabras, o con menos: basta con que aparezca alguna."
            }
            action={
              hayFiltrosEntendidos ? (
                <Button variant="outline" size="sm" onClick={onBuscarTalCual}>
                  Buscar el texto tal cual
                </Button>
              ) : hayAmbito ? (
                <Button variant="outline" size="sm" onClick={onBuscarSinAmbito}>
                  Buscar sin el ámbito
                </Button>
              ) : undefined
            }
          />
        ) : (
          <>
            <div aria-busy={cargandoMas} className={cn("space-y-5 transition-opacity", cargandoMas && "opacity-60")}>
              {grupos.map((grupo) => (
                <div key={grupo.titulo} className="space-y-3">
                  {/* El rótulo solo cuando separa algo. */}
                  {partida && <h3 className="font-display text-tf-title">{grupo.titulo}</h3>}
                  {grupo.resultados.map((r) => (
                    <InvestigadorResultCard
                      key={r.id_externo}
                      result={r}
                      pliegos={pliegos.filter((p) => p.licitacion_id === r.id_externo)}
                      nivel={partida ? "h4" : "h3"}
                      activo={ancho && r.id_externo === activo}
                      conTira={!ancho}
                      marcado={marcados.has(r.id_externo)}
                      sinHueco={seleccionLlena && !marcados.has(r.id_externo)}
                      onAlternar={onAlternar}
                    />
                  ))}
                </div>
              ))}
            </div>
            {/* Más resultados: la misma búsqueda con un `top_k` mayor. */}
            {hayMas &&
              (onMostrarMas ? (
                <div className="flex justify-center">
                  <Button
                    variant="outline"
                    className="max-md:h-11 max-md:w-full"
                    onClick={onMostrarMas}
                    disabled={cargandoMas}
                    aria-busy={cargandoMas}
                  >
                    {cargandoMas ? "Cargando…" : "Mostrar más resultados"}
                  </Button>
                </div>
              ) : (
                <p className="text-tf-meta text-muted-foreground text-center">
                  Hay más resultados de los que se pueden enseñar: afina la búsqueda para verlos.
                </p>
              ))}
          </>
        )}
      </div>
    </section>
  );
}
