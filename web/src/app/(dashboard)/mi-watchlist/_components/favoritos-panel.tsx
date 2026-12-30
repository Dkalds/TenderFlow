"use client";

/**
 * Pestaña «Favoritos»: licitaciones marcadas una a una, no capturadas por una
 * regla de criterio.
 *
 * Tiene sus propias queries (`useWatchlistItems`) en vez de recibirlas de la
 * página porque solo se monta cuando la pestaña está activa: quien nunca abre
 * Favoritos no paga la petición.
 *
 * Cada fila lleva su nota personal (CU-03), que se lee bajo el título y se
 * edita en la propia fila: una nota que obliga a abrir otra pantalla no se
 * escribe.
 */

import * as React from "react";
import Link from "next/link";
import { NotebookPen, Trash2 } from "lucide-react";
import { PanelEmpty, PanelError, SUPERFICIE_PANEL } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { CompararBoton } from "@/components/pliego/comparacion-bandeja";
import { EtiquetaChips } from "@/components/etiquetas/etiqueta-chips";
import { EtiquetasEditor } from "@/components/etiquetas/etiquetas-objeto";
import { useEtiquetasDe } from "@/hooks/use-etiquetas";
import { useRemoveWatchlistItem, useWatchlistItems } from "@/hooks/use-watchlist-items";
import { cn, truncate } from "@/lib/utils";
import { porPlazo } from "../_hooks/watchlist-matches";
import { CabeceraLista, type OrdenLista } from "./cabecera-lista";
import { enfocarVecina, FilaLicitacion } from "./fila-licitacion";
import { ListaCargando } from "./lista-cargando";
import { NotaFavorito } from "./nota-favorito";

/** Lo que lleva cada fila, para el vacío: con los nombres de las columnas del CSV. */
const DE_CADA_FAVORITO = [
  { titulo: "Fecha límite", descripcion: "Y los días que quedan." },
  { titulo: "Título", descripcion: "Con enlace a su ficha y tus etiquetas." },
  { titulo: "Importe", descripcion: "Si está publicado." },
  { titulo: "Estado", descripcion: "En qué punto está el expediente." },
  { titulo: "Nota", descripcion: "La que escribas tú." },
];

export function FavoritosPanel() {
  const { data: items, isLoading, error, refetch } = useWatchlistItems();
  const lista = React.useRef<HTMLUListElement>(null);
  const removeItem = useRemoveWatchlistItem();
  const [orden, setOrden] = React.useState<OrdenLista>("plazo");
  // La API los da por fecha de marcado, los últimos primero.
  const filas = React.useMemo(
    () => (orden === "plazo" ? [...(items ?? [])].sort((a, b) => porPlazo(a, b)) : (items ?? [])),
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
      (items ?? []).map((item) => item.id_externo),
    ).data ?? {};

  if (isLoading) return <ListaCargando />;

  // La consulta es silenciosa (también la usa «Seguir» en otras pantallas):
  // el fallo se pinta aquí. Sin esto caía en «No tienes favoritos», un vacío
  // falso que invitaba a volver a marcarlos.
  if (error) {
    return <PanelError title="No se pudieron cargar tus favoritos" error={error} onRetry={() => void refetch()} />;
  }

  if (filas.length === 0) {
    return (
      // Dice dónde está la estrella y lleva hasta ella (C7.3).
      <div className={SUPERFICIE_PANEL}>
        <PanelEmpty
          size="pagina"
          title="No tienes licitaciones marcadas como favoritas"
          hint="Pulsa la estrella de una fila en Licitaciones, o la tecla S sobre la fila activa, y aparecerá aquí."
          action={
            <Button asChild>
              <Link href="/detalle">Ir a Licitaciones</Link>
            </Button>
          }
          muestra={DE_CADA_FAVORITO}
        />
      </div>
    );
  }

  return (
    <section aria-label="Favoritos">
      <CabeceraLista
        titulo={`Favoritos (${filas.length})`}
        orden={orden}
        onOrden={setOrden}
        recientes="Últimos marcados"
        recurso="favoritos"
        filas={filas}
        columna={{ titulo: "Nota", valor: (item) => item.nota }}
      />
      <ul ref={lista} className={cn(SUPERFICIE_PANEL, "divide-divider divide-y")}>
        {filas.map((item, indice) => {
          const titulo = item.titulo ?? item.id_externo;
          return (
            <FilaLicitacion
              key={item.id_externo}
              licitacion={item}
              estado={item.estado && <StatusBadge value={item.estado} kind="estado" />}
              acciones={
                <>
                  <EtiquetasEditor
                    objetoTipo="favorito"
                    objetoId={item.id_externo}
                    aplicadas={etiquetas[item.id_externo]}
                    descripcion={truncate(titulo, 60)}
                  />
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
                          removeItem.mutate(item.id_externo);
                          enfocarVecina(lista.current, "[data-quitar-favorito]", indice);
                        }}
                      >
                        <Trash2 aria-hidden="true" />
                      </Button>
                    </TooltipTrigger>
                    <TooltipContent>Quitar de favoritos</TooltipContent>
                  </Tooltip>
                </>
              }
            >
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
