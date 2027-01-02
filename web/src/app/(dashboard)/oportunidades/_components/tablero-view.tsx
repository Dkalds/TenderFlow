"use client";

import dynamic from "next/dynamic";
import { useMemo, useState } from "react";
import { PanelEmpty, PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { useDebounce } from "@/hooks/use-debounce";
import { useEtiquetasDe } from "@/hooks/use-etiquetas";
import { useHidratado } from "@/hooks/use-hidratado";
import { useMediaQuery } from "@/hooks/use-media-query";
import { usePursuitMetrics, usePursuits, type Pursuit } from "@/hooks/use-pursuits";
import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { formatCompactCurrency } from "@/lib/utils";
/**
 * El diálogo de cierre, sólo cuando se cierra algo.
 *
 * Trae el `Dialog` y el `Select` de Radix, y se abre en una de cada muchas
 * visitas al tablero: estáticamente son 68 KB de First Load que paga todo el
 * mundo por un caso raro, y el presupuesto por ruta
 * (`scripts/check_bundle_budget.py`) lo cobra. Va montado bajo condición, no
 * sólo importado así: un `dynamic` que se renderiza siempre carga igual.
 */
const DialogoCierre = dynamic(() => import("./dialogo-cierre").then((modulo) => modulo.DialogoCierreTablero), {
  ssr: false,
});
const DialogoPresentada = dynamic(() => import("./dialogo-presentada").then((modulo) => modulo.DialogoPresentada), {
  ssr: false,
});
// Igual: el vacío solo lo ve quien no tiene ninguna, y el aviso, quien filtra o pasa del tope.
const TableroVacio = dynamic(() => import("./tablero-vacio").then((modulo) => modulo.TableroVacio), {
  ssr: false,
  loading: TableroEsqueleto,
});
const TableroAviso = dynamic(() => import("./tablero-aviso").then((modulo) => modulo.TableroAviso), { ssr: false });
import { Recuadro } from "@/components/layout/banda";
import { EnJuegoAncho } from "./en-juego/en-juego-ancho";
import { EnJuegoEstrecho } from "./en-juego/en-juego-estrecho";
import type { Boya } from "./en-juego/rio-dibujo";
import { cierraHoy } from "./en-juego/tarjeta-oportunidad";
import { TableroEsqueleto } from "./tablero-esqueleto";
import { useTablero } from "../_hooks/use-tablero";
import { fraseDePlazo, resumenEnJuego } from "../_lib/en-juego";
import { FASES, FASES_ABIERTAS, faseDe, ordenarPorPlazo, type Fase, type FaseKey } from "../_lib/fases";
import { consultaDelTablero, hayFiltros, type FiltrosTablero } from "../_lib/filtros-tablero";
import { resultadosPermitidos } from "../_lib/flujo";

/** Las tarjetas en columnas; por debajo no caben cinco con sus botones. */
const MQ_COLUMNAS = "(min-width: 80rem)";

/**
 * «En juego» — la vista de entrada de Oportunidades: el río del dinero, una fase
 * detrás de otra, con sus tarjetas.
 *
 * El ancho del río es el importe de cada fase y el dique es el Go/No-Go. Los dos
 * salen de `/pursuits/metrics`, que es de toda la organización, y por eso los
 * filtros no los tocan: filtran las tarjetas y las boyas.
 *
 * Los filtros se aplican **en servidor** (CU-28): se piden hasta `TOPE_TABLERO`
 * oportunidades ya filtradas y el `total` de la respuesta es el del conjunto
 * filtrado. Si supera el tope, la pantalla lo dice.
 *
 * Lo que toca en cada fase es un botón de la tarjeta (el Go/No-Go, presentar,
 * pasar a la siguiente). Arrastrar es el atajo de ratón, y el menú «Mover de
 * fase» lleva todo lo que el flujo permite (`_lib/flujo.ts`), que es también la
 * vía de teclado para retirar. Cerrar y presentar preguntan antes: no hay vuelta
 * atrás.
 *
 * La unidad es la **oportunidad**, no el expediente: uno dividido en lotes puede
 * tener una por lote, así que las columnas agrupan por expediente.
 */
export default function TableroView({ filtros, onLimpiar }: { filtros: FiltrosTablero; onLimpiar: () => void }) {
  // El texto espera a que se deje de escribir: cada tecla sería una consulta.
  const q = useDebounce(filtros.q, 300);
  const conFiltros = hayFiltros(filtros);
  const pursuits = usePursuits(consultaDelTablero({ ...filtros, q }));
  const metrics = usePursuitMetrics();
  const tablero = useTablero();
  const { estadoDe } = tablero;
  const hidratado = useHidratado();
  const enColumnas = useMediaQuery(MQ_COLUMNAS);

  // F1.6 — una sola petición con las etiquetas de todas las tarjetas.
  const items = useMemo(() => pursuits.data?.items ?? [], [pursuits.data?.items]);
  const ids = items.map((pursuit) => String(pursuit.id));
  const etiquetasPorId = useEtiquetasDe("oportunidad", ids).data ?? {};

  // El reparto por fase solo cambia con la lista o con un movimiento optimista
  // (`estadoDe`), no con cada `dragover` que enciende una columna.
  const porFase = useMemo(() => {
    const reparto = new Map<FaseKey, Pursuit[]>(FASES.map((fase) => [fase.key, []]));
    for (const item of items) reparto.get(faseDe(estadoDe(item)))?.push(item);
    for (const [fase, suyas] of reparto) if (fase !== "cerrada") reparto.set(fase, ordenarPorPlazo(suyas));
    return reparto;
  }, [items, estadoDe]);

  /** La fase que se mira sola (en columnas) o abierta (en vertical). Sin tocar, `undefined`: decide cada disposición. */
  const [foco, setFoco] = useState<FaseKey | null | undefined>(undefined);

  // El marco puede tener ya las métricas en caché cuando esta página hidrata un
  // HTML pintado sin ellas. A partir del primer fallo no se las espera: los
  // reintentos duran unos quince segundos y las tarjetas ya están.
  if (!hidratado || pursuits.isPending || (metrics.isPending && !metrics.failureCount)) return <TableroEsqueleto />;

  const total = pursuits.data?.total ?? 0;
  const parcial = total > items.length;
  const sinResultados = !pursuits.error && items.length === 0;
  // Al borrar el texto, el resultado que se ve sigue siendo el de la consulta
  // anterior: cero de una búsqueda no es «todavía no hay oportunidades».
  const filtrando = conFiltros || q !== filtros.q || pursuits.isPlaceholderData;
  const vacio = sinResultados && !filtrando;
  const abiertasALaVista = FASES_ABIERTAS.some(({ key }) => porFase.get(key)?.length);

  const enJuego = metrics.data ? resumenEnJuego(metrics.data) : null;
  const plazo = fraseDePlazo(enJuego?.proximoCierre ?? null, items, !filtrando && !parcial && !pursuits.error);

  const irAFase = (fase: FaseKey | null) => {
    setFoco(fase);
    if (fase) desplazarA(`fase-${fase}`, enColumnas ? "nearest" : "start");
  };

  const datos: DatosEnJuego = {
    enJuego,
    metrics: metrics.data,
    recargarCifras: () => void metrics.refetch(),
    plazo,
    porFase,
    // Sin la lista no se sabe cuántas casan: la tira se queda con las cuentas de la organización.
    filtrando: filtrando && !pursuits.error,
    vacioDe: (fase) =>
      filtrando ? "Ninguna con estos filtros." : parcial ? "Ninguna entre las que se ven." : fase.vacio,
    // Si lo único que hay está cerrado, es lo que se busca: se abre solo.
    foco: foco === undefined && !abiertasALaVista && porFase.get("cerrada")?.length ? "cerrada" : foco,
    irAFase,
    decidir:
      pursuits.error || !tablero.editable
        ? null
        : () => {
            // La frase cuenta las de toda la organización: si un filtro las esconde, se quita.
            if (filtrando && !porFase.get("go_no_go")?.length) onLimpiar();
            irAFase("go_no_go");
          },
    irATarjeta: (id) => {
      const suya = items.find((item) => item.id === id);
      tablero.elegir(id);
      if (foco && suya && faseDe(estadoDe(suya)) !== foco) setFoco(null);
      desplazarA(`oportunidad-${id}`, "center");
    },
    boyaDe: (pursuit) => {
      const urgente = (estadoDe(pursuit) === "go_no_go" && pursuit.decision === "pending") || cierraHoy(pursuit);
      const importe = pursuit.offer_price_eur ?? pursuit.tender_importe;
      const hora = cierraHoy(pursuit) ? plazoVisual(pursuit.tender_deadline)?.hora : null;
      return {
        id: pursuit.id,
        nombre: pursuit.tender_organo ?? pursuit.tender_title ?? pursuit.licitacion_id,
        detalle: cierraHoy(pursuit)
          ? hora
            ? `hoy, ${hora}`
            : "cierra hoy"
          : importe != null
            ? formatCompactCurrency(importe)
            : "sin importe",
        urgente,
        elegida: tablero.elegidaId === pursuit.id,
      };
    },
    arrastrada: items.find((item) => item.id === tablero.arrastrandoId) ?? null,
    etiquetasPorId,
    tablero,
    aviso:
      !pursuits.error && (conFiltros || parcial) ? (
        <TableroAviso filtros={filtros} total={total} cargadas={items.length} onLimpiar={onLimpiar} />
      ) : null,
  };

  const Disposicion = enColumnas ? EnJuegoAncho : EnJuegoEstrecho;
  return (
    <>
      {vacio ? (
        <TableroVacio />
      ) : (
        <div className="flex h-full flex-col overflow-y-auto">
          <div className="flex-1">
            <Disposicion datos={datos}>
              {pursuits.error ? (
                <Recuadro>
                  <PanelError
                    variant="inline"
                    title="No se pudieron cargar las oportunidades"
                    error={pursuits.error}
                    onRetry={() => void pursuits.refetch()}
                  />
                </Recuadro>
              ) : sinResultados ? (
                <Recuadro>
                  <PanelEmpty
                    title="Ninguna oportunidad con estos filtros"
                    hint="Cambia algún filtro o quítalos."
                    action={
                      <Button type="button" size="sm" variant="outline" onClick={onLimpiar}>
                        Quitar filtros
                      </Button>
                    }
                  />
                </Recuadro>
              ) : undefined}
            </Disposicion>
          </div>
        </div>
      )}

      {/* Fuera de lo anterior: si la lista se queda vacía con uno abierto, el
          diálogo sigue. `key` por oportunidad: se remonta limpio para cada
          tarjeta, sin un efecto que reinicie su estado a mano. */}
      {tablero.cierre ? (
        <DialogoCierre
          key={tablero.cierre.id}
          pursuit={tablero.cierre}
          resultados={resultadosPermitidos(tablero.cierre)}
          onCancelar={tablero.cancelarCierre}
          onConfirmar={tablero.confirmarCierre}
        />
      ) : null}
      {tablero.presentando ? (
        <DialogoPresentada
          key={tablero.presentando.id}
          pursuit={tablero.presentando}
          onCerrar={tablero.terminarPresentada}
          onAceptada={tablero.pintarPresentada}
          onReleida={tablero.quitarOverride}
        />
      ) : null}
    </>
  );
}

/** Lo que las dos disposiciones pintan, resuelto una vez. */
export interface DatosEnJuego {
  /** `null` si las métricas fallaron. */
  enJuego: ReturnType<typeof resumenEnJuego> | null;
  metrics: ReturnType<typeof usePursuitMetrics>["data"];
  recargarCifras: () => void;
  plazo: string | null;
  porFase: ReadonlyMap<FaseKey, Pursuit[]>;
  filtrando: boolean;
  /** Lo que dice una fase sin tarjetas: con filtros, o con la lista recortada, no es que no haya ninguna. */
  vacioDe: (fase: Fase) => string;
  foco: FaseKey | null | undefined;
  irAFase: (fase: FaseKey | null) => void;
  /** Lleva a las que esperan decisión. `null` si la lista falló (no hay a dónde ir) o si no puede decidir. */
  decidir: (() => void) | null;
  irATarjeta: (id: number) => void;
  boyaDe: (pursuit: Pursuit) => Boya;
  arrastrada: Pursuit | null;
  etiquetasPorId: NonNullable<ReturnType<typeof useEtiquetasDe>["data"]>;
  tablero: ReturnType<typeof useTablero>;
  /** Va debajo de la banda: encima la partiría en dos. */
  aviso: React.ReactNode;
}

/** Tras el render que lo pinta: el destino puede no existir todavía. */
function desplazarA(id: string, bloque: ScrollLogicalPosition) {
  requestAnimationFrame(() => document.getElementById(id)?.scrollIntoView?.({ block: bloque }));
}
