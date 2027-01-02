"use client";

import dynamic from "next/dynamic";
import * as React from "react";
import { TODAS_LAS_ETIQUETAS } from "@/components/etiquetas/filtro-etiqueta";
import { abrirFicha } from "@/components/ficha/enlace-ficha";
import { useAmbitoEquipo } from "@/hooks/use-ambito-equipo";
import { useRolActivo } from "@/hooks/use-organization";
import { useDensity } from "@/lib/density";
import { useFilters } from "@/lib/filters";
import { cn, formatNumber } from "@/lib/utils";
import { RadarAvisoSenales } from "./radar-aviso-senales";
import { RadarControles } from "./radar-controles";
import { RadarDescartes } from "./radar-descartes";
import { RadarEsqueleto } from "./radar-esqueleto";
import { RadarInspectorPanel } from "./radar-inspector-panel";
import { RadarCabecera, RadarLista } from "./radar-lista";
import { RadarPie } from "./radar-pie";
import { useFichaDeLaFila } from "../_hooks/use-ficha-de-la-fila";
import { useAnchoDeTabla, useModoInspector } from "../_hooks/use-media-query";
import { useRadarConsola } from "../_hooks/use-radar-consola";
import { useRadarTeclado } from "../_hooks/use-radar-teclado";

const RadarProximas = dynamic(() => import("./radar-proximas").then((m) => m.RadarProximas), {
  loading: () => (
    <div role="status" aria-label="Cargando próximas" className="min-h-0 flex-1 overflow-hidden">
      <RadarEsqueleto barras={5} />
    </div>
  ),
});

const RadarSubcontratas = dynamic(() => import("./radar-subcontratas").then((m) => m.RadarSubcontratas), {
  loading: () => (
    <div role="status" aria-label="Cargando subcontratas" className="min-h-0 flex-1 overflow-hidden">
      <RadarEsqueleto barras={5} />
    </div>
  ),
});

// `ssr: false` por lo mismo que la hoja del inspector: sin frontera propia, al llegar se lleva la pantalla.
const RestaurarDescartadas = dynamic(() => import("./restaurar-descartadas").then((m) => m.RestaurarDescartadas), {
  ssr: false,
});

/**
 * Radar — consola de decisión diaria.
 *
 * El patrón: una superficie tabular densa, el detalle en el mismo plano y el
 * triaje sin cambiar de pantalla. Antes eran tarjetas de 140px de alto con
 * cuatro botones cada una: seis señales por pantalla y ninguna forma de
 * compararlas. Ahora caben catorce, se recorren con J/K, y seguir (S) o
 * descartar (X) no mueve nada más que la fila.
 *
 * Alcance real de la lista (`hooks/use-radar.ts`): es el **top-24 por potencial
 * comercial de todo el mercado abierto**, calculado en backend
 * (`GET /analytics/scoring?limit=24`). Hasta que `ScoredOpportunity` incluyó
 * `fecha_limite` y `tecnologia` esto no se podía consumir, y la lista eran las
 * 24 abiertas más recientes reordenadas por score — una ventana cronológica
 * presentada como priorización de mercado. Los expedientes resueltos,
 * adjudicados o anulados no entran: el Radar es una bandeja de decisión y
 * sobre ellos no hay decisión que tomar.
 *
 * El triaje (descartar / deshacer) es server-side: recargar lo conserva.
 *
 * **La bandeja «Próximas» es la excepción a todo lo anterior** (T5). Sale de
 * `GET /radar/proximas` y no del ranking: lista los `PRE` y `CPM` abiertos —lo
 * que el órgano ya anunció y todavía no ha sacado a licitación—, sin score,
 * sin plazo y sin triaje, porque un expediente sin pliego no tiene ninguna de
 * las tres cosas. Ocupa el ancho entero y la pinta `radar-proximas.tsx`.
 * «Subcontratas» (`GET /radar/subcontratas`) es igual por el otro extremo: lo que ya
 * ganó otra empresa.
 *
 * **Por debajo de `lg` esto deja de ser una tabla.** Las columnas fijas piden
 * ~680 px antes del título (`RADAR_GRID`), y el caso de uso móvil real —un
 * comercial mirando el Radar en una visita— es justo decidir en cinco segundos.
 * Entre `md` y `lg` va ya la ficha, con el inspector en `Sheet`. La conversión
 * no duplica el árbol: los mismos nodos se agrupan en envoltorios que a partir
 * de `lg` se disuelven con `display: contents` y vuelven a caer en sus columnas.
 * Una sola fuente de datos, de lógica y de marcado.
 *
 * La pantalla es la composición; el estado y las escrituras viven en
 * `_hooks/use-radar-consola.ts` y cada bloque de UI en `_components/`. La
 * envuelve `page.tsx`, en servidor, con el prefetch de las consultas que no
 * dependen de la organización activa (`_lib/prefetch.ts`).
 */
