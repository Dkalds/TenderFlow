import { PrefetchServidor } from "@/components/prefetch-servidor";
import type { SearchParamsServidor } from "@/lib/filter-params";
import { consultasDetalle } from "./_lib/prefetch";
import { DetalleView } from "./_components/detalle-view";

/**
 * Licitaciones en servidor: pide la ficha que abra la URL y, en el histórico, la primera
 * página del listado, y se las entrega hidratadas a `DetalleView`.
 *
 * Un enlace compartido al histórico —con su ámbito, su ventana de cierre o
 * su `?lic=`— llega con sus filas. Si la API tarda más que el presupuesto del
 * prefetch, la pantalla se comporta exactamente como antes (S7.1,
 * `web/AGENTS.md`).
 */
export default async function DetallePage({ searchParams }: { searchParams: Promise<SearchParamsServidor> }) {
  return (
    <PrefetchServidor consultas={consultasDetalle(await searchParams)}>
      <DetalleView />
    </PrefetchServidor>
  );
}
