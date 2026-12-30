"use client";

import { useMemo } from "react";
import { AvisoSinPerfil, faltaPerfil } from "@/components/aviso-sin-perfil";
import { CotaScore } from "@/components/console/chip-banda";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { EnlaceIr, Panel, PanelEmpty, PanelError, PanelTitle } from "@/components/console/panel";
import { plazoVisual, tonoPlazo } from "@/components/pursuits/pursuit-presenters";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Skeleton } from "@/components/ui/skeleton";
import { useRadar } from "@/hooks/use-radar";
import { useSeguimiento } from "@/hooks/use-seguimiento";
import { useFilters } from "@/lib/filters";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn, EMPTY, formatCompactCurrency, formatNumber } from "@/lib/utils";

/** Filas que llenan el alto de «Tus oportunidades», al lado. */
export const VISIBLES_PARA_TI = 7;

function useBandejaDelAmbito() {
  const { tecnologias } = useFilters();
  return useRadar(tecnologias[0] ?? null);
}

/** Lo mismo que decide el aviso de «Para ti», para quien lo diga en su lugar. */
export function useFaltaPerfil(): boolean {
  const radar = useBandejaDelAmbito();
  return !radar.error && faltaPerfil(radar.data?.signals);
}

/**
 * Para ti — lo primero de la bandeja del Radar, en la pantalla de entrada.
 *
 * El Resumen decía qué vence y qué cambió, pero no qué conviene mirar: eso
 * estaba un clic más allá, en el Radar. Aquí van las primeras señales de la
 * bandeja con su puntuación en su cota (`CotaScore`), sin triaje: descartar,
 * seguir o abrir la oportunidad siguen siendo del Radar, que es donde está el
 * desglose.
 *
 * Es la misma bandeja que la del Radar, no otra: el mismo ranking
 * (`useRadar`, con la primera tecnología del ámbito, como `useRadarConsola`),
 * las descartadas y las que ya son una oportunidad fuera por el backend, y las
 * que ya sigues fuera aquí, con el mismo filtro. El orden es el del backend (ADR-014): no se reordena nada.
 */
export function ParaTi({ avisarSinPerfil = true }: { avisarSinPerfil?: boolean }) {
  const radar = useBandejaDelAmbito();
  const seguidas = useSeguimiento("licitacion").ids;

  const bandeja = useMemo(
    () => (radar.data?.items ?? []).filter((tender) => !seguidas.has(tender.id_externo)),
    [radar.data?.items, seguidas],
  );
  const filas = bandeja.slice(0, VISIBLES_PARA_TI);
  // El ranking llega recortado: sin decir de cuántas, su tope parecía lo pendiente.
  const recortado = radar.data != null && radar.data.total > radar.data.items.length;

  return (
    <Panel className="flex min-w-0 flex-col">
      <section aria-labelledby="resumen-para-ti" className="contents">
        <PanelTitle
          as="h2"
          id="resumen-para-ti"
          title="Para ti"
          hint={
            bandeja.length === 0
              ? "lo primero de tu bandeja del Radar"
              : recortado
                ? `Las mejores de ${formatNumber(radar.data?.total)} en tu Radar · por score`
                : `${formatNumber(bandeja.length)} por revisar en tu bandeja · por score`
          }
          actions={<EnlaceIr href="/radar">Abrir el Radar</EnlaceIr>}
          className="mb-2"
        />
        {avisarSinPerfil && !radar.error && <AvisoSinPerfil signals={radar.data?.signals} className="mb-2" />}

        {radar.error ? (
          <PanelError
            variant="inline"
            title="No se pudo cargar tu bandeja"
            error={radar.error}
            onRetry={() => void radar.refetch()}
          />
        ) : radar.isLoading ? (
          Array.from({ length: VISIBLES_PARA_TI }, (_, indice) => (
            <Skeleton key={indice} className="border-divider-subtle h-14 w-full rounded-none border-t" />
          ))
        ) : filas.length === 0 ? (
          <PanelEmpty
            title={
              recortado
                ? `Ya sigues las ${formatNumber(radar.data?.items.length)} mejores`
                : "Nada por revisar en tu bandeja"
            }
            hint={
              recortado
                ? "Quedan más abiertas, con menos puntuación, en Licitaciones."
                : "Aquí salen las licitaciones abiertas con mejor puntuación, en cuanto el Radar las puntúa."
            }
          />
        ) : (
          <ul className="flex flex-col">
            {filas.map((tender) => {
              const plazo = plazoVisual(tender.fecha_limite);
              return (
                <li key={tender.id_externo} className="border-divider-subtle border-t">
                  <EnlaceFicha
                    idExterno={tender.id_externo}
                    className="hover:bg-primary-hover active:bg-primary-selected -mx-2 grid min-h-14 grid-cols-[48px_minmax(0,1fr)_auto] items-center gap-x-3 rounded-md px-2 py-2 transition-colors active:duration-0 sm:grid-cols-[48px_minmax(0,1fr)_auto_72px_40px]"
                  >
                    <span>
                      <CotaScore score={tender.score} banda={tender.band} size="md" />
                      <span className="sr-only"> {tender.band}. </span>
                    </span>
                    <span className="min-w-0">
                      <span className="text-tf-body block truncate font-medium">
                        <TituloLicitacion titulo={tender.titulo ?? tender.id_externo} unaLinea="siempre" />
                      </span>
                      <span className="text-tf-meta text-muted-foreground block truncate">
                        {[tender.organo_contratacion, tender.ccaa].filter(Boolean).join(" · ")}
                      </span>
                    </span>
                    <span className="bg-muted text-tf-micro text-muted-foreground hidden max-w-32 truncate rounded-md px-1.5 py-0.5 font-medium sm:inline">
                      {nombreTecnologia(tender.tecnologia)}
                    </span>
                    <span className="tf-tnum text-tf-body text-right font-medium">
                      {tender.importe != null ? formatCompactCurrency(tender.importe) : EMPTY}
                    </span>
                    <span
                      className={cn(
                        "tf-tnum text-tf-body hidden text-right sm:block",
                        plazo ? tonoPlazo(plazo, "text-muted-foreground") : "text-muted-foreground",
                      )}
                    >
                      {plazo && plazo.dias >= 0 ? `${plazo.dias} d` : EMPTY}
                      <span className="sr-only"> para presentar</span>
                    </span>
                  </EnlaceFicha>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </Panel>
  );
}
