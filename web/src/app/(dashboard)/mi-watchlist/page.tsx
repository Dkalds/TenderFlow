"use client";

/**
 * Mi Watchlist — reglas de criterio y licitaciones marcadas a mano.
 *
 * Solo compone: el comportamiento vive en `_hooks/use-mi-watchlist.ts` y cada
 * pestaña en `_components/`, que es el reparto que ya siguen `mercado`, `ops` y
 * `mi-pipeline`.
 *
 * Las dos pestañas no son rutas: van en `?tab=`, así que un enlace o una recarga
 * abren la que toca, y las queries en caché sobreviven al cambio porque cambiar
 * de pestaña no navega. Las pinta `SpaceShell`, como las vistas de los demás
 * espacios.
 */

import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { VistaMarcoEsqueleto } from "@/components/layout/marco-esqueleto";
import { SpaceShell } from "@/components/layout/space-shell";
import { useHidratado } from "@/hooks/use-hidratado";
import { useWatchlistItems } from "@/hooks/use-watchlist-items";
import { useMiWatchlist } from "./_hooks/use-mi-watchlist";
import type { WatchlistTab } from "./_hooks/use-url-watchlist";

/**
 * Las dos pestañas van aparte aunque una se vea al entrar: las dos esperan a su
 * dato, y su código baja mientras tanto. La hoja de edición (Radix Dialog),
 * cuando se abre.
 */
const Vigilancia = dynamic(() => import("./_components/vigilancia").then((m) => m.Vigilancia), {
  ssr: false,
  loading: VistaMarcoEsqueleto,
});
const FavoritosPanel = dynamic(() => import("./_components/favoritos-panel").then((m) => m.FavoritosPanel), {
  ssr: false,
  loading: VistaMarcoEsqueleto,
});
const EditRuleSheet = dynamic(() => import("./_components/edit-rule-sheet").then((m) => m.EditRuleSheet), {
  ssr: false,
});

/** Lo que cazan las reglas frente a lo marcado a mano. */
const TABS: { key: WatchlistTab; label: string }[] = [
  { key: "reglas", label: "Vigilancia" },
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
  const favoritos = useWatchlistItems();
  // El marco también pide los favoritos y se hidrata antes: su dato puede estar ya en caché.
  const hidratado = useHidratado();

  return (
    <SpaceShell
      marco
      spaceKey="mi-watchlist"
      pestanas={TABS}
      view={w.tab}
      onViewChange={(tab) => w.setTab(tab as WatchlistTab)}
      viewBadges={hidratado ? { reglas: w.combined?.length, favoritos: favoritos.data?.length } : undefined}
    >
      {w.tab === "favoritos" ? <FavoritosPanel /> : <Vigilancia w={w} />}
      {/* Montada bajo condición: un `dynamic` que se pinta siempre se descarga
          siempre. La `key` reinicia el formulario por regla. */}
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
    </SpaceShell>
  );
}
