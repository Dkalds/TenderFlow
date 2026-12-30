"use client";

/**
 * Investigador — buscar en las licitaciones y en sus pliegos, y preguntar al
 * asistente.
 *
 * El estado y las llamadas viven en `_hooks/use-investigador.ts`; cada bloque
 * de pantalla, en `_components/`. Aquí queda el orden de la página y qué se ve
 * en cada estado: primero la caja de consulta, al pie de su panel los ejemplos
 * —o, con una consulta hecha, el asistente— y las opciones avanzadas (plegadas),
 * y luego la lista de resultados.
 *
 * La conversación es la del asistente único de la consola, que se abre a la
 * derecha sin ser modal. Mientras está abierto, en pantalla ancha la página le
 * deja su hueco: resultados y asistente **conviven**, como desde que dejaron de
 * excluirse, y se marcan resultados con el asistente a la vista.
 *
 * Con las preguntas encendidas para la cuenta, la frase la lee la IA y debajo
 * va su respuesta (`investigador-respuesta.tsx`) en vez de la lista de palabras.
 */

import dynamic from "next/dynamic";

import { useInvestigador } from "./_hooks/use-investigador";
import { InvestigadorAsistente } from "./_components/investigador-asistente";
import { InvestigadorConfigPanel } from "./_components/investigador-config-panel";
import { ConsultasDeEjemplo } from "./_components/investigador-empty";
import { InvestigadorError, InvestigadorSkeleton } from "./_components/investigador-feedback";
import { InvestigadorSearchBar } from "./_components/investigador-search-bar";
import { alertaDeBusqueda, avisoDeAmbito, chipsDeInterpretacion, textoBuscado } from "./_lib/interpretacion";
import { SpaceShell } from "@/components/layout/space-shell";
import { useAsistente } from "@/lib/asistente-store";
import { cn } from "@/lib/utils";

// Hasta que se busca no hay lista: mientras llega, el mismo esqueleto que la búsqueda.
const InvestigadorResults = dynamic(
  () => import("./_components/investigador-results").then((modulo) => modulo.InvestigadorResults),
  { loading: () => <InvestigadorSkeleton /> },
);
const InvestigadorRespuesta = dynamic(
  () => import("./_components/investigador-respuesta").then((modulo) => modulo.InvestigadorRespuesta),
  { loading: () => <InvestigadorSkeleton /> },
);

export default function InvestigadorPage() {
  const inv = useInvestigador();
  const entendido = chipsDeInterpretacion(inv.interpretacion);
  const { aplicarAmbito } = inv.config;
  const enPregunta = inv.preguntas.modo === "pregunta";
  // El panel del asistente mide 32rem (`sm:max-w-lg`); con su margen, la lista
  // no queda debajo de él.
  const asistenteAbierto = useAsistente((s) => s.abierto);

  return (
    <SpaceShell spaceKey="investigador">
      <div className={cn("space-y-6", asistenteAbierto && "xl:pr-[34rem]")}>
        {/* La misma caja en los dos estados: en blanco, centrada a lo ancho de
            una lectura; con consulta, encima de la lista. No se desmonta, o
            perdería el foco al buscar. */}
        <div className={cn("space-y-5", inv.showEmpty && "mx-auto max-w-[45rem] pt-6")}>
          {inv.showEmpty && (
            <h2 className="font-display text-tf-title text-center font-semibold text-balance">
              ¿Qué quieres encontrar en las licitaciones y sus pliegos?
            </h2>
          )}
          <InvestigadorSearchBar
            texto={inv.texto}
            onTextoChange={inv.setTexto}
            onSubmit={inv.submit}
            busy={inv.buscando}
            // Con una pregunta en pantalla, la caja ya lleva lo entendido: las recientes alejarían la respuesta.
            history={enPregunta && !inv.showEmpty ? [] : inv.history}
            ambito={inv.ambito}
            ambitoAplicado={aplicarAmbito}
            onAmbitoAplicadoChange={(aplicado) => inv.updateConfig({ aplicarAmbito: aplicado })}
            avisoAmbito={avisoDeAmbito(inv.interpretacion)}
            entendido={entendido}
            onQuitarFiltro={inv.quitarFiltro}
            hayQuitados={inv.hayQuitados}
            buscadoComo={textoBuscado(inv.interpretacion, inv.consulta)}
            talCual={inv.talCual}
            onBuscarTalCual={inv.buscarTalCual}
            onLeerFrase={inv.leerFrase}
            preguntas={inv.preguntas.activas ? inv.preguntas : null}
          >
            <InvestigadorConfigPanel
              config={inv.config}
              onChange={inv.updateConfig}
              models={inv.models}
              fusionDisponible={inv.fusionDisponible}
              enPregunta={enPregunta}
            >
              {inv.showEmpty ? (
                <ConsultasDeEjemplo onPick={inv.submit} preguntas={inv.preguntas.activas} />
              ) : (
                <InvestigadorAsistente
                  // A una pregunta ya responde la lista: el asistente no la repite con otra cifra.
                  consulta={enPregunta ? "" : inv.consulta}
                  filtros={inv.filtros}
                  seleccion={inv.seleccion}
                  onPreguntar={inv.preguntar}
                  onQuitar={inv.quitarSeleccion}
                  onAbrir={inv.abrirAsistente}
                />
              )}
            </InvestigadorConfigPanel>
          </InvestigadorSearchBar>
        </div>

        {!inv.showEmpty && enPregunta && (
          <InvestigadorRespuesta
            preguntas={inv.preguntas}
            seleccion={inv.seleccion}
            seleccionLlena={inv.seleccionLlena}
            onAlternar={inv.alternarSeleccion}
          />
        )}
        {!inv.showEmpty && !enPregunta && (
          <div className="min-w-0 space-y-3">
            {inv.loading && <InvestigadorSkeleton />}
            {inv.error != null && <InvestigadorError error={inv.error} onRetry={inv.reintentar} />}
            {!inv.loading && inv.error == null && inv.searchResults && (
              <InvestigadorResults
                results={inv.searchResults}
                total={inv.total}
                interpretacion={inv.interpretacion}
                source={inv.searchSource}
                orden={inv.orden}
                onOrdenar={inv.ordenar}
                alerta={alertaDeBusqueda({
                  consulta: inv.consulta,
                  ccaa: inv.filtros.ccaa ?? [],
                  tecnologia: inv.filtros.tecnologia ?? [],
                  interpretacion: inv.interpretacion,
                })}
                hayFiltrosEntendidos={entendido.length > 0}
                hayAmbito={aplicarAmbito && inv.ambito.length > 0}
                onBuscarTalCual={inv.buscarTalCual}
                onBuscarSinAmbito={() => inv.updateConfig({ aplicarAmbito: false })}
                seleccion={inv.seleccion}
                seleccionLlena={inv.seleccionLlena}
                onAlternar={inv.alternarSeleccion}
                hayMas={inv.hayMas}
                onMostrarMas={inv.mostrarMas}
                cargandoMas={inv.cargandoMas}
              />
            )}
          </div>
        )}
      </div>
    </SpaceShell>
  );
}
