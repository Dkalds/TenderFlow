"use client";

import { useCallback, useMemo, useState } from "react";
import dynamic from "next/dynamic";
import { PanelError } from "@/components/console/panel";
import { FranjaAviso, FranjaFuentesParadas } from "@/components/layout/franja-fuentes-paradas";
import { useAnnounceOnChange } from "@/components/live-region";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useDataFreshness } from "@/hooks/use-data-freshness";
import { useDensity } from "@/lib/density";
import { COLUMNAS_CON_FICHA } from "../_lib/en-plazo/estado";
import { filtrada, type Fila } from "../_lib/en-plazo/filtros";
import { cuantas as contar } from "../_lib/en-plazo/orden";
import { useDetalleFavoritos } from "../_hooks/use-detalle-favoritos";
import { useDetalleTeclado } from "../_hooks/use-detalle-teclado";
import { useFichaAbierta } from "../_hooks/use-ficha-abierta";
import { useFichaEnPantalla } from "../_hooks/use-ficha-en-pantalla";
import { useListaEnPlazo } from "../_hooks/use-lista-en-plazo";
import { useMesa } from "../_hooks/use-mesa";
import { useScrollGuardado } from "../_hooks/use-scroll-guardado";
import { DetalleEspacio } from "./detalle-espacio";
import { Banda } from "./en-plazo/banda";
import { BarraMovil } from "./en-plazo/barra-movil";
import { PieEnPlazo, VacioEnPlazo } from "./en-plazo/pie";
import { TablaEnPlazo } from "./en-plazo/tabla";
import { TarjetasEnPlazo } from "./en-plazo/tarjetas";
import { enfocarTitular } from "./en-plazo/titular";

// Los menús solo existen al pulsar algo: fuera del First Load de la lista.
const EmergenteEnPlazo = dynamic(() => import("./en-plazo/emergente").then((modulo) => modulo.EmergenteEnPlazo), {
  ssr: false,
});

const NINGUNA: ReadonlySet<string> = new Set();

function Cargando() {
  return (
    <div role="status" aria-label="Cargando las licitaciones en plazo" className="space-y-px">
      {Array.from({ length: 9 }, (_, i) => (
        <div key={i} className="border-divider-subtle flex h-17 items-center gap-6 border-b px-4 md:px-6">
          <Skeleton className="h-8 flex-1" />
          <Skeleton className="h-5 w-28 max-md:hidden" />
          <Skeleton className="h-5 w-24" />
        </div>
      ))}
    </div>
  );
}

/**
 * Licitaciones: lo que está en plazo, entero en el navegador. Por eso los filtros, el
 * orden y los grupos responden al momento y cada columna puede enseñar el reparto de
 * todo el mercado en plazo, no el de una página (ADR-014). El histórico, con más de cien
 * mil, es `DetalleHistorico`.
 *
 * El estado de la lista vive en la URL (`useMesa`): un enlace la reproduce tal cual.
 */
