"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { VistaMarcoEsqueleto } from "@/components/layout/marco-esqueleto";
import { SpaceShell, useSpaceView } from "@/components/layout/space-shell";
import { useCarteraResumen } from "@/hooks/use-cartera";
import { useHidratado } from "@/hooks/use-hidratado";
import { usePursuitMetrics } from "@/hooks/use-pursuits";
import { CONSOLE_SPACES } from "@/lib/console-spaces";
import { perdidasAnteOtro } from "@/lib/motivos-perdida";
import { formatNumber } from "@/lib/utils";
import { TableroAcciones } from "./_components/tablero-acciones";
import TableroView from "./_components/tablero-view";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";
import { resumenEnJuego } from "./_lib/en-juego";
import { escribirFiltros, FILTROS_VACIOS, filtrosDeUrl, type FiltrosTablero } from "./_lib/filtros-tablero";

/**
 * Oportunidades — el espacio de ejecución, con las tres preguntas sobre las
 * oportunidades propias («un espacio, una pregunta»). Cada pestaña lleva su cifra
 * clave, para saber qué hay dentro antes de entrar:
 *
 * - **En juego** (`tablero`, entrada): qué espera por mí. El río con las fases y
 *   las tarjetas; se importa estático porque es la vista de entrada y un
 *   `dynamic` le pondría un esqueleto delante en cada visita.
 * - **Contratos** (`cartera`, F4.3): lo ganado y en ejecución, hasta cuándo dura
 *   y a qué nos comprometimos.
 * - **Resultados** (`rendimiento`): qué ha salido bien y qué no, y por qué.
 *
 * Las claves de `?vista=` son las de antes: hay enlaces guardados. Contratos y
 * Resultados se cargan bajo demanda.
 *
 * Los filtros son de esta página y no del tablero porque sus controles van en la
 * cabecera del espacio (`actions`), que sólo se monta en esa vista. Etiqueta,
 * responsable, plazo y próxima acción viven en la URL, sin navegar
 * (`lib/url-superficial.ts`): así Dirección › Carga abre las oportunidades que
 * cuenta cada cifra. El texto se queda en el estado: escribir la URL en cada
 * tecla no aporta nada. Las consultas, ya filtradas en servidor, viven en
 * `TableroView`.
 */

const loading = () => <VistaMarcoEsqueleto />;

const VIEWS: Record<string, React.ComponentType> = {
  cartera: dynamic(() => import("./_components/cartera-view"), { loading }),
  rendimiento: dynamic(() => import("./_components/rendimiento-view"), { loading }),
};

// Llega con «Resultados», su única vista; mientras, la cabecera guarda su alto.
const RendimientoAcciones = dynamic(
  () => import("./_components/rendimiento-acciones").then((modulo) => modulo.RendimientoAcciones),
  { loading: () => <div data-fila-propia="" className="h-11 md:h-7" /> },
);

const SPACE = CONSOLE_SPACES.find((space) => space.key === "oportunidades")!;

/** La cifra de cada pestaña. Lo que no se sabe, o no tiene nada detrás, no se pone. */
function useCifrasDePestana(): Record<string, React.ReactNode> {
  const metrics = usePursuitMetrics().data;
  const cartera = useCarteraResumen().data;
  // El marco se hidrata antes y puede tener ya estas consultas en caché.
  if (!useHidratado()) return {};
  // Como la frase de dentro: las desiertas no cuentan, no las ganó nadie.
  const resueltas = metrics ? metrics.pursuits_won + perdidasAnteOtro(metrics) : 0;
  return {
    tablero: metrics ? formatNumber(resumenEnJuego(metrics).abiertas) : null,
    cartera: cartera ? formatNumber(cartera.contratos_vivos) : null,
    // Los dos números y no la tasa: es de siempre, y con otro periodo dentro no sería la misma.
    rendimiento:
      metrics && resueltas > 0 ? (
        <>
          {formatNumber(metrics.pursuits_won)} de {formatNumber(resueltas)}
          <span className="sr-only"> ganadas, desde el principio</span>
        </>
      ) : null,
  };
}

export default function OportunidadesPage() {
  const { view, setView } = useSpaceView(SPACE);
  const params = useSearchParams();
  const [q, setQ] = React.useState("");
  const filtros: FiltrosTablero = { ...filtrosDeUrl(params), q };
  const cambiarFiltros = React.useCallback(({ q: texto, ...enUrl }: Partial<FiltrosTablero>) => {
    if (texto !== undefined) setQ(texto);
    reemplazarQuery(escribirFiltros(queryActual(), enUrl));
  }, []);

  // `useSpaceView` ya cae a la primera vista (`tablero`) ante un `?vista=`
  // desconocido; el `?? null` es sólo para que el tablero sea también el
  // destino de cualquier clave sin componente.
  const View = view === "tablero" ? null : (VIEWS[view] ?? null);

  return (
    <SpaceShell
      spaceKey="oportunidades"
      view={view}
      onViewChange={setView}
      viewBadges={useCifrasDePestana()}
      actions={
        view === "rendimiento" ? (
          <RendimientoAcciones />
        ) : View ? undefined : (
          <TableroAcciones filtros={filtros} onCambiar={cambiarFiltros} />
        )
      }
      marco
    >
      {View ? <View /> : <TableroView filtros={filtros} onLimpiar={() => cambiarFiltros(FILTROS_VACIOS)} />}
    </SpaceShell>
  );
}
