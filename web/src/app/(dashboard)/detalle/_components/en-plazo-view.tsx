"use client";

import { useCallback, useMemo, useState } from "react";
import dynamic from "next/dynamic";
import { PanelError } from "@/components/console/panel";
import { FranjaFuentesParadas } from "@/components/layout/franja-fuentes-paradas";
import { useAnnounceOnChange } from "@/components/live-region";
import { Skeleton } from "@/components/ui/skeleton";
import { useDataFreshness } from "@/hooks/use-data-freshness";
import { useDensity } from "@/lib/density";
import { cn } from "@/lib/utils";
import { DE_ENTRADA } from "../_lib/en-plazo/entrada";
import { filasDe } from "../_lib/en-plazo/estado";
import type { Fila } from "../_lib/en-plazo/filtros";
import { cuantas as contar } from "../_lib/en-plazo/orden";
import { NOMBRE_PLAZO, TITULO_PLAZO } from "../_lib/en-plazo/titular";
import { useBusquedaListado } from "../_hooks/use-busqueda-listado";
import { useDetalleFavoritos } from "../_hooks/use-detalle-favoritos";
import { useDetalleTeclado } from "../_hooks/use-detalle-teclado";
import { useFichaAbierta } from "../_hooks/use-ficha-abierta";
import { useFichaEnPantalla } from "../_hooks/use-ficha-en-pantalla";
import { useListaEnPlazo } from "../_hooks/use-lista-en-plazo";
import { useMesa } from "../_hooks/use-mesa";
import { useScrollGuardado } from "../_hooks/use-scroll-guardado";
import { DetalleEspacio } from "./detalle-espacio";
import { AvisosEnPlazo } from "./en-plazo/avisos";
import { Banda } from "./en-plazo/banda";
import { BarraMovil } from "./en-plazo/barra-movil";
import { PieEnPlazo, VacioEnPlazo } from "./en-plazo/pie";
import { VerMasGrupos } from "./en-plazo/resumen-grupo";
import { TablaEnPlazo } from "./en-plazo/tabla";
import { TarjetasEnPlazo } from "./en-plazo/tarjetas";

// Los menús solo existen al pulsar algo: fuera del First Load de la lista.
const EmergenteEnPlazo = dynamic(() => import("./en-plazo/emergente").then((modulo) => modulo.EmergenteEnPlazo), {
  ssr: false,
});

const NINGUNA: ReadonlySet<string> = new Set();

/** Las tarjetas que vendrán; el hueco de la tabla lo pinta ella, con sus columnas. */
function TarjetasPorVenir() {
  return (
    <div aria-hidden="true">
      {Array.from({ length: 9 }, (_, i) => (
        <div key={i} className="border-divider-subtle flex h-28 items-center gap-4 border-b px-4">
          <Skeleton className="h-16 flex-1" />
          <Skeleton className="h-8 w-8 flex-none" />
        </div>
      ))}
    </div>
  );
}

/** Con el tabulador, los repartos y los filtros son decenas de paradas antes de la primera fila. */
function SaltarALaLista() {
  return (
    <button
      type="button"
      className="skip-link"
      onClick={() => {
        const fila = document.querySelector<HTMLElement>("[data-detalle-row]");
        // La tarjeta del móvil no recibe el foco: lo recibe el título que la abre.
        (fila?.matches("[tabindex]") ? fila : fila?.querySelector<HTMLElement>("h2 button, h3 button"))?.focus();
      }}
    >
      Saltar a la lista
    </button>
  );
}

/**
 * Licitaciones: lo que está en plazo y, si se piden, las cerradas, enteras en el navegador.
 * Por eso los filtros, el orden y los grupos responden al momento y cada columna puede
 * enseñar el reparto de todas, no el de una página (ADR-014).
 *
 * El estado de la lista vive en la URL (`useMesa`): un enlace la reproduce tal cual.
 */
