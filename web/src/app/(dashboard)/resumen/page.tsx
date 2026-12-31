import { PrefetchServidor } from "@/components/prefetch-servidor";
import { filterParamsFromSearch, type SearchParamsServidor } from "@/lib/filter-params";
import { consultasResumen } from "./_lib/prefetch";
import { ResumenView } from "./_components/resumen-view";

/**
 * Resumen en servidor: pide los cierres de los próximos 30 días mientras renderiza
 * y se los entrega hidratados a `ResumenView`. El resto depende de la organización
 * activa y lo pide el navegador (`_lib/prefetch.ts`).
 *
 * El ámbito se lee de la URL con la misma derivación que `useFilterParams`, así
 * que un enlace compartido con `?tecnologia=SAP` llega ya con sus cierres. Si la
 * API tarda más que el presupuesto del prefetch, los pide también el navegador.
 */
export default async function ResumenPage({ searchParams }: { searchParams: Promise<SearchParamsServidor> }) {
  const filtros = filterParamsFromSearch(await searchParams);
  return (
    <PrefetchServidor consultas={consultasResumen(filtros)}>
      <ResumenView />
    </PrefetchServidor>
  );
}
