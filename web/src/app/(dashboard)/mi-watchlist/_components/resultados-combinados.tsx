"use client";

/**
 * Todo lo que traen las reglas activas (o la que se mira a solas), ya sin duplicados. Solo llega lo que sigue a
 * tiempo (lo decide la API); aquí se ordena, se dice qué regla trajo cada cosa y se hace algo con ella.
 */

import { useMemo, useRef, useState } from "react";
import { X } from "lucide-react";
import { Aviso } from "@/components/console/aviso";
import { EnlaceIr, PanelEmpty, PanelError, SUPERFICIE_PANEL } from "@/components/console/panel";
import { SeguirBoton } from "@/components/seguir-boton";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Pursuit } from "@/hooks/use-pursuits";
import { estadoLabel } from "@/lib/estados";
import { RUTA_RADAR_ALERTAS } from "@/lib/radar-alertas";
import { cn, formatDate, formatNumber } from "@/lib/utils";
import { useAccionesResultado } from "../_hooks/use-acciones-resultado";
import { MAX_POR_REGLA } from "../_hooks/use-resultados-combinados";
import { esNueva, llegoTarde, porPlazo, porReciente, type ResultadoCombinado } from "../_hooks/watchlist-matches";
import type { ApiRule } from "../_hooks/watchlist-rule-types";
import { origenDe } from "../_lib/vigilancia";
import { CabeceraLista, type OrdenLista } from "./cabecera-lista";
import { enfocarVecina, FilaLicitacion } from "./fila-licitacion";
import { ListaCargando } from "./lista-cargando";
import { OportunidadDeFila } from "./oportunidad-de-fila";

/** Filas antes de «Ver todas»: lo que toca está encima, y con más lo que vence quedaba varias pantallas abajo. */
const VISIBLES = 8;

const SIN_OPORTUNIDADES: ReadonlyMap<string, Pursuit["id"]> = new Map();

function resumen(resultados: ResultadoCombinado[], descartadas: number): string {
  const nuevas = resultados.filter((r) => esNueva(r)).length;
  return [
    nuevas > 0 && (nuevas === 1 ? "1 nueva" : `${formatNumber(nuevas)} nuevas`),
    descartadas > 0 &&
      (descartadas === 1 ? "1 descartada o pospuesta" : `${formatNumber(descartadas)} descartadas o pospuestas`),
  ]
    .filter(Boolean)
    .join(" · ");
}