export function RadarView() {
  const { consola, ver } = useFichaDeLaFila(useRadarConsola());
  const compact = useDensity((s) => s.compact);
  const enTabla = useAnchoDeTabla();
  const modo = useModoInspector();
  const soloLee = useRolActivo() === "viewer";
  const [fichaAbierta, setFichaAbierta] = React.useState(false);

  const listRef = useRadarTeclado({
    active: consola.active,
    // En ficha móvil no se ve qué fila está seleccionada (una ventana estrecha o
    // con zoom también lo es): un atajo descartaría a ciegas.
    filas: modo === "tarjeta" ? 0 : consola.rows.length,
    activeIndex: consola.activeIndex,
    setSelected: consola.setSelected,
    soloLee,
    dismiss: consola.dismiss,
    toggleFollow: consola.toggleFollow,
  });

  const { active, rows, setSelected, openPursuit, dismiss } = consola;

  const verFicha = React.useCallback(
    (index: number) => {
      setSelected(index);
      // En móvil no hay inspector, y anclado ya está a la vista: la ficha del expediente.
      if (modo === "sheet") setFichaAbierta(true);
      else abrirFicha(rows[index].id_externo);
    },
    [modo, rows, setSelected],
  );

  // «Próximas» (T5) es otra bandeja con otra fuente: `PRE`/`CPM` abiertos, sin
  // score y sin plazo. No comparte lista ni inspector con el resto —no hay
  // ficha de señal que enseñar de un expediente sin pliego— y por eso ocupa
  // el ancho entero en vez de dejar el panel con su texto de «selecciona una».
  const enProximas = consola.segment === "proximas";
  const enSubcontratas = consola.segment === "subcontratas";
  const aTodoElAncho = enProximas || enSubcontratas;
  const enDescartadas = consola.segment === "descartadas";
  const delRanking = consola.segment === "bandeja" || consola.segment === "todas";
  const conAlertas = consola.deMisAlertas && delRanking;
  const conParaTi = consola.paraTi && delRanking;
  const cargadas = consola.ranking?.items.length ?? 0;
  const total = consola.ranking?.total ?? cargadas;
  // La API no lo aplica con una tecnología elegida en la barra ni en «De mis alertas».
  const acotaElEquipo = useAmbitoEquipo();
  const { tecnologias } = useFilters();
  const ambitoEquipo = delRanking && !conAlertas && tecnologias.length === 0 ? acotaElEquipo : null;

  const statusLine = enProximas
    ? consola.proximas.error
      ? "No se pudo cargar"
      : consola.proximas.total == null
        ? "Cargando próximas…"
        : `${formatNumber(consola.proximas.total)} anunciadas · ${consola.proximas.conFechaPrevista ?? 0} con fecha prevista`
    : enSubcontratas
      ? consola.subcontratas.error
        ? "No se pudo cargar"
        : consola.subcontratas.data
          ? `${formatNumber(consola.subcontratas.data.total)} ${consola.subcontratas.data.total === 1 ? "contrato" : "contratos"}`
          : "Cargando subcontratas…"
      : consola.isLoading
        ? "Cargando ámbito…"
        : consola.error
          ? "No se pudo cargar"
          : `${formatNumber(consola.rows.length)} ${consola.rows.length === 1 ? "fila" : "filas"}`;

  return (
    <div className="flex h-full min-h-0">
      {/* El borde derecho solo separa de algo cuando el inspector existe. */}
      <section className={cn("flex min-w-0 flex-1 flex-col", !aTodoElAncho && "xl:border-divider xl:border-r")}>
        <RadarControles
          segment={consola.segment}
          onSegment={consola.setSegment}
          counts={consola.counts}
          recortadas={consola.recortadas}
          sort={consola.sort}
          onSort={consola.setSort}
          // «Restaurar» solo se ofrece donde se ven las descartadas.
          dismissedCount={enDescartadas && !soloLee ? consola.dismissedCount : 0}
          hayCambios={consola.decisiones?.historial?.some((d) => d.cambio)}
          onRestoreAll={consola.restoreAll}
          etiqueta={consola.etiqueta.filtro}
          onEtiqueta={consola.etiqueta.setFiltro}
          soloElegibles={consola.soloElegibles}
          onSoloElegibles={consola.setSoloElegibles}
          deMisAlertas={consola.deMisAlertas}
          onDeMisAlertas={consola.setDeMisAlertas}
          paraTi={consola.paraTi}
          onParaTi={consola.setParaTi}
          // Vacía, ya lo dice la lista.
          ambitoEquipo={rows.length > 0 ? ambitoEquipo : null}
        />

        {enProximas ? (
          // El aviso de señales habla del score que ordena la bandeja normal.
          // Aquí no hay score del que hablar.
          <RadarProximas consola={consola.proximas} onVerBandeja={() => consola.setSegment("bandeja")} />
        ) : enSubcontratas ? (
          <RadarSubcontratas consola={consola.subcontratas} />
        ) : (
          <>
            {/* Entre los controles y la lista cabe **una** banda, la que matiza la
                puntuación. Lo que habla de una señal va en su inspector; lo que
                habla de los descartes, en su bandeja; el resto, en el pie. */}
            {enDescartadas && <RadarDescartes key={consola.organizationId} consola={consola} />}
            <RadarAvisoSenales signals={consola.signals} />

            <RadarCabecera />

            <RadarLista
              listRef={listRef}
              rows={consola.rows}
              activeIndex={consola.activeIndex}
              lastVisit={consola.lastVisit}
              rowHeight={compact ? 44 : 60}
              enTabla={enTabla}
              modo={modo}
              isLoading={consola.isLoading}
              error={consola.error}
              onRetry={consola.refetch}
              onSelect={consola.setSelected}
              onDismiss={consola.dismiss}
              onFollowed={consola.avisarSeguimiento}
              onOpenPursuit={(tender) => void openPursuit(tender)}
              onOpenFicha={verFicha}
              onExplicacion={consola.marcarExplicacion}
              afinidadOrigen={consola.signals?.afinidad_origen}
              descarte={consola}
              ambitoEquipo={ambitoEquipo}
              // Por el recuento y no por las filas: un filtro de etiqueta también las vacía.
              primeras={
                consola.segment === "bandeja" && total > cargadas && consola.counts.bandeja === 0 ? cargadas : undefined
              }
              filtro={
                conAlertas || conParaTi || (consola.soloElegibles && delRanking) || consola.etiqueta.activo
                  ? {
                      alertas: conAlertas ? { reglasActivas: consola.ranking?.reglasActivas } : undefined,
                      paraTi: conParaTi ? { terminos: consola.ranking?.terminosPerfil } : undefined,
                      onQuitar: () => {
                        consola.setDeMisAlertas(false);
                        consola.setParaTi(false);
                        consola.setSoloElegibles(false);
                        consola.etiqueta.setFiltro(TODAS_LAS_ETIQUETAS);
                      },
                    }
                  : undefined
              }
            />
          </>
        )}

        <RadarPie
          statusLine={statusLine}
          ranking={!aTodoElAncho}
          soloLee={soloLee}
          alcance={
            delRanking && consola.ranking
              ? {
                  total,
                  cargadas,
                  deMisAlertas: conAlertas,
                  paraTi: conParaTi,
                  conOportunidad: consola.segment === "todas",
                }
              : undefined
          }
        />
      </section>

      {/* Anclada, la ficha ocupa el sitio del inspector: las dos columnas juntas
          dejaban la lista sin título. */}
      {!aTodoElAncho && !(modo === "anclado" && ver) && (
        <RadarInspectorPanel
          modo={modo}
          tender={active}
          opening={consola.opening}
          abierta={fichaAbierta}
          onAbiertaChange={setFichaAbierta}
          descarte={consola}
          onFollowed={(ahoraSigue) => {
            if (active) consola.avisarSeguimiento(active, ahoraSigue);
          }}
          onDismiss={() => {
            if (active) dismiss(active);
          }}
          onAplazar={(accion, dias) => {
            if (active) consola.aplazar(active, accion, dias);
          }}
          onOpenPursuit={() => {
            if (active) void openPursuit(active);
          }}
        />
      )}

      {/* Se monta con su bandeja, antes de que se pida: al pulsar «Restaurar» ya ha llegado. */}
      {enDescartadas && (
        <RestaurarDescartadas
          abierto={consola.confirmarRestaurar.abierto}
          total={consola.confirmarRestaurar.total}
          onCancelar={consola.confirmarRestaurar.cancelar}
          onConfirmar={consola.confirmarRestaurar.confirmar}
        />
      )}
    </div>
  );
}
