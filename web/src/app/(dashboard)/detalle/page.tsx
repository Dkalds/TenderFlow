import { PrefetchServidor } from "@/components/prefetch-servidor";
import type { SearchParamsServidor } from "@/lib/filter-params";
import { consultasDetalle } from "./_lib/prefetch";
import { DetalleView } from "./_components/detalle-view";

/**
 * Licitaciones en servidor: pide la ficha que abra la URL y se la entrega hidratada a la
 * lista. Si la API tarda más que el presupuesto del prefetch, la pide el navegador
 * (S7.1, `web/AGENTS.md`).
 */
export default async function DetallePage({ searchParams }: { searchParams: Promise<SearchParamsServidor> }) {
  return (
    <PrefetchServidor consultas={consultasDetalle(await searchParams)}>
      <DetalleView />
    </PrefetchServidor>
  );
}
