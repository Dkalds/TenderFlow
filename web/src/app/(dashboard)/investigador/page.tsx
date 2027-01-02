"use client";

/**
 * Investigador — buscar en las licitaciones y en sus pliegos, y preguntar al
 * asistente.
 *
 * El estado y las llamadas viven en `_hooks/use-investigador.ts`; cada bloque
 * de pantalla, en `_components/`. Aquí queda el orden de la página: la caja de
 * consulta abre la banda oscura, lo que responde la sigue con su dibujo y, en el
 * papel de debajo, sus listas. Al final, el asistente y las opciones avanzadas.
 *
 * La conversación es la del asistente único de la consola, que se abre a la
 * derecha sin ser modal. Mientras está abierto, en pantalla ancha la página le
 * deja su hueco: resultados y asistente **conviven**, y se marcan resultados con
 * el asistente a la vista.
 *
 * Con las preguntas encendidas para la cuenta, la frase la lee la IA y debajo
 * va su respuesta (`investigador-respuesta.tsx`) en vez de la lista de palabras.
 */

import dynamic from "next/dynamic";

import { useInvestigador } from "./_hooks/use-investigador";
import { InvestigadorAsistente } from "./_components/investigador-asistente";
import { InvestigadorConfigPanel } from "./_components/investigador-config-panel";
import { EnBlanco } from "./_components/investigador-empty";
import { InvestigadorSkeleton } from "./_components/investigador-feedback";
import { InvestigadorSearchBar } from "./_components/investigador-search-bar";
import { HUECO_ASISTENTE, LADOS } from "./_components/sobre-banda";
import { alertaDeBusqueda, avisoDeAmbito, chipsDeInterpretacion, textoBuscado } from "./_lib/interpretacion";
import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { useAsistente } from "@/lib/asistente-store";
import { cn } from "@/lib/utils";

const Espera = () => (
  <div className={cn(LADOS, "pt-5")}>
    <InvestigadorSkeleton />
  </div>
);

// Hasta que se busca no hay lista: mientras llega, el mismo esqueleto que la búsqueda.
const InvestigadorResults = dynamic(
  () => import("./_components/investigador-results").then((modulo) => modulo.InvestigadorResults),
  { loading: Espera },
);
const InvestigadorRespuesta = dynamic(
  () => import("./_components/investigador-respuesta").then((modulo) => modulo.InvestigadorRespuesta),
  { loading: Espera },
);
// Su dato tampoco está al abrir: llega con él, en el mismo hueco.
const DunasTecnologia = dynamic(
  () => import("./_components/dunas-tecnologia").then((modulo) => modulo.DunasTecnologia),
  { loading: () => <div className="min-h-72" /> },
);

export default function InvestigadorPage() {
  const inv = useInvestigador();
  const entendido = chipsDeInterpretacion(inv.interpretacion);
  const { aplicarAmbito } = inv.config;
  const hayAmbito = aplicarAmbito && inv.ambito.length > 0;
  const enPregunta = inv.preguntas.modo === "pregunta";
  const asistenteAbierto = useAsistente((s) => s.abierto);

  const opciones = {
    config: inv.config,
    onChange: inv.updateConfig,
    models: inv.models,
    fusionDisponible: inv.fusionDisponible,
    enPregunta,
  };
  const asistente = (
    <InvestigadorAsistente
      // A una pregunta ya responde la lista: el asistente no la repite, sigue desde ella.
      consulta={enPregunta ? "" : inv.consulta}
      corpus={inv.corpus}
      seleccion={inv.seleccion}
      onPreguntar={inv.preguntar}
      onQuitar={inv.quitarSeleccion}
      onAbrir={inv.abrirAsistente}
    />
  );
  const marcado = { seleccion: inv.seleccion, seleccionLlena: inv.seleccionLlena, onAlternar: inv.alternarSeleccion };
  const hayMarcados = inv.seleccion.length > 0;

  return (
    <div className={cn("relative flex h-full flex-col overflow-y-auto", asistenteAbierto && HUECO_ASISTENTE)}>
      <InvestigadorSearchBar
        texto={inv.texto}
        onTextoChange={inv.setTexto}
        onSubmit={inv.submit}
        busy={inv.buscando}
        history={inv.history}
        enBlanco={inv.showEmpty}
        onNueva={inv.preguntas.nueva}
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
        {inv.showEmpty && (
          <DunasTecnologia
            texto={inv.texto}
            onTexto={inv.setTexto}
            preguntas={inv.preguntas.activas}
            conAmbito={!inv.preguntas.activas && hayAmbito}
          />
        )}
      </InvestigadorSearchBar>

      {inv.showEmpty ? (
        <EnBlanco onPick={inv.submit} history={inv.history} preguntas={inv.preguntas.activas}>
          <InvestigadorConfigPanel {...opciones} />
        </EnBlanco>
      ) : enPregunta ? (
        <InvestigadorRespuesta preguntas={inv.preguntas} {...marcado} />
      ) : (
        <InvestigadorResults
          results={inv.loading ? null : inv.searchResults}
          pliegos={inv.pliegos}
          error={inv.error}
          onRetry={inv.reintentar}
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
          hayAmbito={hayAmbito}
          onBuscarTalCual={inv.buscarTalCual}
          onBuscarSinAmbito={() => inv.updateConfig({ aplicarAmbito: false })}
          {...marcado}
          hayMas={inv.hayMas}
          onMostrarMas={inv.mostrarMas}
          cargandoMas={inv.cargandoMas}
        />
      )}

      {inv.showEmpty ? null : (
        <div className={cn(LADOS, "pt-5")}>
          <InvestigadorConfigPanel {...opciones}>{!hayMarcados && asistente}</InvestigadorConfigPanel>
        </div>
      )}
      <div className="h-8 flex-none" />
      {/* Acompaña a la lista: se sigue marcando mientras se baja por ella. */}
      {hayMarcados && (
        <div className={cn(LADOS, "pointer-events-none sticky bottom-3 z-20 mt-auto")}>
          <div
            className={cn(
              SUPERFICIE_PANEL,
              "pointer-events-auto flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-2.5 shadow-md",
            )}
          >
            {asistente}
          </div>
        </div>
      )}
    </div>
  );
}
