"use client";

/**
 * Todas las licitaciones que se siguen, con lo que se hace con cada una.
 *
 * Cada fila lleva su nota personal (CU-03), que se lee bajo el título y se
 * edita en la propia fila: una nota que obliga a abrir otra pantalla no se
 * escribe.
 */

import * as React from "react";
import { NotebookPen, Trash2 } from "lucide-react";
import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { CompararBoton } from "@/components/pliego/comparacion-bandeja";
import { EtiquetaChips } from "@/components/etiquetas/etiqueta-chips";
import { EtiquetasEditor } from "@/components/etiquetas/etiquetas-objeto";
import { useEtiquetasDe } from "@/hooks/use-etiquetas";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { useLicitacionesConPursuit } from "@/hooks/use-pursuits";
import { useAddWatchlistItem, useRemoveWatchlistItem, type WatchlistItem } from "@/hooks/use-watchlist-items";
import { estaCerrada } from "@/lib/estados";
import { toast } from "@/lib/toast";
import { cn, formatNumber, truncate } from "@/lib/utils";
import { useAccionesResultado } from "../_hooks/use-acciones-resultado";
import { comoAbierta, porPlazo } from "../_hooks/watchlist-matches";
import { CabeceraLista, type OrdenLista } from "./cabecera-lista";
import { enfocarVecina, FilaLicitacion } from "./fila-licitacion";
import { NotaFavorito } from "./nota-favorito";
import { OportunidadDeFila } from "./oportunidad-de-fila";

export function ListaFavoritos({
  ref,
  items,
}: {
  /** Recoge el foco cuando lo de encima se va. */
  ref: React.Ref<HTMLElement>;
  items: WatchlistItem[];
}) {
  const lista = React.useRef<HTMLUListElement>(null);
  const baja = useRemoveWatchlistItem();
  const alta = useAddWatchlistItem();
  const { puede, abrir, abriendo } = useAccionesResultado();
  const enJuego = useLicitacionesConPursuit();
  // Con la promesa: quitar la última se lleva esta lista, y el aviso con ella.
  const quitar = ({ id_externo, titulo }: WatchlistItem) =>
    void baja.mutateAsync(id_externo).then(
      () =>
        toast("Quitada de favoritos", {
          description: titulo ?? undefined,
          action: { label: "Deshacer", onClick: () => alta.mutate(id_externo) },
        }),
      () => undefined,
    );
  // Seguir y anotar son de cada uno; las etiquetas, del equipo.
  const puedeEtiquetar = usePuedeEscribir();
  const [orden, setOrden] = React.useState<OrdenLista>("plazo");
  // La API los da por fecha de marcado, los últimos primero.
  const filas = React.useMemo(
    () => (orden === "plazo" ? [...items].sort((a, b) => porPlazo(comoAbierta(a), comoAbierta(b))) : items),
    [items, orden],
  );
  // Una nota abierta a la vez: dos editores abiertos son dos borradores que
  // compiten por el mismo foco.
  const [editando, setEditando] = React.useState<string | null>(null);
  const botonesNota = React.useRef(new Map<string, HTMLButtonElement>());
  // F1.6 — el favorito se etiqueta por su `id_externo`; una sola consulta
  // para toda la lista.
  const etiquetas =
    useEtiquetasDe(
      "favorito",
      items.map((item) => item.id_externo),
    ).data ?? {};

  return (
    <section ref={ref} tabIndex={-1} aria-label="Favoritos" className="scroll-mt-4 rounded-xl">
      <CabeceraLista
        titulo={filas.length === 1 ? "La que sigues" : `Las ${formatNumber(filas.length)} que sigues`}
        orden={orden}
        onOrden={setOrden}
        recientes="Últimas guardadas"
        recurso="favoritos"
        filas={filas}
        columna={{ titulo: "Nota", valor: (item) => item.nota }}
      />
      <ul ref={lista} className={cn(SUPERFICIE_PANEL, "divide-divider divide-y")}>
        {filas.map((item, indice) => {
          const titulo = item.titulo ?? item.id_externo;
          const licitacion = comoAbierta(item);
          const plazo = plazoVisual(licitacion.fecha_limite);
          // Sin título, el expediente ya no está en la base; en evaluación y sin fecha, el plazo ha acabado.
          const admiteOferta =
            item.titulo != null &&
            !estaCerrada(licitacion.estado) &&
            (plazo ? plazo.banda !== "pasado" : licitacion.estado !== "EV");
          return (
            <FilaLicitacion
              key={item.id_externo}
              licitacion={licitacion}
              estado={item.estado && <StatusBadge value={item.estado} kind="estado" />}
              acciones={
                <>
                  {puedeEtiquetar && (
                    <EtiquetasEditor
                      objetoTipo="favorito"
                      objetoId={item.id_externo}
                      aplicadas={etiquetas[item.id_externo]}
                      descripcion={truncate(titulo, 60)}
                    />
                  )}
                  <CompararBoton id={item.id_externo} titulo={item.titulo} />
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        className="text-muted-foreground"
                        ref={(boton) => {
                          if (boton) botonesNota.current.set(item.id_externo, boton);
                          else botonesNota.current.delete(item.id_externo);
                        }}
                        aria-label={item.nota ? "Editar la nota" : "Añadir una nota"}
                        aria-expanded={editando === item.id_externo}
                        onClick={() => setEditando((actual) => (actual === item.id_externo ? null : item.id_externo))}
                      >
                        <NotebookPen aria-hidden="true" />
                      </Button>
                    </TooltipTrigger>
                    <TooltipContent>{item.nota ? "Editar la nota" : "Añadir una nota"}</TooltipContent>
                  </Tooltip>
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        className="text-muted-foreground hover:text-destructive"
                        // Con el expediente en el nombre: en la lista de botones del
                        // lector de pantalla, veinte «Quitar de favoritos» no se distinguen.
                        aria-label={`Quitar de favoritos: ${titulo}`}
                        data-quitar-favorito
                        onClick={() => {
                          quitar(item);
                          enfocarVecina(lista.current, "[data-quitar-favorito]", indice);
                        }}
                      >
                        <Trash2 aria-hidden="true" />
                      </Button>
                    </TooltipTrigger>
                    <TooltipContent>Quitar de favoritos</TooltipContent>
                  </Tooltip>
                  <OportunidadDeFila
                    licitacion={item}
                    pursuit={enJuego.data?.get(item.id_externo)}
                    // Hasta saber cuáles están en juego no se ofrece abrirlas.
                    sePuedeAbrir={puede && !enJuego.isLoading && admiteOferta}
                    abriendo={abriendo}
                    onAbrir={abrir}
                  />
                </>
              }
            >
              {item.organo_contratacion && (
                <p className="text-tf-meta text-muted-foreground mt-1 line-clamp-2 sm:line-clamp-1">
                  {item.organo_contratacion}
                </p>
              )}
              <EtiquetaChips etiquetas={etiquetas[item.id_externo]} className="mt-1" />
              <NotaFavorito
                idExterno={item.id_externo}
                nota={item.nota}
                titulo={truncate(titulo, 60)}
                editando={editando === item.id_externo}
                onTerminar={() => {
                  setEditando(null);
                  // Al cerrar el editor el foco vuelve al botón que lo abrió, en
                  // vez de perderse en el documento.
                  botonesNota.current.get(item.id_externo)?.focus();
                }}
              />
            </FilaLicitacion>
          );
        })}
      </ul>
    </section>
  );
}