export function EnPlazoView() {
  const mesa = useMesa();
  const { todas, estado, rotulo } = mesa;
  const { plazo } = estado;
  const lista = useListaEnPlazo(mesa);
  const { filtradas, visibles } = lista;
  const vista = filasDe(estado);
  const pantalla = useFichaEnPantalla();
  const { detailId, openDetail, ficha, modo } = pantalla;
  const { compact, repartos } = useDensity();
  const favoritos = useDetalleFavoritos();
  const { fuentesParadas } = useDataFreshness();
  const abierta = useFichaAbierta(detailId, { errorEnLinea: ficha.activa });
  // En móvil baja la pantalla entera; en escritorio, la tabla.
  const pantallaRef = useScrollGuardado(vista);
  const tablaRef = useScrollGuardado(vista);

  // Lo marcado se conserva al filtrar: se puede reunir una selección de varias búsquedas.
  const [marcadas, setMarcadas] = useState(NINGUNA);
  const marcarVarias = useCallback((ids: readonly string[]) => {
    setMarcadas((previas) => {
      const siguientes = new Set(previas);
      const yaEstaban = ids.every((id) => previas.has(id));
      for (const id of ids) {
        if (yaEstaban) siguientes.delete(id);
        else siguientes.add(id);
      }
      return siguientes;
    });
  }, []);
  const marcar = useCallback((id: string) => marcarVarias([id]), [marcarVarias]);
  const filasMarcadas = useMemo(
    () => (marcadas.size ? todas.filter((fila) => marcadas.has(fila.id)) : []),
    [todas, marcadas],
  );
  const seleccionadas = useMemo(() => filasMarcadas.map(({ lic }) => lic), [filasMarcadas]);

  // Las que se recorren con J/K: las que están en pantalla o, con la ficha completa en su sitio, la lista entera.
  const recorridas = useMemo(
    () => (ficha.activa ? filtradas : visibles).map((fila) => fila.lic),
    [ficha.activa, filtradas, visibles],
  );
  const { cursor, setCursor, alEnfocar } = useDetalleTeclado({
    mergedRows: recorridas,
    detailId,
    showComparator: pantalla.comparando,
    closeComparator: pantalla.dejarDeComparar,
    closeDetail: ficha.activa ? pantalla.volver : pantalla.closeDetail,
    openDetail,
    toggleFavorite: (id) => favoritos.toggleFavorite(id, todas.find((fila) => fila.id === id)?.lic.titulo),
    fichaCompleta: ficha.activa,
    vista,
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
  useBusquedaListado(estado, sinCuenta ? null : filtradas.length);
  // Si la lista de antes estaba vacía, mientras se busca no se puede decir que ninguna casa.
  const esperando = mesa.cargando || (mesa.buscando && filtradas.length === 0);

  const exportar = (filas: readonly Fila[], nombre: string) =>
    void Promise.all([import("./detalle-seleccion"), import("../_lib/en-plazo/csv")]).then(
      ([{ descargarCsv }, { csvDeLista }]) => descargarCsv(csvDeLista(filas, estado, rotulo), nombre),
    );
  const exportarLista = () => exportar(filtradas, `licitaciones_${plazo}`);
  const nombres = NOMBRE_PLAZO[plazo][1];
  const conFicha = modo === "anclado" && detailId != null && (abierta.licitacion != null || !abierta.error);
  const propsLista = {
    mesa,
    lista,
    detailId,
    cursor,
    marcadas,
    esNueva,
    onAbrir: irA,
    onMarcar: marcar,
    onMarcarVarias: marcarVarias,
  };

  return (
    <DetalleEspacio
      pantalla={pantalla}
      licitacion={abierta.licitacion}
      error={abierta.error}
      onReintentar={abierta.reintentar}
      filas={recorridas}
      onIr={irA}
      seleccionadas={seleccionadas}
      todasMarcadas={visibles.length > 0 && visibles.every((fila) => marcadas.has(fila.id))}
      onAlternarTodas={() => marcarVarias(visibles.map((fila) => fila.id))}
      onExportar={() => exportar(filasMarcadas, "seleccion")}
      onSeguir={async (ids) => {
        const fallidas = await favoritos.seguirVarias(ids);
        if (fallidas.length) setMarcadas((previas) => new Set([...previas, ...fallidas]));
      }}
      onLimpiar={() => setMarcadas(NINGUNA)}
    >
      <section
        ref={pantallaRef}
        aria-label={TITULO_PLAZO[plazo]}
        className={cn(
          "md:border-divider flex min-w-0 flex-1 flex-col max-md:overflow-y-auto md:border-r",
          // El alto de la barra de selección, que flota sobre el final de la lista.
          filasMarcadas.length > 0 && "max-md:pb-32",
        )}
      >
        <SaltarALaLista />
        <Banda mesa={mesa} cuantas={filtradas.length} conFicha={conFicha} onExportar={exportarLista} />
        <BarraMovil mesa={mesa} cuantas={filtradas.length} onExportar={exportarLista} />
        <FranjaFuentesParadas fuentes={fuentesParadas} />
        <AvisosEnPlazo mesa={mesa} />
        {esperando && <div role="status" aria-label={`Cargando las ${nombres}`} className="sr-only" />}
        {/* En móvil baja la pantalla entera: la lista mide lo que miden sus tarjetas, con el pie detrás. */}
        <div
          ref={tablaRef}
          onScroll={({ currentTarget: caja }) => caja.toggleAttribute("data-desplazada", caja.scrollLeft > 0)}
          className={cn(
            "group/caja relative flex-1 max-md:shrink-0 max-md:basis-auto md:min-h-0 md:overflow-auto",
            filasMarcadas.length > 0 && "md:pb-20",
          )}
        >
          {mesa.error != null ? (
            <PanelError title={`No hemos podido cargar las ${nombres}`} error={mesa.error} onRetry={mesa.reintentar} />
          ) : modo === "tarjeta" ? (
            esperando ? (
              <TarjetasPorVenir />
            ) : (
              <TarjetasEnPlazo {...propsLista} />
            )
          ) : (
            <>
              <TablaEnPlazo
                {...propsLista}
                onEnfocar={alEnfocar}
                columnas={conFicha ? DE_ENTRADA[plazo].conFicha : estado.columnas}
                conFicha={conFicha}
                compacta={compact}
                perfiles={repartos}
                esperando={esperando}
              />
              <VerMasGrupos lista={lista} />
            </>
          )}
          {!esperando && mesa.error == null && filtradas.length === 0 && <VacioEnPlazo mesa={mesa} />}
        </div>
        {!mesa.cargando && mesa.error == null && (
          <PieEnPlazo mesa={mesa} visibles={visibles.length} cuantas={filtradas.length} />
        )}
      </section>
      {mesa.emergente && <EmergenteEnPlazo mesa={mesa} lista={lista} conFicha={conFicha} />}
    </DetalleEspacio>
  );
}
