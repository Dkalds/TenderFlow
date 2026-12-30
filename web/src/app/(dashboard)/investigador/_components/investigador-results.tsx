"use client";

/**
 * Lista de resultados de la búsqueda: cuántos hay, por qué camino llegaron, en
 * qué orden y qué se puede hacer con ellos (exportarlos, o convertir la
 * búsqueda en una alerta de Mi Watchlist).
 */

import Link from "next/link";
import { Download } from "lucide-react";
import { PanelEmpty, Segmented } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { agrupar, encabezado } from "../_lib/grupos";
import type { AlertaDeBusqueda } from "../_lib/interpretacion";
import { sourceHint, sourceLabel } from "../_lib/source-label";
import { ORDENES, type Interpretacion, type Orden, type SearchResult } from "../_lib/types";
import type { ExpedienteMarcado } from "../_hooks/use-investigador";
import { InvestigadorResultCard } from "./investigador-result-card";

interface Props {
  results: SearchResult[];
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

/** El CSV se compone al pedirlo: su código no viaja con la primera carga. */
async function exportar(results: SearchResult[], source: string | null) {
  try {
    const { exportCSV } = await import("../_lib/export-csv");
    exportCSV(results, source);
  } catch {
    toast.error("No se pudo exportar. Vuelve a intentarlo.");
  }
}

export function InvestigadorResults({
  results,
  total,
  interpretacion,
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
}: Props) {
  const etiqueta = sourceLabel(source);
  const pista = sourceHint(source);
  const marcados = new Set(seleccion.map((s) => s.id));
  const grupos = agrupar(results);
  const partida = grupos.length > 1;
  // Sin palabras no hay relevancia: la API ya devuelve lo más reciente.
  const soloFiltros = source === "filtros";
  const ordenes = soloFiltros ? ORDENES.filter((o) => o.value !== "relevancia") : ORDENES;
  // El último recurso no se ordena: la API lo da siempre por fecha.
  const seOrdena = results.length > 1 && source !== "like";

  return (
    <section aria-labelledby="investigador-resultados" className="min-w-0 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {/* El recuento se anuncia al llegar: con lector de pantalla, una
              búsqueda terminada no tenía ninguna señal. */}
          <h2 id="investigador-resultados" className="font-display text-tf-title font-semibold" aria-live="polite">
            {encabezado({ enPantalla: results.length, hayMas, total, source, interpretacion })}
          </h2>
          {/* La fuente es la que llegó en la respuesta, no la que se esperaba.
              La explicación va debajo, en texto: un `title` no se lee con el
              teclado. */}
          {etiqueta && results.length > 0 && (
            <Badge variant="outline" size="sm">
              {etiqueta}
            </Badge>
          )}
          {total != null && hayMas && (
            <span className="text-tf-meta text-muted-foreground">Se muestran los {results.length} primeros</span>
          )}
        </div>
        <div className="flex flex-none items-center gap-1.5">
          {/* La regla se termina de definir en Mi Watchlist, que enseña cuánto
              avisaría antes de guardarla: aquí no se crea nada a ciegas. */}
          <Button asChild variant="outline" size="sm">
            <Link href={alerta.href}>Crear alerta</Link>
          </Button>
          {results.length > 0 && (
            <Button variant="outline" size="sm" onClick={() => void exportar(results, source)}>
              <Download aria-hidden="true" />
              Exportar CSV
            </Button>
          )}
        </div>
      </div>
      {alerta.sinGuardar.length > 0 && (
        <p className="text-tf-meta text-muted-foreground">
          Una alerta no guarda {alerta.sinGuardar.map((f) => `«${f}»`).join(", ")}: avisaría también de lo que queda
          fuera.
        </p>
      )}
      {pista && results.length > 0 && <p className="text-tf-meta text-muted-foreground">{pista}</p>}
      {seOrdena && (
        <Segmented
          aria-label="Ordenar por"
          options={ordenes}
          value={soloFiltros && orden === "relevancia" ? "recientes" : orden}
          onChange={onOrdenar}
        />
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
                {partida && <h3 className="text-tf-meta text-muted-foreground font-semibold">{grupo.titulo}</h3>}
                {grupo.resultados.map((r) => (
                  <InvestigadorResultCard
                    key={r.id_externo}
                    result={r}
                    nivel={partida ? "h4" : "h3"}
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
                  size="sm"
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
    </section>
  );
}
