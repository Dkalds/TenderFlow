"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { usePathname, useSearchParams } from "next/navigation";
import { RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { AmbitoIntro } from "@/components/layout/ambito-intro";
import { FranjaFuentesParadas } from "@/components/layout/franja-fuentes-paradas";
import { BarraConAmbito, BarraSinAmbito, BotonBuscar, describirFueraDeAmbito } from "@/components/layout/scope-barras";
import { BarraAmbitoMovil } from "@/components/layout/scope-movil";
import { chipsDelAmbito } from "@/components/layout/scope-chips";
import { ScrollEdge, useScrollEdgeState } from "@/components/layout/scroll-edge";
import { UtilidadesBarra } from "@/components/layout/scope-utilidades";
import { useAnnounceOnChange } from "@/components/live-region";
import { useValorDiferido } from "@/hooks/use-valor-diferido";
import { useDataFreshness } from "@/hooks/use-data-freshness";
import { useRecuentoAmbito } from "@/hooks/use-recuento-ambito";
import { FILTER_KEY_PARAMS } from "@/lib/filter-params";
import { useFilters, useFilterParams } from "@/lib/filters";
import { useScopeHistory } from "@/lib/scope-history";
import { useUiStore } from "@/lib/ui-store";
import {
  esPantallaDeCuenta,
  FILTROS_OPT_IN,
  pageGlobalFilterKeys,
  pageOptInFilterKeys,
  pageResaltaCcaa,
  pageSingleValueFilterKeys,
  pathUsesGlobalFilters,
  type GlobalFilterKey,
} from "@/lib/navigation";
import { cn, formatNumber } from "@/lib/utils";
import { useMetaFilters } from "@/hooks/use-meta-filters";

/**
 * Barra de ámbito — 52px, el objeto de contexto persistente.
 *
 * Reemplaza a la `GlobalFilterBar` de ocho `<select>` sueltos. El ámbito pasa
 * a ser **un objeto**: chips con clave y valor, deshacer/rehacer siempre
 * visibles, y un editor único tras «+ Añadir» que conserva los seis controles
 * de la barra anterior (búsqueda, fechas con presets, CCAA, tecnología, estado
 * e importe con presets). Nada de lo que había desaparece: cambia de sitio.
 *
 * El contrato por página se respeta igual que antes (`lib/navigation.ts`): una
 * página que no consume filtros no ve chips inertes, y si hay filtros activos
 * se dice en vez de fingir que aplican. Eso vale también para el caso
 * intermedio —la página que aplica solo un subconjunto—: los chips, el recuento
 * y el aviso se calculan todos sobre ese mismo subconjunto, para que la barra
 * no pueda afirmar un número que la pantalla no está enseñando.
 *
 * Las piezas viven al lado: el editor en `scope-editor.tsx`, los chips en
 * `scope-chips.tsx` y las dos ramas de contenido en `scope-barras.tsx`.
 */

// El editor solo existe con «+ Añadir» abierto: llega al abrirlo, y se adelanta
// al acercarse al botón (`pedirCatalogo`). Mientras llega, el mismo rótulo de
// carga que la lista de vistas guardadas.
const cargarEditor = () => import("@/components/layout/scope-editor");
const ScopeEditor = dynamic(() => cargarEditor().then((modulo) => modulo.ScopeEditor), {
  ssr: false,
  loading: () => <p className="text-muted-foreground text-tf-meta px-2 py-3 text-center">Cargando…</p>,
});

const TODAS_LAS_CLAVES = Object.keys(FILTER_KEY_PARAMS) as GlobalFilterKey[];

/**
 * Espera de la búsqueda antes de tocar la URL. Cada escritura cambia la clave
 * de todas las consultas con filtros —en Resumen, ~7 agregados sobre el
 * histórico entero— y apila una entrada de deshacer: por tecla eran siete
 * peticiones y una entrada por letra.
 */
const RETRASO_BUSQUEDA_MS = 300;

/**
 * Fondo sólido y no vidrio: el contenido se desplaza en `#main-content`, que es
 * hermano de la barra, y nunca pasa por debajo de ella. El corte con lo que se
 * desplaza lo dibuja el borde de scroll (`scroll-edge.tsx`).
 */
const CABECERA =
  "@container/barra sticky top-0 z-30 flex h-[52px] flex-none items-center gap-2 bg-background max-md:h-12";

/**
 * Lo que se desplaza cuando no cabe es el ámbito, no la barra: Buscar, Exportar y
 * la campana van fuera de esta caja y no salen nunca de la vista. Desde `md`, el
 * borde derecho se desvanece para decir que hay más; en móvil la fila del ámbito
 * cabe siempre y solo lo lleva el aviso de filtros que no aplican.
 */
const CAJA_AMBITO =
  "flex h-full min-w-0 flex-auto [scrollbar-width:none] items-center gap-2 overflow-x-auto pl-3.5 max-md:px-3 md:desvanecer-derecha md:pr-8 [&::-webkit-scrollbar]:hidden";

export function ScopeBar() {
  const pathname = usePathname();
  const filters = useFilters();
  const filterParams = useFilterParams();
  const activeCount = Object.keys(filterParams).length;
  const setCommandOpen = useUiStore((s) => s.setCommandOpen);
  const { relative, fuentesParadas } = useDataFreshness();
  const { canUndo, canRedo, undo, redo } = useScopeHistory();
  const [editorOpen, setEditorOpen] = React.useState(false);
  // Al cambiar de pantalla se cierra: el editor enlaza a Licitaciones y la barra
  // no se desmonta al navegar.
  const [rutaVista, setRutaVista] = React.useState(pathname);
  if (rutaVista !== pathname) {
    setRutaVista(pathname);
    setEditorOpen(false);
  }
  // La búsqueda se teclea aquí y llega a la URL con retraso. Vive en la barra,
  // que no se desmonta al navegar, y no en el editor, que sí al cerrarse.
  const busqueda = useValorDiferido(filters.q, filters.setQ, RETRASO_BUSQUEDA_MS);
  // El separador con el contenido no es fijo: aparece sólo cuando hay algo
  // desplazado por debajo de la barra (ver `scroll-edge.tsx`).
  const scrolled = useScrollEdgeState();

  // El contrato de un espacio es el de la vista que se mira: Competencia ›
  // Empresas no lee el ámbito aunque Competidores sí (`lib/navigation.ts`). La
  // barra ya va dentro de un `Suspense` (`console-frame.tsx`).
  const searchParams = useSearchParams();
  const vista = searchParams?.get("vista") ?? null;
  // La ventana de cierre de /detalle no es un chip, pero acota la tabla: el
  // export la lleva para bajar lo que se ve.
  const cierreExport = React.useMemo(
    () =>
      Object.fromEntries(
        ["cierre_desde", "cierre_hasta"].flatMap((k) => (searchParams?.get(k) ? [[k, searchParams.get(k)!]] : [])),
      ),
    [searchParams],
  );
  const subsetKeys = pageGlobalFilterKeys(pathname, vista);
  const singleValueKeys = pageSingleValueFilterKeys(pathname);
  const optInKeys = React.useMemo(() => pageOptInFilterKeys(pathname, vista), [pathname, vista]);
  const filtersApply = pathUsesGlobalFilters(pathname, vista) || (subsetKeys?.length ?? 0) > 0;
  const deCuenta = esPantallaDeCuenta(pathname);
  // Los filtros opt-in (F1.1) sólo se ven donde la página los declara; el
  // resto sigue el contrato de siempre (ausente = todos).
  const shows = React.useCallback(
    (key: GlobalFilterKey) =>
      FILTROS_OPT_IN.includes(key) ? optInKeys.includes(key) : !subsetKeys || subsetKeys.includes(key),
    [subsetKeys, optInKeys],
  );

  useAnnounceOnChange(
    filtersApply
      ? activeCount === 0
        ? "Sin filtros activos"
        : `${activeCount} ${activeCount === 1 ? "filtro activo" : "filtros activos"}`
      : null,
  );

  // `/meta/filters` (los catálogos de CCAA, tecnología, estado y
  // procedimiento) sólo lo usa el editor, que casi nunca se abre: se pedía en
  // cada carga de cada pantalla con ámbito. Ahora se pide al acercarse a
  // «+ Añadir» (puntero o foco, para que al abrir ya esté) o al abrirlo, y se
  // queda pedido. La única excepción es el primer render que ya lo necesita:
  // un chip de procedimiento se rotula con la etiqueta del catálogo, y sin él
  // enseñaría el código CODICE.
  const [catalogoPedido, setCatalogoPedido] = React.useState(false);
  const chipsSinEtiqueta = shows("procedimiento") && filters.procedimientos.length > 0;
  const { data: meta } = useMetaFilters(filtersApply && (catalogoPedido || chipsSinEtiqueta));
  const pedirCatalogo = React.useCallback(() => {
    setCatalogoPedido(true);
    void cargarEditor().catch(() => undefined);
  }, []);
  const onEditorOpenChange = React.useCallback((open: boolean) => {
    setEditorOpen(open);
    if (open) setCatalogoPedido(true);
  }, []);

  // Params con los que se pide el recuento: SOLO los del subconjunto que la
  // pantalla aplica de verdad.
  //
  // Antes se pedía con `useFilterParams()` completo. En una pantalla de
  // subconjunto —Radar aplica `tecnologia` y nada más— eso hacía que la barra
  // anunciara «312 licitaciones» calculadas con CCAA=Madrid mientras el Radar
  // enseñaba el top nacional. El aviso honesto que ya existía era inalcanzable
  // justo ahí, porque `filtersApply` es cierto en el caso subconjunto.
  const scopedParams = React.useMemo(() => {
    const allowed = new Set(TODAS_LAS_CLAVES.filter(shows).flatMap((key) => FILTER_KEY_PARAMS[key]));
    return Object.fromEntries(Object.entries(filterParams).filter(([param]) => allowed.has(param)));
  }, [filterParams, shows]);

  // Filtros activos que esta pantalla NO aplica. Cero cuando la página consume
  // el ámbito entero.
  const outOfScopeCount = activeCount - Object.keys(scopedParams).length;
  const fueraDeAmbito = describirFueraDeAmbito(
    outOfScopeCount,
    filterParams.ccaa !== undefined && pageResaltaCcaa(pathname, vista),
  );
  // Los filtros que el editor no ofrece aquí. Los opt-in no cuentan: faltan en casi todas.
  const noOfrecidos = TODAS_LAS_CLAVES.filter((key) => !FILTROS_OPT_IN.includes(key) && !shows(key));

  /** Limpia solo lo que no aplica: lo que sí filtra la pantalla se conserva. */
  const clearOutOfScope = React.useCallback(() => {
    const applies = shows;
    if (!applies("procedimiento")) filters.setProcedimientos([]);
    if (!applies("provincia")) filters.setProvincias([]);
    if (!applies("importe_max")) filters.setImporteMax(null);
    if (!applies("q")) filters.setQ("");
    if (!applies("fecha")) filters.setRango({ desde: null, hasta: null });
    if (!applies("estado")) {
      filters.setEstados([]);
      filters.setSoloAbiertas(false);
    }
    if (!applies("ccaa")) filters.setCcaas([]);
    if (!applies("tecnologia")) filters.setTecnologias([]);
    if (!applies("importe")) filters.setImporteMin(null);
  }, [filters, shows]);

  // Recuento del ámbito, con su propia clave de `/analytics/overview` (el
  // porqué, en el hook).
  const { data: overview, isLoading: countLoading } = useRecuentoAmbito(scopedParams, filtersApply);

  const chips = React.useMemo(() => chipsDelAmbito(filters, shows, meta), [filters, shows, meta]);
  const recuento = countLoading || !overview ? "—" : `${formatNumber(overview.total_licitaciones)} licitaciones`;
  const historial = { canUndo, canRedo, undo, redo };
  // El mismo editor en el popover de escritorio y en la hoja de móvil (cada uno solo existe abierto).
  const editor = (
    <>
      <ScopeEditor
        meta={meta}
        shows={shows}
        singleTecnologia={singleValueKeys.includes("tecnologia")}
        busqueda={busqueda}
        noOfrecidos={noOfrecidos}
      />
      {activeCount > 0 && (
        <div className="border-divider mt-1 border-t pt-2">
          <Button variant="ghost" size="sm" className="w-full justify-start" onClick={filters.resetFilters}>
            <RotateCcw aria-hidden="true" />
            Limpiar el ámbito
          </Button>
        </div>
      )}
    </>
  );

  // Contrato de filtros por página: donde no aplican, no se pintan chips que no
  // filtran nada. Si además hay filtros activos, se dice.
  //
  // Las dos ramas comparten cabecera, Buscar y el hueco del final (exportar y campana), en la misma posición del árbol.
  // Antes cada rama pintaba su propia `NotificationBell`: al pasar de un
  // espacio con ámbito a otro sin él, React la desmontaba y la volvía a montar
  // (entonces cerraba y reabría un SSE; hoy perdería el menú abierto).
  return (
    <>
      {/* En móvil, con ámbito, una sola fila que lo resume y abre el editor en
          una hoja (`scope-movil.tsx`). Sin ámbito solo se pinta el aviso de
          filtros que no aplican; sin él, nada: buscar y la campana van arriba. */}
      <header
        data-slot="barra-ambito"
        className={cn(CABECERA, !filtersApply && (activeCount === 0 || deCuenta) && "max-md:hidden")}
      >
        <div
          data-slot="ambito-desplazable"
          className={cn(CAJA_AMBITO, !filtersApply && "max-md:desvanecer-derecha max-md:pr-8")}
        >
          {filtersApply ? (
            <>
              <BarraAmbitoMovil
                chips={chips}
                recuento={recuento}
                fueraDeAmbito={fueraDeAmbito}
                onClearOutOfScope={clearOutOfScope}
                historial={historial}
                editor={editor}
                onAbrir={pedirCatalogo}
                extraExport={cierreExport}
              />
              <div className="hidden md:contents">
                <BarraConAmbito
                  chips={chips}
                  editor={editor}
                  editorOpen={editorOpen}
                  onEditorOpenChange={onEditorOpenChange}
                  onAcercarseAlEditor={pedirCatalogo}
                  historial={historial}
                  fueraDeAmbito={fueraDeAmbito}
                  onClearOutOfScope={clearOutOfScope}
                  recuento={recuento}
                  relative={relative}
                />
              </div>
            </>
          ) : (
            // En Mi perfil no hay datos del mercado que filtrar ni actualizar: solo Buscar y la campana.
            !deCuenta && <BarraSinAmbito activeCount={activeCount} onReset={filters.resetFilters} relative={relative} />
          )}
        </div>
        <BotonBuscar onSearch={() => setCommandOpen(true)} />
        <UtilidadesBarra filtersApply={filtersApply} extraParams={cierreExport} />
      </header>
      <FranjaFuentesParadas fuentes={fuentesParadas} />
      {/* Primer uso: qué es esta barra. Se cierra una vez por navegador. */}
      {filtersApply && <AmbitoIntro />}
      {/* Detrás de la franja: el borde separa el cromo de lo que se desplaza
          en `#main-content`, y mientras la franja se ve el cromo acaba en ella. */}
      <ScrollEdge active={scrolled} />
    </>
  );
}
