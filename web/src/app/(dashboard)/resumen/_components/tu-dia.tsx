"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { ChevronDown } from "lucide-react";
import { Aviso, EnlaceIr, Panel, PanelError, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useFilters } from "@/lib/filters";
import { cn, formatNumber } from "@/lib/utils";
import { type AgendaBanda, bandaDe } from "@/app/(dashboard)/mi-pipeline/_components/agenda/agenda-meta";
import { usePipelineAgenda } from "@/hooks/use-pursuits";
import { compromisosDe } from "./tu-dia-compromisos";
import { SemanaEnCarriles, TiraDeDias } from "./tu-dia-semana";
import { diasDeLaSemana, semanaEnCarriles } from "./tu-dia-semana-data";

/**
 * Tu día — la portada del Resumen: qué tengo que hacer hoy.
 *
 * El Resumen abría con «Total licitaciones 148.320 / Órganos únicos 2.104»:
 * una radiografía del mercado español en la pantalla de entrada de un producto
 * cuyo usuario abre la aplicación para saber **qué tiene que hacer hoy**. Todo
 * lo personal —plazos de presentación, tareas propias, contratos que entran en
 * su ventana de relicitación, señales sin triar— vivía dos clics más allá, en
 * la Agenda, y la entrada no daba ni una pista de que existiera.
 *
 * No hay analítica nueva: los contadores y las bandas de urgencia los calcula
 * el backend en `GET /pursuits/agenda` (ADR-014), el mismo endpoint que alimenta
 * la Agenda. Aquí sólo se recorta a los tres primeros tramos y se enseñan como
 * semana, con tres compromisos por día; la agenda completa sigue siendo su
 * pantalla.
 *
 * **Un titular y un botón** (2026-12-30). El primer contador que no está a cero,
 * en el orden de `compromisosDe`, es el titular de la pantalla y lleva su acción
 * al lado; los demás van debajo, cada uno enlazado a su filtro de la Agenda. Antes
 * eran dos cifras en caja del mismo tamaño que las tres tarjetas vecinas, y nada
 * decía por dónde empezar.
 *
 * **El vocabulario visual se importa de la Agenda** (`agenda-meta.ts`): iconos,
 * chips y el nombre de cada clase de fecha. Con dos mapas separados, la misma
 * fila se leía de dos maneras según por dónde entraras — y el que estaba aquí
 * ni siquiera conocía `tarea` ni `contrato`, así que las pintaba a las dos con
 * el icono de otra cosa.
 *
 * **La semana, primero como perfil y luego en carriles** (`tu-dia-semana.tsx`).
 * La tira de días enseña cuánto cae cada día; «Ver la semana» abre qué es, en un
 * carril por día, colocado por los `dias_restantes` que manda el backend. Los
 * carriles van plegados por defecto (2026-10-31): miden 260 px y empujaban la
 * bandeja fuera de la primera pantalla.
 */

/** Tramos que caben en una banda de entrada: lo vencido, lo de hoy y la semana. */
const URGENTES: AgendaBanda[] = ["vencida", "hoy", "semana"];

const TITULAR = "font-display text-tf-display xl:text-tf-hero font-semibold text-pretty";

/** «Go/No-Go» entero en una línea: el guion lo partía en «Go/No-» y «Go» a 768 px. */
function sinPartir(texto: string) {
  const [antes, despues] = texto.split("Go/No-Go");
  if (despues === undefined) return texto;
  return (
    <>
      {antes}
      <span className="whitespace-nowrap">Go/No-Go</span>
      {despues}
    </>
  );
}