export function ResultadosCombinados({
  combined,
  reglas = [],
  soloDe,
  enJuego = SIN_OPORTUNIDADES,
  descartadas = 0,
  loading,
  error,
  sinRespuesta = 0,
  recortada = false,
  onRetry,
}: {
  combined: ResultadoCombinado[] | undefined;
  /** Las reglas activas, para nombrar la que trajo cada resultado. */
  reglas?: ApiRule[];
  /** El nombre de la regla que se mira a solas. */
  soloDe?: string;
  /** Las que ya son oportunidad, con la suya: en vez de abrirla otra vez, se va a ella. */
  enJuego?: ReadonlyMap<string, Pursuit["id"]>;
  /** Resultados que no se enseñan porque ya se descartaron o se pospusieron. */
  descartadas?: number;
  loading: boolean;
  error?: unknown;
  /** Reglas que no respondieron; las demás sí, así que la lista es parcial. */
  sinRespuesta?: number;
  /** Alguna regla trae más de lo que devuelve la API de una vez. */
  recortada?: boolean;
  onRetry?: () => void;
}) {
  const [orden, setOrden] = useState<OrdenLista>("plazo");
  const filas = useMemo(
    () => [...(combined ?? [])].sort((a, b) => (orden === "plazo" ? porPlazo(a, b) : porReciente(a, b))),
    [combined, orden],
  );
  const origen = origenDe(reglas);
  // Vacía y con reglas sin responder no es un cero: no se sabe qué traen.
  const incompleta = sinRespuesta > 0 && filas.length === 0;
  const sabidas = combined && !loading && !error && !incompleta;
  const cuantas = recortada
    ? `las ${formatNumber(filas.length)} más recientes`
    : filas.length === 1
      ? "1 abierta"
      : `${formatNumber(filas.length)} abiertas`;
  const deTodas = recortada
    ? `Las ${formatNumber(filas.length)} más recientes de tus reglas`
    : `${cuantas} en tus reglas`;

  return (
    <section aria-label="Resultados de tus reglas">
      <CabeceraLista
        titulo={!sabidas ? "Resultados de tus reglas" : soloDe ? `${soloDe}: ${cuantas}` : deTodas}
        resumen={sabidas ? resumen(combined, descartadas) : undefined}
        orden={orden}
        onOrden={setOrden}
        recientes="Más recientes"
        recurso="resultados-reglas"
        filas={loading || error ? [] : filas}
        columna={{ titulo: "Regla", valor: origen }}
      />

      {sinRespuesta > 0 && !error && (
        <Aviso tone="warning" className="mb-2">
          {sinRespuesta === 1
            ? "Una de tus reglas no respondió: la lista puede estar incompleta."
            : `${formatNumber(sinRespuesta)} de tus reglas no respondieron: la lista puede estar incompleta.`}
        </Aviso>
      )}
      {recortada && !error && (
        <Aviso tone="info" className="mb-2">
          {soloDe ? "Esta regla" : "Alguna regla"} trae más de {MAX_POR_REGLA} licitaciones y aquí están las más
          recientes. Acótala para verlas todas.
        </Aviso>
      )}
      {error ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar los resultados de tus reglas"
          error={error}
          onRetry={onRetry}
        />
      ) : loading ? (
        <ListaCargando />
      ) : filas.length > 0 ? (
        <ListaResultados
          filas={filas}
          enJuego={enJuego}
          // Con una sola regla, decir cuál trajo cada fila es repetir su nombre.
          origen={reglas.length > 1 && !soloDe ? origen : undefined}
          // El motivo que guarda la fila es el de la primera regla que la trajo.
          conBanda={(fila) => Boolean(reglas.find((r) => r.id === fila.reglas[0])?.banda_min)}
        />
      ) : incompleta ? (
        <Button variant="outline" size="sm" onClick={onRetry}>
          Reintentar
        </Button>
      ) : descartadas > 0 ? (
        <PanelEmpty
          title="No queda nada por revisar"
          hint={`Ya descartaste o pospusiste todo lo que ${soloDe ? "trae esta regla" : "traen tus reglas"}. Lo que se publique a partir de ahora aparecerá aquí.`}
        />
      ) : soloDe ? (
        <PanelEmpty
          title="Esta regla no trae ninguna licitación abierta"
          hint="Cuando salga una, aparecerá aquí. Si esperabas alguna, edita la regla y quita o afloja un criterio: el importe mínimo y la comunidad suelen ser los que más recortan."
        />
      ) : (
        // Qué hacer con un vacío (C7.3): cada criterio de una regla
        // restringe, así que la salida es aflojar alguno.
        <PanelEmpty
          title="Ninguna licitación abierta coincide con tus reglas activas"
          hint="Cada criterio de una regla se suma a los demás: edita la regla y quita o afloja alguno (el importe mínimo o la comunidad autónoma suelen ser los que más recortan)."
        />
      )}
    </section>
  );
}

