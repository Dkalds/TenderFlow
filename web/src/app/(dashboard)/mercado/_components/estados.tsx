"use client";

/**
 * El marco de una vista de Mercado, y lo que se ve mientras llega o si falla.
 *
 * Aparte de `piezas.tsx` porque la página lo carga al abrir y las piezas llegan con cada vista.
 */
import Link from "next/link";
import type { ReactNode, Ref } from "react";

import { Aviso } from "@/components/console/aviso";
import { FraseBanda } from "@/components/layout/banda";
import { FranjaFuentesParadas } from "@/components/layout/franja-fuentes-paradas";
import { MARCO } from "@/components/layout/marco";
import { describirFueraDeAmbito } from "@/components/layout/scope-barras";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useDataFreshness } from "@/hooks/use-data-freshness";
import { useHidratado } from "@/hooks/use-hidratado";
import { getErrorMessage } from "@/lib/query-feedback";
import { useFiltrosSinUso } from "../_hooks/use-mercado";

/** El menú trae los filtros de la pantalla anterior, y sin la barra de ámbito nadie más diría que aquí no cuentan. */
function FiltrosSinUso({ eligeComunidad }: { eligeComunidad?: boolean }) {
  const { cuantos, quitar } = useFiltrosSinUso(eligeComunidad);
  const aviso = describirFueraDeAmbito(cuantos);
  if (!aviso) return null;
  return (
    <Aviso
      variant="banda"
      className="px-4 md:px-6"
      action={
        <Button variant="link" size="sm" className="p-0 max-md:h-11 md:h-auto" onClick={quitar}>
          {aviso.quitar}
        </Button>
      }
    >
      {aviso.texto}.
    </Aviso>
  );
}

/** La banda oscura y, debajo, los paneles y el pie. Trae su propio desplazamiento. */
export function Vista({
  banda,
  children,
  eligeComunidad,
  ref,
}: {
  banda: ReactNode;
  children?: ReactNode;
  eligeComunidad?: boolean;
  ref?: Ref<HTMLDivElement>;
}) {
  const { fuentesParadas } = useDataFreshness();
  // Los dos avisos salen de consultas que al hidratar pueden estar ya en caché.
  const hidratado = useHidratado();
  return (
    <div ref={ref} className="@container h-full overflow-y-auto">
      <div className={MARCO}>{banda}</div>
      {hidratado && <FranjaFuentesParadas fuentes={fuentesParadas} />}
      {hidratado && <FiltrosSinUso eligeComunidad={eligeComunidad} />}
      {children && <div className="space-y-4 px-4 pt-5 pb-8 md:px-6 md:pt-6">{children}</div>}
    </div>
  );
}

const SECCIONES = ["presupuesto", "ofertas", "organos", "comunidades"];

/** Lo que se ve hasta que llegan los datos: la frase, el dibujo y los cuatro paneles. */
export function CargandoMercado() {
  return (
    <Vista
      banda={
        <div role="status" aria-label="Cargando el mercado" className="px-4 pt-5 pb-6 md:px-6 md:pt-8">
          <Skeleton className="h-10 w-full max-w-155" />
          <Skeleton className="mt-2.5 h-10 w-4/5 max-w-110" />
          <Skeleton className="mt-5 h-4 w-11/12 max-w-130" />
          <Skeleton className="mt-10 h-48 w-full rounded-xl" />
        </div>
      }
    >
      <div aria-hidden="true" className="border-divider bg-card grid rounded-xl border @4xl:grid-cols-[7fr_5fr]">
        {SECCIONES.map((seccion) => (
          <div key={seccion} className="space-y-2 p-5 md:p-7">
            <Skeleton className="h-5 w-3/5" />
            <Skeleton className="h-3.5 w-4/5" />
            <Skeleton className="mt-5 h-36 w-full" />
          </div>
        ))}
      </div>
    </Vista>
  );
}

export function FalloMercado({
  error,
  onReintentar,
  reintentando,
}: {
  error: unknown;
  onReintentar: () => void;
  reintentando: boolean;
}) {
  return (
    <Vista
      banda={
        <div role="alert" className="px-4 pt-5 pb-10 md:px-6 md:pt-8">
          <FraseBanda primera="El mercado no se ha podido cargar." />
          <p className="text-tf-lede text-rail-foreground mt-3 max-w-[65ch] font-normal text-pretty">
            No es que no haya licitaciones. {getErrorMessage(error)} Si sigue igual, entra en Licitaciones, que va
            aparte.
          </p>
          <div className="mt-6 flex flex-wrap gap-3">
            <Button size="lg" className="px-5 max-md:h-12" disabled={reintentando} onClick={onReintentar}>
              Reintentar
            </Button>
            <Button asChild size="lg" variant="outline" className="px-5 max-md:h-12">
              <Link href="/detalle">Ir a Licitaciones</Link>
            </Button>
          </div>
        </div>
      }
    />
  );
}
