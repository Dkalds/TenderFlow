"use client";

/**
 * Pendiente, día a día: un titular que dice qué hay hoy y qué cierra en siete
 * días, la tira de los próximos catorce y, debajo, todo lo que hay que hacer en el
 * orden en que toca.
 *
 * El día que se pulsa en la tira no va en la URL: marca su bloque y lleva a él,
 * no recorta nada.
 */

import * as React from "react";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { SUPERFICIE_PANEL } from "@/components/console/superficie";
import { FraseBanda } from "@/components/layout/banda";
import { MARCO } from "@/components/layout/marco";
import { VistaMarcoEsqueleto } from "@/components/layout/marco-esqueleto";
import { Button } from "@/components/ui/button";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import { cn, formatNumber } from "@/lib/utils";
import type { Agenda } from "../../_hooks/use-agenda";
import { AvisoParcial } from "../agenda/aviso-parcial";
import { destinoDe } from "../agenda/agenda-meta";
import { Bloque } from "./bloque";
import { Lateral } from "./lateral";
import { Pie } from "./pie";
import { bloquesDe, contadorDeEnlace, FILTROS, type FiltroDias, pasa, repartir, tieneElDia } from "./reparto";
import { loSiguiente, titularDe } from "./texto";
import { Tira } from "./tira";

function Filtros({
  filas,
  agenda,
  onFiltrar,
}: {
  filas: readonly PipelineAgendaItem[];
  agenda: Agenda;
  onFiltrar: (filtro: FiltroDias | null) => void;
}) {
  const { filtroDias } = agenda;
  const enlace = contadorDeEnlace(filtroDias);
  const opciones: { key: FiltroDias | null; label: string }[] = [{ key: null, label: "Todo" }, ...FILTROS];
  if (enlace) opciones.push({ key: enlace.key, label: enlace.frase.charAt(0).toUpperCase() + enlace.frase.slice(1) });
  return (
    <div role="group" aria-label="Qué se ve" className="flex flex-wrap gap-2">
      {opciones.map(({ key, label }) => (
        <Button
          key={label}
          type="button"
          size="sm"
          variant={filtroDias === key ? "tinted" : "outline"}
          aria-pressed={filtroDias === key}
          className="diana-tactil"
          onClick={() => onFiltrar(key)}
        >
          {label}
          <span className="tf-tnum">{formatNumber(filas.filter((item) => pasa(item, key)).length)}</span>
        </Button>
      ))}
      <Button
        type="button"
        size="sm"
        variant={agenda.soloMios ? "tinted" : "outline"}
        aria-pressed={agenda.soloMios}
        className="diana-tactil"
        onClick={agenda.alternarSoloMios}
      >
        Solo míos
      </Button>
    </div>
  );
}

/** Lo que se dice donde no hay filas: por qué, y cómo salir de ahí. */
function vacioDe(agenda: Agenda): { titulo: string; texto: string; radar?: boolean } {
  const { filtroDias } = agenda;
  if (agenda.compromisos.length > 0 && filtroDias) {
    const enlace = contadorDeEnlace(filtroDias);
    return {
      titulo: enlace ? `Ya no queda nada en «${enlace.frase}»` : FILTROS.find(({ key }) => key === filtroDias)!.vacio,
      texto: "Hay otras cosas en la agenda que este filtro no enseña.",
    };
  }
  if (agenda.soloMios) {
    return { titulo: "No llevas nada ahora mismo", texto: "Puede haber cosas del resto del equipo." };
  }
  if (agenda.conAmbito) {
    return {
      titulo: "Nada en este ámbito",
      texto: "Estás viendo solo unas tecnologías o comunidades. Quita el filtro de arriba para ver el resto.",
      radar: true,
    };
  }
  return {
    titulo: "Aquí verás qué toca cada día",
    texto: "Plazos de presentación, decisiones y tareas de las licitaciones que sigas, ordenados por día.",
    radar: true,
  };
}

