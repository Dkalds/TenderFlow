import { EspacioMarcoEsqueleto, VistaMarcoEsqueleto } from "@/components/layout/marco-esqueleto";

/** Esqueleto de ruta de Mi Watchlist: el marco con sus dos pestañas, la banda y un panel. */
export default function MiWatchlistLoading() {
  return (
    <EspacioMarcoEsqueleto spaceKey="mi-watchlist" pestanas={2}>
      <VistaMarcoEsqueleto />
    </EspacioMarcoEsqueleto>
  );
}
