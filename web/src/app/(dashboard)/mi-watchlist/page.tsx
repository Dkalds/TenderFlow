"use client";

/**
 * Mi Watchlist — reglas de criterio y licitaciones marcadas a mano.
 *
 * La página era un componente cliente de ~970 líneas con las queries, las
 * mutaciones, la migración del `localStorage` y el marcado en el mismo cuerpo.
 * Ahora solo compone: el comportamiento vive en `_hooks/use-mi-watchlist.ts` y
 * cada bloque de pantalla en `_components/`, que es el reparto que ya siguen
 * `mercado`, `ops` y `mi-pipeline`.
 *
 * Las dos pestañas no son rutas: van en `?tab=`, así que un enlace o una recarga
 * abren la que toca, y las queries en caché sobreviven al cambio porque cambiar
 * de pestaña no navega. Las pinta `SpaceShell`, como las vistas de los demás
 * espacios.
 */

import * as React from "react";
import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { PanelTitle } from "@/components/console/panel";
import { SpaceShell } from "@/components/layout/space-shell";
import { cn } from "@/lib/utils";
import { DesdeUltimaVisita } from "./_components/desde-ultima-visita";
import { ListaCargando } from "./_components/lista-cargando";
import { NuevaReglaBoton, NuevaReglaCard } from "./_components/nueva-regla-card";
import { ReglasLista } from "./_components/reglas-lista";
import { useMiWatchlist } from "./_hooks/use-mi-watchlist";
import type { WatchlistTab } from "./_hooks/use-url-watchlist";

/**
 * Lo que no se ve al entrar llega al usarse: la otra pestaña (con el editor de
 * etiquetas y la bandeja de comparación) y la hoja de edición (Radix Dialog).
 */
const FavoritosPanel = dynamic(() => import("./_components/favoritos-panel").then((m) => m.FavoritosPanel), {
  ssr: false,
  loading: ListaCargando,
});
/**
 * Los resultados van aparte aunque se vean al entrar: esperan a dos peticiones
 * (las reglas y lo que trae cada una), y su código baja mientras tanto.
 */
const ResultadosCombinados = dynamic(
  () => import("./_components/resultados-combinados").then((m) => m.ResultadosCombinados),
  {
    ssr: false,
    loading: () => (
      <section>
        <PanelTitle as="h2" title="Resultados de tus reglas" />
        <ListaCargando />
      </section>
    ),
  },
);
const EditRuleSheet = dynamic(() => import("./_components/edit-rule-sheet").then((m) => m.EditRuleSheet), {
  ssr: false,
});

/** Reglas de criterio frente a licitaciones marcadas una a una. */
const TABS: { key: WatchlistTab; label: string }[] = [
  { key: "reglas", label: "Reglas" },
  { key: "favoritos", label: "Favoritos" },
];

/**
 * El alta lee `?prefill=` al montarse. «Crear regla con estos filtros» desde la
 * paleta, ya en esta pantalla, solo cambia la URL: la `key` la vuelve a montar.
 */
export default function MiWatchlistPage() {
  return <MiWatchlist key={useSearchParams().get("prefill")} />;
}

function MiWatchlist() {
  const w = useMiWatchlist();
  const botonAlta = React.useRef<HTMLButtonElement>(null);
  const conResultados = w.rulesLoading || w.activeRules.length > 0;

  return (
    <SpaceShell
      spaceKey="mi-watchlist"
      pestanas={TABS}
      view={w.tab}
      onViewChange={(tab) => w.setTab(tab as WatchlistTab)}
      actions={
        w.tab === "reglas" && (
          <NuevaReglaBoton ref={botonAlta} open={w.formOpen} onToggle={() => w.setFormOpen(!w.formOpen)} />
        )
      }
    >
      <div className="space-y-6">
        <DesdeUltimaVisita />
        {w.tab === "favoritos" ? (
          <FavoritosPanel />
        ) : (
          <>
            {w.formOpen && (
              <NuevaReglaCard
                form={w.nueva}
                ccaaList={w.ccaaList}
                tecnologiaList={w.tecnologiaList}
                catalogos={w.catalogos}
                onCerrar={
                  w.rules?.length
                    ? () => {
                        w.setFormOpen(false);
                        // El botón que se ha pulsado se va con el panel.
                        botonAlta.current?.focus();
                      }
                    : undefined
                }
              />
            )}

            {/* Los resultados delante: es a lo que se vuelve cada día. Desde
                  `xl` las reglas van a su lado, no debajo de quince filas. */}
            <div
              className={cn(
                "space-y-8",
                conResultados && "xl:grid xl:grid-cols-[minmax(0,1fr)_320px] xl:items-start xl:gap-6 xl:space-y-0",
              )}
            >
              {conResultados && (
                <ResultadosCombinados
                  combined={w.combined}
                  reglas={w.activeRules}
                  descartadas={w.descartadas}
                  loading={w.matchesLoading}
                  error={w.matchesError}
                  sinRespuesta={w.reglasSinRespuesta}
                  recortada={w.resultadosRecortados}
                  onRetry={w.refetchMatches}
                />
              )}

              <ReglasLista
                rules={w.rules}
                catalogos={w.catalogos}
                loading={w.rulesLoading}
                error={w.rulesError}
                lateral={conResultados}
                onRetry={w.refetchRules}
                onUpdate={w.updateRule}
                onEdit={w.setEditingRule}
                onDelete={w.deleteRule}
              />
            </div>

            {/* Montada bajo condición: un `dynamic` que se pinta siempre se
                  descarga siempre. La `key` reinicia el formulario por regla. */}
            {w.editingRule && (
              <EditRuleSheet
                key={w.editingRule.id}
                rule={w.editingRule}
                ccaaList={w.ccaaList}
                tecnologiaList={w.tecnologiaList}
                catalogos={w.catalogos}
                onClose={() => w.setEditingRule(null)}
                onSave={w.saveEdit}
                saving={w.savingEdit}
              />
            )}
          </>
        )}
      </div>
    </SpaceShell>
  );
}
