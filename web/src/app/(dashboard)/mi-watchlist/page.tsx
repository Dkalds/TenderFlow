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
 * de pestaña no navega. Son `PanelTabs`, con el teclado del patrón de pestañas
 * y el cuerpo como su `tabpanel`.
 */

import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { PanelTabs, PanelTitle, panelDePestana } from "@/components/console/panel";
import { SpaceShell } from "@/components/layout/space-shell";
import { ListaCargando } from "./_components/lista-cargando";
import { NuevaReglaCard } from "./_components/nueva-regla-card";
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

  return (
    <SpaceShell spaceKey="mi-watchlist">
      <div className="space-y-6">
        {/* Reglas de criterio frente a licitaciones marcadas una a una. */}
        <PanelTabs tabs={TABS} value={w.tab} onChange={w.setTab} label="Reglas o favoritos" idBase="watchlist" />

        <div {...panelDePestana("watchlist", w.tab)} className="space-y-6 rounded-md">
          {w.tab === "favoritos" ? (
            <FavoritosPanel />
          ) : (
            <>
              <NuevaReglaCard
                form={w.nueva}
                ccaaList={w.ccaaList}
                tecnologiaList={w.tecnologiaList}
                catalogos={w.catalogos}
                open={w.formOpen}
                onToggle={() => w.setFormOpen(!w.formOpen)}
              />

              {/* Delante de las reglas: es a lo que se vuelve cada día. */}
              {(w.rulesLoading || w.activeRules.length > 0) && (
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
                onRetry={w.refetchRules}
                onUpdate={w.updateRule}
                onEdit={w.setEditingRule}
                onDelete={w.deleteRule}
              />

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
      </div>
    </SpaceShell>
  );
}
