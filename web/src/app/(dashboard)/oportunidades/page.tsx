"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { SpaceShell, useSpaceView } from "@/components/layout/space-shell";
import { VistaEsqueleto } from "@/components/layout/space-shell-esqueleto";
import { CONSOLE_SPACES } from "@/lib/console-spaces";
import { ExportarCrm } from "./_components/exportar-crm";
import { TableroFiltros } from "./_components/tablero-filtros";
import TableroView from "./_components/tablero-view";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";
import { escribirFiltros, FILTROS_VACIOS, filtrosDeUrl, type FiltrosTablero } from "./_lib/filtros-tablero";

/**
 * Oportunidades — el espacio de ejecución, con las tres preguntas sobre las
 * oportunidades propias (reestructura 2026-09-20, «un espacio, una pregunta»):
 *
 * - **Tablero** (entrada): una columna por fase, mover con arrastre o menú. Es
 *   lo que era esta página entera; el cuerpo vive en
 *   `_components/tablero-view.tsx` y se importa estático porque es la vista de
 *   entrada y un `dynamic` le pondría un esqueleto delante en cada visita.
 * - **Cartera** (F4.3): contratos ganados en ejecución —fin efectivo,
 *   prórrogas, ventana de relicitación y «preparar renovación»—.
 * - **Rendimiento**: el embudo de `GET /pursuits/metrics` — win rate, valor
 *   ponderado, previsión por trimestre y pérdidas por motivo.
 *
 * Cartera y Rendimiento venían de Mi Pipeline (hoy Agenda); sus `?vista=`
 * viejos los reenvía aquella página. Se cargan bajo demanda, como en Mercado:
 * quien entra al tablero no paga las tablas de la cartera.
 *
 * Los filtros del tablero son de esta página y no del tablero porque sus
 * controles van en la cabecera del espacio (`actions`), que sólo se monta en esa
 * vista. Etiqueta, responsable, plazo y próxima acción viven en la URL, sin
 * navegar (`lib/url-superficial.ts`): así Dirección › Carga abre las
 * oportunidades que cuenta cada cifra. El texto se queda en el estado: escribir
 * la URL en cada tecla no aporta nada. Lo que sí cuesta —las consultas, ya
 * filtradas en servidor— vive en `TableroView`, que sólo se monta cuando el
 * tablero es la vista activa.
 */

// El mismo esqueleto que pinta `loading.tsx` de la ruta: la vista aparece donde
// estaba, sin un segundo salto al llegar su chunk.
const loading = () => <VistaEsqueleto />;

const VIEWS: Record<string, React.ComponentType> = {
  cartera: dynamic(() => import("./_components/cartera-view"), { loading }),
  rendimiento: dynamic(() => import("./_components/rendimiento-view"), { loading }),
};

const SPACE = CONSOLE_SPACES.find((space) => space.key === "oportunidades")!;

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
  const esTablero = View === null;

  return (
    <SpaceShell
      spaceKey="oportunidades"
      view={view}
      onViewChange={setView}
      actions={
        esTablero ? (
          <>
            {/* En móvil los filtros se abren desde el tablero (`TableroMovil`):
                aquí quedaban fuera de la pantalla, a la derecha. */}
            <div className="flex-none max-md:hidden">
              <TableroFiltros filtros={filtros} onCambiar={cambiarFiltros} />
            </div>
            {/* F6.3 — el tablero entero como CSV para el CRM. */}
            <ExportarCrm />
          </>
        ) : undefined
      }
      // Sin relleno ni scroll propio sólo en el tablero: sus columnas hacen
      // su propio scroll. Cartera y Rendimiento son paneles normales.
      bleed={esTablero}
    >
      {View ? (
        <View />
      ) : (
        <TableroView filtros={filtros} onCambiar={cambiarFiltros} onLimpiar={() => cambiarFiltros(FILTROS_VACIOS)} />
      )}
    </SpaceShell>
  );
}
