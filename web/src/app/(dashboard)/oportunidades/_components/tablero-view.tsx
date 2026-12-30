"use client";

import dynamic from "next/dynamic";
import { useMemo, useState } from "react";
import { Aviso, PanelEmpty, PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { useDebounce } from "@/hooks/use-debounce";
import { useEtiquetasDe } from "@/hooks/use-etiquetas";
import { usePursuitMetrics, usePursuits, type Pursuit } from "@/hooks/use-pursuits";
import { formatNumber } from "@/lib/utils";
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
import { TableroColumna } from "./tablero-columna";
import { TableroMetricas } from "./tablero-metricas";
import { TableroMovil } from "./tablero-movil";
import { TableroVacio } from "./tablero-vacio";
import { useTablero } from "../_hooks/use-tablero";
import { FASES, faseDe, importesPorFase, ordenarPorPlazo, type FaseKey } from "../_lib/fases";
import { consultaDelTablero, hayFiltros, type FiltrosTablero } from "../_lib/filtros-tablero";
import { bloqueoDeFase, resultadosPermitidos } from "../_lib/flujo";

/**
 * Tablero — la vista de entrada de Oportunidades, una columna por fase.
 *
 * Hasta 2026-09-20 era el cuerpo entero de `oportunidades/page.tsx`. Con la
 * reestructura («un espacio, una pregunta») la página conmuta entre tablero,
 * cartera y rendimiento, y este componente sólo se monta cuando el tablero es
 * la vista activa: así sus consultas (`usePursuits`, `usePursuitMetrics`, las
 * etiquetas de todas las tarjetas) no se disparan para mirar la cartera. Los
 * filtros llegan como props porque sus controles viven en la cabecera del
 * espacio, que es de la página.
 *
 * Los filtros se aplican **en servidor** (CU-28): el tablero pide hasta
 * `TOPE_TABLERO` oportunidades ya filtradas y el `total` de la respuesta es el
 * del conjunto filtrado. Antes pedía la página por defecto y filtraba en el
 * navegador, así que lo que no cabía en ella no aparecía por mucho que se
 * buscara. Si el conjunto supera el tope, el tablero lo dice.
 *
 * Una columna por estado abierto del workflow y una sola para los tres
 * terminales. La versión anterior agrupaba los ocho estados en cuatro carriles,
 * y eso escondía lo único que un tablero tiene que decir: en qué punto exacto
 * está cada oportunidad. Con una columna por fase, mover una tarjeta significa
 * algo concreto y es un PATCH de un campo (`status`, con `expected_version`).
 *
 * Arrastrar no es la única forma de mover: cada tarjeta lleva su menú «Mover
 * a», que es la vía de teclado y de lector de pantalla. Soltar en «Cerradas»
 * abre el diálogo de resultado y motivo en vez de elegir uno por el usuario, y
 * en «Presentada», el que dice qué falta y pide la fecha: no hay vuelta atrás.
 * Las dos vías respetan el flujo de estados (`_lib/flujo.ts`): mientras se
 * arrastra, solo aceptan la tarjeta la fase siguiente, «Cerradas» y la suya.
 *
 * La unidad sigue siendo la **oportunidad**, no el expediente: un expediente
 * dividido en lotes puede tener una por lote, así que las columnas agrupan por
 * expediente.
 *
 * «Cerradas» empieza plegada: es historia, y su ancho lo aprovechan las fases
 * en las que queda trabajo. En móvil se ve una fase cada vez (`TableroMovil`).
 */
export default function TableroView({
  filtros,
  onCambiar,
  onLimpiar,
}: {
  filtros: FiltrosTablero;
  onCambiar: (cambio: Partial<FiltrosTablero>) => void;
  onLimpiar: () => void;
}) {
  // El texto espera a que se deje de escribir: cada tecla sería una consulta.
  const q = useDebounce(filtros.q, 300);
  const conFiltros = hayFiltros(filtros);
  const pursuits = usePursuits(consultaDelTablero({ ...filtros, q }));
  const metrics = usePursuitMetrics();
  const tablero = useTablero();
  const { estadoDe } = tablero;

  // F1.6 — una sola petición con las etiquetas de todas las tarjetas.
  const items = useMemo(() => pursuits.data?.items ?? [], [pursuits.data?.items]);
  const ids = items.map((pursuit) => String(pursuit.id));
  const etiquetasPorId = useEtiquetasDe("oportunidad", ids).data ?? {};

  // El reparto por columna solo cambia con la lista o con un movimiento
  // optimista (`estadoDe`), no con cada `dragover` que enciende una columna.
  const porFase = useMemo(() => {
    const reparto = new Map<FaseKey, Pursuit[]>(FASES.map((fase) => [fase.key, []]));
    for (const item of items) reparto.get(faseDe(estadoDe(item)))?.push(item);
    for (const [fase, suyas] of reparto) if (fase !== "cerrada") reparto.set(fase, ordenarPorPlazo(suyas));
    return reparto;
  }, [items, estadoDe]);
  const recuento = useMemo(
    // Sin respuesta, por carga o por error, no se sabe: un 0 lo afirmaría.
    () => (pursuits.data ? new Map([...porFase].map(([fase, suyas]) => [fase, suyas.length])) : null),
    [porFase, pursuits.data],
  );

  // Mientras no se toque, plegada; salvo que lo único que haya esté en ella, que
  // plegado parecería un tablero vacío.
  const [plegadas, setPlegadas] = useState<boolean | null>(null);
  const cerradasPlegadas = plegadas ?? !(items.length > 0 && porFase.get("cerrada")?.length === items.length);
  // Mientras no se elija, la primera fase que tenga algo: abrir en una vacía
  // parecería un tablero vacío.
  const [faseElegida, setFaseElegida] = useState<FaseKey | null>(null);
  const faseEnMovil = faseElegida ?? FASES.find((fase) => porFase.get(fase.key)?.length)?.key ?? FASES[0].key;

  // Con filtros, el importe de la fase no sería el de las tarjetas que se ven.
  const estados = metrics.data?.oportunidades_por_estado;
  const importes = useMemo(() => (conFiltros || !estados ? null : importesPorFase(estados)), [conFiltros, estados]);

  const sinResultados = !pursuits.isPending && !pursuits.error && items.length === 0;
  // Al borrar el texto, el resultado que se ve sigue siendo el de la consulta
  // anterior: cero de una búsqueda no es «todavía no hay oportunidades», y darlo
  // por vacío desmontaría el panel de filtros con el foco dentro.
  const sigueFiltrado = conFiltros || q !== filtros.q || pursuits.isPlaceholderData;
  const vacio = sinResultados && !sigueFiltrado;
  const total = pursuits.data?.total ?? 0;
  const arrastrada = items.find((item) => item.id === tablero.arrastrandoId) ?? null;

  return (
    <>
      {/* En móvil se desplaza el tablero entero, con el selector de fase fijo
          arriba; desde `md` cada columna tiene su propio desplazamiento. */}
      <div className="flex h-full min-h-0 flex-col max-md:overflow-y-auto">
        <TableroMetricas metrics={metrics.data} cargando={metrics.isPending} />
        {!vacio ? (
          <TableroMovil
            elegida={faseEnMovil}
            onElegir={setFaseElegida}
            recuento={recuento}
            filtros={filtros}
            onCambiar={onCambiar}
          />
        ) : null}

        {pursuits.error ? (
          <div className="grid flex-1 place-items-center p-10">
            <PanelError
              title="No se pudieron cargar las oportunidades"
              error={pursuits.error}
              onRetry={() => void pursuits.refetch()}
            />
          </div>
        ) : vacio ? (
          <TableroVacio />
        ) : sinResultados ? (
          <div className="grid flex-1 place-items-center p-10">
            <PanelEmpty
              title="Ninguna oportunidad con estos filtros"
              hint="Prueba con otro plazo, otra acción, otra etiqueta u otro responsable, o quita los filtros."
              action={
                <Button type="button" size="sm" variant="outline" onClick={onLimpiar}>
                  Quitar filtros
                </Button>
              }
            />
          </div>
        ) : (
          <>
            <AvisoDelTablero
              filtros={filtros}
              total={total}
              cargadas={items.length}
              cargando={pursuits.isPending}
              onLimpiar={onLimpiar}
            />
            {/* Donde las columnas no caben a su ancho mínimo, el tablero se
                desplaza en horizontal en vez de partirse en dos filas. */}
            <div className="flex max-md:flex-none md:min-h-0 md:flex-1 md:gap-2 md:overflow-x-auto md:px-6 md:pt-1 md:pb-4">
              {FASES.map((fase) => (
                <TableroColumna
                  key={fase.key}
                  fase={fase}
                  items={porFase.get(fase.key) ?? []}
                  importe={importes?.get(fase.key)}
                  etiquetasPorId={etiquetasPorId}
                  cargando={pursuits.isPending}
                  activa={tablero.columnaActiva === fase.key}
                  aceptaSoltar={arrastrada == null || bloqueoDeFase(arrastrada, fase.key) === null}
                  arrastrandoId={tablero.arrastrandoId}
                  elegidaEnMovil={faseEnMovil === fase.key}
                  plegada={fase.key === "cerrada" && cerradasPlegadas}
                  onPlegar={fase.key === "cerrada" ? setPlegadas : undefined}
                  onSobrevolar={() => tablero.sobrevolar(fase.key)}
                  onSalir={() => tablero.salirDe(fase.key)}
                  onSoltarEnColumna={() => {
                    if (arrastrada) tablero.moverA(arrastrada, fase.key);
                  }}
                  onArrastrar={tablero.empezarArrastre}
                  onFinArrastre={tablero.terminarArrastre}
                  onMover={tablero.moverA}
                />
              ))}
            </div>
          </>
        )}
      </div>

      {/* `key` por oportunidad: el diálogo se remonta limpio para cada tarjeta,
          que es cómo se reinicia su estado sin un efecto que lo haga a mano. */}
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
          // La de la lista y no la del momento de soltarla: tras un conflicto
          // trae la versión con la que reintentar.
          pursuit={items.find((item) => item.id === tablero.presentando?.id) ?? tablero.presentando}
          onCerrar={tablero.terminarPresentada}
        />
      ) : null}
    </>
  );
}