export function TuDia() {
  const { tecnologias, ccaas } = useFilters();
  const { data, isPending, error, refetch } = usePipelineAgenda({
    soloMios: false,
    // El backend acepta listas desde 2026-09-21: el ámbito entero viaja, así
    // que ya no hay que avisar de que sólo se aplicaba el primer valor.
    tecnologia: tecnologias.length ? tecnologias.join(",") : null,
    ccaa: ccaas.length ? ccaas.join(",") : null,
  });

  // Por el tramo de la fila y no por su urgencia: un plazo que pasó sin oferta
  // sigue teniendo urgencia `vencida`, pero ya no es trabajo de esta semana —
  // la Agenda lo pinta aparte, como algo que cerrar— y aquí llenaba el carril
  // «Vencido» con lo que no se puede hacer. Un plazo del pliego sin fecha va en
  // el tramo de su oportunidad, pero no es de ningún día: aquí no cuenta.
  const urgentes = useMemo(
    () => (data?.items ?? []).filter((i) => URGENTES.includes(bandaDe(i)) && i.urgencia !== "sin_fecha"),
    [data?.items],
  );
  // eslint-disable-next-line react-hooks/purity
  const hoy = useMemo(() => new Date(Date.now()), []);
  const tramos = useMemo(() => semanaEnCarriles(urgentes, hoy), [urgentes, hoy]);
  const dias = useMemo(() => diasDeLaSemana(urgentes, hoy), [urgentes, hoy]);
  const [verSemana, setVerSemana] = useState(false);

  // Los contadores de la franja de la Agenda, que miran solo las oportunidades
  // vivas. Una API anterior a ellos no los manda: ahí se enseñan los de
  // siempre, que es lo que esta banda pintaba, en vez de quedarse sin titular.
  const kpis = data?.kpis;
  const franja = data?.contadores;
  const compromisos = kpis
    ? compromisosDe({
        plazos: franja?.plazo_semana ?? kpis.vence_semana,
        plazosImporte: franja?.plazo_semana_importe_eur ?? kpis.vence_semana_importe_eur,
        acciones: franja?.accion_vencida ?? kpis.acciones_hoy,
        goNoGo: franja?.go_no_go ?? kpis.go_no_go_pendientes,
        sinAccion: franja?.sin_paso ?? kpis.sin_proxima_accion,
      })
    : [];
  const [foco, ...resto] = compromisos;
  const pasados = franja?.plazo_pasado ?? 0;
  const recortada = data?.pursuits_truncados || data?.tareas_truncadas || data?.senales_truncadas;
  const semanaVacia = !isPending && urgentes.length === 0;
  // Sin nada que hacer, «Tu día» es una frase: ocho días vacíos decían lo mismo
  // que esa frase, en seis veces el alto. Con la lista recortada los contadores
  // pueden quedarse cortos: tiene que salir el aviso de abajo, no una frase que
  // diga que no hay nada.
  const nadaPendiente = semanaVacia && kpis != null && !foco && pasados === 0 && !recortada;

  return (
    <Panel className="flex min-w-0 flex-col gap-5 md:py-5">
      <section aria-labelledby="resumen-tu-dia" className="contents">
        <PanelTitle
          as="h2"
          id="resumen-tu-dia"
          title="Tu día"
          hint="de tu organización"
          actions={<EnlaceIr href="/mi-pipeline?vista=agenda">Abrir agenda</EnlaceIr>}
          className="mb-0"
        />

        {error ? (
          // Un solo aviso por fallo (D6): el toast lo calla el `meta` de la
          // consulta, que vive en `usePipelineAgenda` (`hooks/use-pursuits.ts`).
          <PanelError
            variant="inline"
            title="No se pudo cargar tu agenda"
            error={error}
            onRetry={() => void refetch()}
          />
        ) : nadaPendiente ? (
          <div className="flex flex-col items-start gap-2">
            <p className={TITULAR}>Nada pendiente esta semana.</p>
            <p className="text-tf-body text-muted-foreground max-w-prose text-pretty">
              Sin Go/No-Go por decidir, sin oportunidades sin próximo paso y sin plazos en los próximos 7 días.
            </p>
            <Button asChild className="mt-2">
              <Link href="/radar">Buscar oportunidades en el Radar</Link>
            </Button>
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-4">
              <div className="min-w-0 flex-1 basis-72">
                {isPending ? (
                  // En móvil el titular parte en dos líneas y los contadores van uno
                  // bajo otro: sin ese hueco, la semana bajaba al llegar el dato.
                  <>
                    <div className={cn(TITULAR, "flex h-[1lh] items-center max-sm:h-[2lh]")}>
                      <Skeleton className="h-[0.8em] w-full max-w-md rounded-sm max-sm:h-[1.8em]" />
                    </div>
                    <div className="text-tf-body mt-2 flex h-[1lh] flex-col justify-between py-0.5 max-sm:h-[calc(2lh+2rem)] max-sm:py-1.5">
                      <Skeleton className="h-4 w-64 max-w-full rounded-sm" />
                      <Skeleton className="h-4 w-52 max-w-full rounded-sm sm:hidden" />
                    </div>
                  </>
                ) : (
                  <p className={TITULAR}>
                    {foco
                      ? sinPartir(foco.texto)
                      : semanaVacia
                        ? "Nada vence esta semana"
                        : `${formatNumber(urgentes.length)} ${urgentes.length === 1 ? "compromiso" : "compromisos"} esta semana`}
                  </p>
                )}
                {resto.length > 0 && (
                  // En móvil van uno bajo otro: con menos aire, la diana de cada uno tapaba la del vecino.
                  <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1 max-md:gap-y-4">
                    {resto.map((compromiso) => (
                      <li key={compromiso.filtro}>
                        <Link
                          href={`/mi-pipeline?filtro=${compromiso.filtro}`}
                          className="diana-tactil text-tf-body hover:text-primary tf-tnum underline decoration-[hsl(var(--border))] underline-offset-4 transition-colors max-md:inline-block max-md:py-1"
                        >
                          {compromiso.texto}
                        </Link>
                      </li>
                    ))}
                  </ul>
                )}
                {!isPending && !kpis && semanaVacia && (
                  <p className="text-tf-body text-muted-foreground mt-2">
                    Aquí salen los plazos, las tareas y las renovaciones de los próximos siete días.
                  </p>
                )}
              </div>
              {isPending ? (
                <Skeleton className="h-9 w-full rounded-md sm:hidden" />
              ) : foco ? (
                <Button asChild className="max-sm:w-full">
                  <Link href={`/mi-pipeline?filtro=${foco.filtro}`}>{foco.accion}</Link>
                </Button>
              ) : (
                semanaVacia && (
                  <Button asChild variant="outline" className="max-sm:w-full">
                    <Link href="/radar">Buscar oportunidades en el Radar</Link>
                  </Button>
                )
              )}
            </div>

            {/* `mt-auto`: si la cola de cierre de al lado es más alta, el aire
                queda entre el titular y la semana y no al pie. */}
            <div className="mt-auto flex min-w-0 flex-col gap-2">
              <div className="flex min-h-8 items-center gap-2 md:min-h-7">
                <h3 id="resumen-tu-dia-dias" className="text-tf-body font-semibold">
                  Próximos 7 días
                </h3>
                {semanaVacia && foco && (
                  <>
                    <span className="text-tf-meta text-muted-foreground min-w-0">Nada vence esta semana.</span>
                    <EnlaceIr href="/radar" className="ml-auto flex-none">
                      Buscar oportunidades en el Radar
                    </EnlaceIr>
                  </>
                )}
                {urgentes.length > 0 && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    aria-expanded={verSemana}
                    aria-controls="resumen-tu-dia-semana"
                    onClick={() => setVerSemana((abierta) => !abierta)}
                    className="-mr-2.5 ml-auto"
                  >
                    {verSemana ? "Ocultar la semana" : `Ver la semana · ${formatNumber(urgentes.length)}`}
                    <ChevronDown
                      className={cn("transition-transform duration-150", verSemana && "rotate-180")}
                      aria-hidden="true"
                    />
                  </Button>
                )}
              </div>
              {/* Cargando no se pintan días a cero: aún no se sabe si lo están. */}
              {isPending ? (
                <Skeleton className="h-[109px] w-full rounded-md" />
              ) : (
                <TiraDeDias dias={dias} etiquetadaPor="resumen-tu-dia-dias" />
              )}
            </div>

            {verSemana && urgentes.length > 0 && (
              <div id="resumen-tu-dia-semana" className="min-w-0">
                <SemanaEnCarriles tramos={tramos} />
              </div>
            )}

            {/* Lo que salió de los contadores no se calla: son oportunidades
                que nadie cerró, y el sitio donde se cierran es la Agenda. */}
            {pasados > 0 && (
              <Aviso
                tone="info"
                action={
                  <EnlaceIr href="/mi-pipeline?filtro=plazo_pasado">
                    {pasados === 1 ? "Cerrarla en la agenda" : "Cerrarlas en la agenda"}
                  </EnlaceIr>
                }
              >
                {/* «Ya no admite oferta» y no «plazo pasado»: cuentan también
                    las que están sobre una licitación resuelta, tenga o no
                    fecha límite. */}
                {pasados === 1
                  ? "1 oportunidad sigue abierta y ya no admite oferta."
                  : `${formatNumber(pasados)} oportunidades siguen abiertas y ya no admiten oferta.`}
              </Aviso>
            )}

            {/* La lista tiene un tope y se declara: unos contadores
                silenciosamente bajos se leen como «no tengo trabajo». */}
            {recortada && (
              <Aviso tone="warning">
                Hay más compromisos de los que caben en la lista: los contadores solo cuentan los que aparecen.
              </Aviso>
            )}
          </>
        )}
      </section>
    </Panel>
  );
}