export function EnPlazoView() {
  const mesa = useMesa();
  const lista = useListaEnPlazo(mesa);
  const { filtradas, visibles } = lista;
  const pantalla = useFichaEnPantalla();
  const { detailId, openDetail, ficha, modo } = pantalla;
  const { compact } = useDensity();
  const favoritos = useDetalleFavoritos();
  const { fuentesParadas } = useDataFreshness();
  const abierta = useFichaAbierta(detailId, { errorEnLinea: ficha.activa });
  const [perfiles, setPerfiles] = useState(true);
  // En móvil baja la pantalla entera; en escritorio, la tabla.
  const pantallaRef = useScrollGuardado();
  const tablaRef = useScrollGuardado();

  // Lo marcado se conserva al filtrar: se puede reunir una selección de varias búsquedas.
  const [marcadas, setMarcadas] = useState(NINGUNA);
  const marcar = useCallback((id: string) => {
    setMarcadas((previas) => {
      const siguientes = new Set(previas);
      if (!siguientes.delete(id)) siguientes.add(id);
      return siguientes;
    });
  }, []);
  const todasMarcadas = visibles.length > 0 && visibles.every((fila) => marcadas.has(fila.id));
  const marcarTodas = () =>
    setMarcadas((previas) => {
      const siguientes = new Set(previas);
      for (const { id } of visibles) {
        if (todasMarcadas) siguientes.delete(id);
        else siguientes.add(id);
      }
      return siguientes;
    });
  const seleccionadas = useMemo(
    () =>
      marcadas.size
        ? mesa.todas
            .filter((fila) => marcadas.has(fila.id))
            .map(({ lic }) => ({ ...lic, score: lic.score ?? undefined, band: lic.band ?? undefined }))
        : [],
    [mesa.todas, marcadas],
  );

  // Las que se recorren con J/K: las que están en pantalla o, con la ficha completa en su sitio, la lista entera.
  const recorridas = useMemo(
    () => (ficha.activa ? filtradas : visibles).map((fila) => fila.lic),
    [ficha.activa, filtradas, visibles],
  );
  const { cursor, setCursor } = useDetalleTeclado({
    mergedRows: recorridas,
    detailId,
    showComparator: pantalla.comparando,
    closeComparator: pantalla.dejarDeComparar,
    closeDetail: ficha.activa ? pantalla.volver : pantalla.closeDetail,
    openDetail,
    toggleFavorite: favoritos.toggleFavorite,
    fichaCompleta: ficha.activa,
  });
  const irA = useCallback(
    (indice: number, id: string) => {
      setCursor(indice);
      openDetail(id);
    },
    [setCursor, openDetail],
  );

  const { lastViewed } = favoritos;
  const esNueva = useCallback(
    (fila: Fila) => fila.lic.fecha_publicacion != null && Date.parse(fila.lic.fecha_publicacion) > lastViewed,
    [lastViewed],
  );

  const sinCuenta = mesa.cargando || mesa.buscando || mesa.error != null || mesa.volverABuscar != null;
  useAnnounceOnChange(sinCuenta ? null : contar(filtradas.length));
  // Si la lista de antes estaba vacía, mientras se busca no se puede decir que ninguna casa.
  const esperando = mesa.cargando || (mesa.buscando && filtradas.length === 0);
  const { q, etiqueta } = mesa.estado.filtros;

  const exportar = () =>
    void import("./detalle-seleccion").then((modulo) =>
      modulo.descargarSeleccion(
        filtradas.map((fila) => fila.lic),
        "licitaciones_en_plazo",
      ),
    );
  const conFicha = modo === "anclado" && detailId != null && (abierta.licitacion != null || !abierta.error);
  const propsLista = { mesa, lista, detailId, cursor, marcadas, esNueva, onAbrir: irA, onMarcar: marcar };

  return (
    <DetalleEspacio
      pantalla={pantalla}
      licitacion={abierta.licitacion}
      error={abierta.error}
      onReintentar={abierta.reintentar}
      filas={recorridas}
      onIr={irA}
      seleccionadas={seleccionadas}
      todasMarcadas={todasMarcadas}
      onAlternarTodas={marcarTodas}
      onSeguir={(ids) => ids.forEach((id) => favoritos.seguir(id))}
      onLimpiar={() => setMarcadas(NINGUNA)}
    >
      <section
        ref={pantallaRef}
        aria-label="Licitaciones en plazo"
        className="border-divider flex min-w-0 flex-1 flex-col border-r max-md:overflow-y-auto"
      >
        <Banda
          mesa={mesa}
          cuantas={filtradas.length}
          conFicha={conFicha}
          perfiles={perfiles}
          onPerfiles={() => setPerfiles((ver) => !ver)}
          onExportar={exportar}
        />
        <BarraMovil mesa={mesa} cuantas={filtradas.length} onExportar={exportar} />
        <FranjaFuentesParadas fuentes={fuentesParadas} />
        {mesa.volverAPuntuar && (
          <FranjaAviso>
            <span className="font-medium">No hemos podido calcular el Score.</span>{" "}
            {filtrada(mesa.estado.filtros, "score")
              ? "La lista está sin ese filtro."
              : "Están todas las licitaciones, sin él."}{" "}
            <Button variant="link" size="xs" className="h-auto p-0" onClick={mesa.volverAPuntuar}>
              Reintentar
            </Button>
          </FranjaAviso>
        )}
        {mesa.error == null && mesa.volverABuscar && (
          <FranjaAviso>
            <span className="font-medium">
              No hemos podido buscar {[q && `«${q}»`, etiqueta && "la etiqueta"].filter(Boolean).join(" ni ")}.
            </span>{" "}
            La lista está sin ese filtro.{" "}
            <Button
              variant="link"
              size="xs"
              className="h-auto p-0"
              onClick={() => {
                // El aviso se va al pulsar, y con él este botón.
                enfocarTitular();
                mesa.volverABuscar?.();
              }}
            >
              Reintentar
            </Button>
          </FranjaAviso>
        )}
        {/* En móvil baja la pantalla entera: la lista mide lo que miden sus tarjetas, con el pie detrás. */}
        <div ref={tablaRef} className="relative flex-1 max-md:shrink-0 max-md:basis-auto md:min-h-0 md:overflow-auto">
          {mesa.error != null ? (
            <PanelError
              title="No hemos podido cargar las licitaciones en plazo"
              error={mesa.error}
              onRetry={mesa.reintentar}
            />
          ) : modo === "tarjeta" ? (
            !esperando && <TarjetasEnPlazo {...propsLista} />
          ) : (
            <TablaEnPlazo
              {...propsLista}
              columnas={conFicha ? COLUMNAS_CON_FICHA : mesa.estado.columnas}
              conFicha={conFicha}
              compacta={compact}
              perfiles={perfiles}
              todasMarcadas={todasMarcadas}
              onMarcarTodas={marcarTodas}
            />
          )}
          {esperando && <Cargando />}
          {!esperando && mesa.error == null && filtradas.length === 0 && <VacioEnPlazo mesa={mesa} />}
        </div>
        {!mesa.cargando && mesa.error == null && (
          <PieEnPlazo mesa={mesa} visibles={visibles.length} cuantas={filtradas.length} />
        )}
      </section>
      {mesa.emergente && <EmergenteEnPlazo mesa={mesa} conFicha={conFicha} />}
    </DetalleEspacio>
  );
}