/**
 * Lo que el tablero tiene que decir de su universo (ADR-014): cuántas casan con
 * los filtros, que la tira de arriba sigue siendo de toda la organización, qué
 * cuenta el plazo y si lo que se ve es parcial. Sin filtros y sin recorte, nada.
 */
function AvisoDelTablero({
  filtros,
  total,
  cargadas,
  cargando,
  onLimpiar,
}: {
  filtros: FiltrosTablero;
  total: number;
  cargadas: number;
  cargando: boolean;
  onLimpiar: () => void;
}) {
  if (cargando) return null;
  const parcial = total > cargadas;
  if (!hayFiltros(filtros) && !parcial) return null;
  return (
    <Aviso
      tone={parcial ? "warning" : "info"}
      variant="banda"
      className="flex-none"
      action={
        hayFiltros(filtros) ? (
          <button
            type="button"
            onClick={onLimpiar}
            className="tf-pressable diana-tactil text-primary font-semibold hover:underline"
          >
            Quitar filtros
          </button>
        ) : undefined
      }
    >
      {hayFiltros(filtros)
        ? `${formatNumber(total)} ${total === 1 ? "oportunidad casa" : "oportunidades casan"} con los filtros; la tira de arriba es de toda la organización.`
        : `Hay ${formatNumber(total)} oportunidades.`}
      {filtros.plazo !== "todos" && filtros.accion !== "todas"
        ? " El plazo y la acción solo cuentan las abiertas sin presentar."
        : filtros.plazo !== "todos"
          ? " El plazo solo cuenta las abiertas sin presentar."
          : filtros.accion !== "todas"
            ? " La próxima acción solo cuenta las abiertas sin presentar."
            : null}
      {parcial &&
        ` Se ven las ${formatNumber(cargadas)} con actividad más reciente y puede faltar alguna que venza pronto: acota con los filtros para ver el resto.`}
    </Aviso>
  );
}
