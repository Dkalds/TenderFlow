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
 * Las dos pestañas no son rutas: el ámbito y las queries en caché sobreviven al
 * cambio de pestaña porque cambiar de pestaña no navega. Son `PanelTabs`, con
 * el teclado del patrón de pestañas y el cuerpo como su `tabpanel`.
 */

import dynamic from "next/dynamic";
import { PanelTabs, panelDePestana } from "@/components/console/panel";
import { SpaceShell } from "@/components/layout/space-shell";
import { Separator } from "@/components/ui/separator";
import { FavoritosCargando } from "./_components/favoritos-cargando";
import { NuevaReglaCard } from "./_components/nueva-regla-card";
import { ReglasLista } from "./_components/reglas-lista";
import { ResultadosCombinados } from "./_components/resultados-combinados";
import { useMiWatchlist, type WatchlistTab } from "./_hooks/use-mi-watchlist";

/**
 * Lo que no se ve al entrar llega al usarse: la otra pestaña (con el editor de
 * etiquetas y la bandeja de comparación) y la hoja de edición (Radix Dialog).
 */
const FavoritosPanel = dynamic(() => import("./_components/favoritos-panel").then((m) => m.FavoritosPanel), {
  ssr: false,
  loading: FavoritosCargando,
});
const EditRuleSheet = dynamic(() => import("./_components/edit-rule-sheet").then((m) => m.EditRuleSheet), {
  ssr: false,
});

const TABS: { key: WatchlistTab; label: string }[] = [
  { key: "reglas", label: "Reglas" },
  { key: "favoritos", label: "Favoritos" },
];

export default function MiWatchlistPage() {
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
                catalogos={w.catalogos}
                open={w.formOpen}
                onToggle={() => w.setFormOpen((o) => !o)}
              />

              <Separator />

              <ReglasLista
                rules={w.rules}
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

              {w.activeRules.length > 0 && <ResultadosCombinados
                  combined={w.combined}
                  loading={w.matchesLoading}
                  error={w.matchesError}
                  sinRespuesta={w.reglasSinRespuesta}
                  onRetry={w.refetchMatches}
                />}
            </>
          )}
        </div>
      </div>
    </SpaceShell>
  );
}