function ListaResultados({
  filas,
  enJuego,
  origen,
  conBanda,
}: {
  filas: ResultadoCombinado[];
  enJuego: ReadonlyMap<string, Pursuit["id"]>;
  origen?: (fila: ResultadoCombinado) => string;
  /**
   * La trajo una regla con banda mínima: su motivo dice la banda de la fila. En
   * las demás solo repetía los criterios, que ya están en la tarjeta de la regla.
   */
  conBanda: (fila: ResultadoCombinado) => boolean;
}) {
  const [todas, setTodas] = useState(false);
  const lista = useRef<HTMLUListElement>(null);
  const { puede, abrir, abriendo, descartar } = useAccionesResultado();
  const visibles = todas ? filas : filas.slice(0, VISIBLES);

  return (
    <>
      <ul ref={lista} className={cn(SUPERFICIE_PANEL, "divide-divider divide-y")}>
        {visibles.map((fila, i) => {
          const titulo = fila.titulo ?? fila.id_externo;
          return (
            <FilaLicitacion
              key={fila.id_externo}
              licitacion={fila}
              // Todo lo que llega está abierto: solo se dice el estado que no es «Publicada» (un anuncio previo…).
              estado={
                fila.estado &&
                estadoLabel(fila.estado) !== "Publicada" && <StatusBadge value={fila.estado} kind="estado" />
              }
              acciones={
                <>
                  <SeguirBoton
                    targetType="licitacion"
                    targetId={fila.id_externo}
                    variante="icono"
                    icono="estrella"
                    nombreAccesible={{
                      seguir: `Guardar en favoritos: ${titulo}`,
                      dejar: `Quitar de favoritos: ${titulo}`,
                    }}
                  />
                  {puede && (
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          className="text-muted-foreground"
                          aria-label={`Descartar: ${titulo}`}
                          data-descartar
                          onClick={() => {
                            void descartar(fila);
                            enfocarVecina(lista.current, "[data-descartar]", i);
                          }}
                        >
                          <X aria-hidden="true" />
                        </Button>
                      </TooltipTrigger>
                      <TooltipContent>Descartar, también en el Radar</TooltipContent>
                    </Tooltip>
                  )}
                  <OportunidadDeFila
                    licitacion={fila}
                    pursuit={enJuego.get(fila.id_externo)}
                    sePuedeAbrir={puede}
                    abriendo={abriendo}
                    onAbrir={abrir}
                  />
                </>
              }
            >
              <p className="text-tf-meta text-muted-foreground mt-1 flex min-w-0 items-center gap-1.5">
                {esNueva(fila) && (
                  <Badge variant="success" size="sm" className="flex-none">
                    Nueva
                  </Badge>
                )}
                <span className="line-clamp-2 sm:line-clamp-1">
                  {[
                    fila.organo_contratacion,
                    // Sin esto, «Nueva» junto a una publicación vieja parece un error; delante, no lo come el recorte.
                    llegoTarde(fila) && `Llegada a Outvey ${formatDate(fila.primera_extraccion)}`,
                    fila.fecha_publicacion && `Publicada ${formatDate(fila.fecha_publicacion)}`,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </p>
              {/* En su línea: detrás de un órgano largo, el recorte se la comía. */}
              {origen && (
                <p className="text-tf-micro text-muted-foreground wrap-anywhere">
                  {`${fila.reglas.length > 1 ? "Reglas" : "Regla"}: ${origen(fila)}`}
                </p>
              )}
              {fila.motivo && conBanda(fila) && (
                <p className="text-tf-micro text-muted-foreground wrap-anywhere">{fila.motivo}</p>
              )}
            </FilaLicitacion>
          );
        })}
      </ul>
      <div className="text-tf-meta text-muted-foreground mt-3 flex flex-wrap items-center gap-x-1.5 gap-y-2">
        {filas.length > VISIBLES && (
          <Button
            variant="outline"
            size="sm"
            className="mr-3"
            aria-expanded={todas}
            onClick={() => setTodas((t) => !t)}
          >
            {todas ? "Ver menos" : `Ver las ${formatNumber(filas.length)}`}
          </Button>
        )}
        Las que tienen plazo y aún no son oportunidad están también en el Radar, por puntuación.
        <EnlaceIr href={RUTA_RADAR_ALERTAS} className="text-tf-meta">
          Revisarlas en el Radar
        </EnlaceIr>
      </div>
    </>
  );
}