function Vacio({ agenda }: { agenda: Agenda }) {
  const { titulo, texto, radar } = vacioDe(agenda);
  return (
    <div className="flex flex-col items-center px-6 py-10 text-center">
      <h3 className="font-display text-tf-title font-semibold text-balance">{titulo}</h3>
      <p className="text-tf-body text-muted-foreground mt-1.5 mb-4 max-w-[52ch] text-pretty">{texto}</p>
      {radar ? (
        <Button asChild>
          <Link href="/radar">Buscar en el Radar</Link>
        </Button>
      ) : (
        <Button type="button" variant="outline" onClick={agenda.verTodo}>
          Ver todo
        </Button>
      )}
    </div>
  );
}

export function Dias({ agenda }: { agenda: Agenda }) {
  const { compromisos, filtroDias } = agenda;
  // El día es el de la respuesta, que es cuando se contó `dias_restantes`: con la
  // pestaña abierta toda la noche, los dos cambian a la vez. Antes, el de entrada.
  const [entrada] = React.useState(() => Date.now());
  const ahora = new Date(agenda.recibida || entrada);

  const { principal, presentadas, renovar } = React.useMemo(() => repartir(compromisos), [compromisos]);
  const ofertas = React.useMemo(
    () =>
      new Map(
        compromisos
          .filter(({ kind, pursuit_id }) => kind === "pursuit" && pursuit_id != null)
          .map((item) => [item.pursuit_id!, item]),
      ),
    [compromisos],
  );
  // Si todo lo lleva la misma persona, repetir su nombre en cada fila no dice nada.
  const conResponsable = new Set(compromisos.flatMap(({ responsible_name }) => responsible_name ?? [])).size > 1;
  const filas = principal.filter((item) => pasa(item, filtroDias));
  const bloques = bloquesDe(filas, { conHuecos: filtroDias == null });

  // Los filtros de siempre son de la lista por días. El contador de un enlace
  // cuenta también lo de al lado: si no lo recortara, su número no cuadraría.
  const deEnlace = contadorDeEnlace(filtroDias) != null;
  const alLado = (items: readonly PipelineAgendaItem[]) =>
    deEnlace ? items.filter((item) => pasa(item, filtroDias)) : items;
  const lateral = { presentadas: alLado(presentadas), renovar: alLado(renovar) };
  const hayLateral = lateral.presentadas.length + lateral.renovar.length > 0;
  const soloLateral = deEnlace && filas.length === 0 && hayLateral;

  const [elegido, setElegido] = React.useState<number | null>(null);
  const raiz = React.useRef<HTMLDivElement>(null);
  const porIr = React.useRef(false);
  const irA = (dia: number) => {
    porIr.current = true;
    setElegido(dia);
    if (!bloques.some((bloque) => tieneElDia(bloque, dia))) agenda.filtrar(null);
  };

  /**
   * Resolver una fila quita de la pantalla el botón que se acaba de pulsar, y el
   * foco cae al documento. React no avisa con `blur` de lo que desmonta, así que
   * `dentro` sigue en alto y el foco pasa a la fila que ocupa su sitio.
   */
  const dentro = React.useRef(false);
  const ultimaFila = React.useRef(0);
  const alEnfocar = (event: React.FocusEvent) => {
    dentro.current = true;
    const fila = event.target.closest<HTMLElement>("[data-fila]");
    const todas = [...(raiz.current?.querySelectorAll<HTMLElement>("[data-fila]") ?? [])];
    if (fila && todas.includes(fila)) ultimaFila.current = todas.indexOf(fila);
  };
  React.useEffect(() => {
    if (porIr.current) {
      const bloque = raiz.current?.querySelector<HTMLElement>("[data-elegido]");
      if (!bloque) return;
      porIr.current = false;
      bloque.scrollIntoView?.({ block: "start" });
      bloque.focus({ preventScroll: true });
      return;
    }
    if (!dentro.current || document.activeElement !== document.body) return;
    const todas = raiz.current?.querySelectorAll<HTMLElement>("[data-fila]");
    const suya = todas?.[Math.min(ultimaFila.current, todas.length - 1)];
    (suya?.querySelector("a") ?? raiz.current?.querySelector<HTMLElement>('[data-dia][tabindex="0"]'))?.focus();
  });

  if (agenda.isLoading) {
    return (
      <div role="status" aria-label="Cargando la agenda" className="h-full">
        <VistaMarcoEsqueleto />
      </div>
    );
  }

  const vacia = compromisos.length === 0;
  const titular = titularDe(principal, agenda.data?.contadores?.plazo_semana_importe_eur, ahora);

  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- no es una interacción: solo apunta dónde está el foco, para devolverlo cuando desaparece el botón que lo tenía
    <div
      ref={raiz}
      role="group"
      aria-label="Tus compromisos por días"
      onFocus={alEnfocar}
      onBlur={() => (dentro.current = false)}
      className="@container h-full overflow-y-auto"
    >
      <div className={cn(MARCO, "pb-4 md:pb-6")}>
        <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-5 px-4 pt-5 md:px-6 md:pt-8 @5xl:flex-nowrap">
          <div className="min-w-0">
            <FraseBanda
              primera={vacia ? "Nada en la agenda." : titular.primera}
              segunda={vacia ? "Empieza por el Radar." : titular.segunda}
            />
            {!vacia && titular.frase && (
              <p className="text-tf-lede text-rail-foreground mt-3 max-w-[65ch] font-normal text-pretty">
                {titular.frase}
              </p>
            )}
          </div>
          {titular.urge && (
            <div className="flex flex-col items-start gap-2 @5xl:max-w-80 @5xl:flex-none @5xl:items-end @5xl:text-right">
              <Button asChild size="lg" className="px-5 max-md:h-12">
                <Link href={destinoDe(titular.urge.item)}>
                  Decidir si te presentas
                  <ArrowRight aria-hidden="true" />
                </Link>
              </Button>
              <p className="text-tf-meta text-rail-foreground max-w-[44ch] text-pretty">{titular.urge.pie}</p>
            </div>
          )}
        </div>
        <Tira filas={principal} ahora={ahora} elegido={elegido} onIr={irA} />
      </div>

      <div className="space-y-4 px-4 pt-5 pb-8 md:px-6 md:pt-6">
        <AvisoParcial data={agenda.data} />
        {(!vacia || agenda.soloMios || filtroDias) && (
          <Filtros
            filas={principal}
            agenda={agenda}
            onFiltrar={(filtro) => {
              setElegido(null);
              agenda.filtrar(filtro);
            }}
          />
        )}
        <div
          className={cn("grid items-start gap-5", hayLateral && !soloLateral && "@6xl:grid-cols-[minmax(0,1fr)_19rem]")}
        >
          {!soloLateral && (
            <div
              tabIndex={-1}
              // Sin filas no hay bloque al que ir: un día de la tira lleva aquí.
              data-elegido={(filas.length === 0 && filtroDias == null && elegido != null) || undefined}
              className={cn(SUPERFICIE_PANEL, "scroll-mt-3 overflow-hidden outline-none")}
            >
              {filas.length === 0 ? (
                filtroDias == null && hayLateral ? (
                  <p className="text-tf-body text-muted-foreground px-5 py-6">
                    Ningún plazo ni tarea por delante. Lo que tienes no es de un día concreto.
                  </p>
                ) : (
                  <Vacio agenda={agenda} />
                )
              ) : (
                bloques.map((bloque) => (
                  <Bloque
                    key={
                      bloque.tipo === "dia"
                        ? `dia-${bloque.dia}`
                        : bloque.tipo === "hueco"
                          ? `hueco-${bloque.desde}`
                          : bloque.tipo
                    }
                    bloque={bloque}
                    agenda={agenda}
                    ahora={ahora}
                    ofertas={ofertas}
                    conResponsable={conResponsable}
                    elegido={elegido != null && tieneElDia(bloque, elegido)}
                    siguiente={loSiguiente(bloques, ahora)}
                  />
                ))
              )}
            </div>
          )}
          <Lateral {...lateral} agenda={agenda} ahora={ahora} />
        </div>
        <Pie agenda={agenda} />
      </div>
    </div>
  );
}
