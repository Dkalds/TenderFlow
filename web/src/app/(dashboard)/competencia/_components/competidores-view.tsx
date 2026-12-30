"use client";

/**
 * Competidores — quién gana, con cuánta cuota y a qué baja.
 *
 * Primero el dibujo, después la lista: el titular de dato con el reparto en una
 * barra, las cifras del mercado, el mapa de competidores junto a tus
 * vigilados, el perfil de la empresa abierta en una franja, el cara a cara y la
 * matriz por comunidad, el mercado por segmento (concentración, cuota y bajas)
 * y el ranking al final. Hasta 2026-10 era una tabla de
 * cien filas con nueve gráficos detrás de pestañas, de uno en uno.
 *
 * El cuerpo vive aquí y no en un `page.tsx` de ruta propia porque
 * `/competidores` no es alcanzable: `next.config.ts` la redirige con un 308
 * permanente a `/competencia?vista=competidores`, y los redirects de Next
 * corren antes del enrutado por sistema de ficheros. Lo que preserva los
 * enlaces guardados es el 308, no el fichero de ruta. El análisis completo de
 * una empresa sí es ruta propia, `competencia/empresa/[empresaId]`.
 *
 * Aquí solo queda el orden de la pantalla. Las peticiones y el estado están en
 * `_hooks/use-competidores-data.ts` y las series en
 * `_hooks/competidores-series.ts`; cada bloque visible es un componente de este
 * mismo directorio.
 */

import { useCallback } from "react";

import { PanelError } from "@/components/console/panel";
import { useSaltoAlPerfil } from "@/lib/llevar-a";
import { cn } from "@/lib/utils";

import { useCompetidoresData } from "../_hooks/use-competidores-data";
import { CompetidorPerfil, ID_CABECERA_PERFIL } from "./competidor-perfil";
import { CompetidoresBajas } from "./competidores-bajas";
import { CompetidoresCabecera } from "./competidores-cabecera";
import { CompetidoresCifras } from "./competidores-cifras";
import { CompetidoresDuelo } from "./competidores-duelo";
import { CompetidoresHeatmap } from "./competidores-heatmap";
import { CompetidoresMapa } from "./competidores-mapa";
import { CompetidoresRanking } from "./competidores-ranking";
import { CompetidoresReparto } from "./competidores-reparto";
import { CompetidoresResolucion } from "./competidores-resolucion";
import { CompetidoresSegmentos } from "./competidores-segmentos";
import { CompetidoresTruncado } from "./competidores-truncado";
import { CompetidoresVigilados } from "./competidores-vigilados";

export default function CompetidoresView() {
  const {
    data,
    isLoading,
    error,
    refetch,
    series,
    vigiladas,
    search,
    setSearch,
    metrica,
    setMetrica,
    lente,
    setLente,
    activeCcaa,
    toggleCcaa,
    sortKey,
    sortDir,
    toggleSort,
    abrirEmpresa,
    cerrarPerfil,
    compararCon,
    quitarRival,
    perfilId,
    perfilIds,
    perfil,
    perfilLoading,
    perfilError,
    refetchPerfil,
  } = useCompetidoresData();
  const { abierta, rival, duelo } = series;

  // El perfil se pinta por encima del ranking: sin el salto, pulsar una fila no
  // parecía hacer nada. Memoizadas porque la fila de la tabla completa lo está.
  const irAlPerfil = useSaltoAlPerfil(ID_CABECERA_PERFIL, abierta != null);
  const abrirDesdeRanking = useCallback(
    (nombre: string) => {
      abrirEmpresa(nombre);
      irAlPerfil();
    },
    [abrirEmpresa, irAlPerfil],
  );
  const abrirDesdeDibujo = useCallback(
    (nombre: string) => {
      abrirEmpresa(nombre);
      irAlPerfil({ siNoSeVe: true });
    },
    [abrirEmpresa, irAlPerfil],
  );

  if (error) {
    return <PanelError title="No se pudieron cargar los competidores" error={error} onRetry={refetch} />;
  }

  const filtrado = Boolean(search.trim());
  const totalEmpresas = data?.total_empresas ?? null;

  return (
    <div className="space-y-6">
      <CompetidoresCabecera
        concentracion={series.concentracion}
        metrica={metrica}
        onMetricaChange={setMetrica}
        importeTotal={data?.importe_total ?? null}
        totalAdjudicaciones={data?.total_adjudicaciones ?? null}
        totalEmpresas={totalEmpresas}
        nRecibidas={data?.competitors?.length ?? 0}
        search={search}
        onSearchChange={setSearch}
        suggestions={data?.competitors?.map((c) => c.nombre) ?? []}
        isLoading={isLoading}
      />

      {/* El titular y su dibujo van seguidos: la barra es la frase, dibujada. */}
      <CompetidoresReparto
        tramos={series.reparto}
        metrica={metrica}
        isLoading={isLoading}
        onEmpresaClick={abrirDesdeDibujo}
      />

      {/* Las cuotas de esta pantalla solo son las del ámbito si la API lo
          analizó entero y el maestro tiene resueltas las empresas. Si alguna de
          las dos cosas falla, se avisa aquí, entre el reparto y las cifras. */}
      <CompetidoresTruncado truncado={data?.truncado} limite={data?.limite_filas} />
      <CompetidoresResolucion />

      <CompetidoresCifras data={data} meses={series.meses} isLoading={isLoading} />

      {/* `grid-cols-1`: sin él la columna implícita mide lo que pida su
          contenido, y el mapa (recharts) ensanchaba la página en el móvil. Sin
          vigiladas el mapa se queda el ancho entero y ellas, una línea debajo. */}
      <div
        className={cn(
          "grid grid-cols-1 items-start gap-4",
          vigiladas.size > 0 && "xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]",
        )}
      >
        <CompetidoresMapa
          mapa={series.mapa}
          lente={lente}
          onLenteChange={setLente}
          hayVigiladas={vigiladas.size > 0}
          filtrado={filtrado}
          isLoading={isLoading}
          onEmpresaClick={abrirDesdeDibujo}
        />
        <CompetidoresVigilados />
      </div>

      {abierta && (
        <CompetidorPerfil
          empresa={abierta}
          rango={series.rangoAbierta}
          ordenTxt={metrica === "importe" ? "importe" : "adjudicaciones"}
          totalEmpresas={totalEmpresas}
          empresaId={perfilId}
          empresaIds={perfilIds}
          perfil={perfil}
          isLoading={perfilLoading}
          error={perfilError}
          onRetry={refetchPerfil}
          enDuelo={rival != null}
          onClose={cerrarPerfil}
        />
      )}

      <div
        className={cn("grid grid-cols-1 items-start gap-4", duelo && "xl:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)]")}
      >
        {abierta && rival && duelo && (
          <CompetidoresDuelo nombreA={abierta.nombre} nombreB={rival.nombre} filas={duelo} onQuitar={quitarRival} />
        )}
        <CompetidoresHeatmap
          heatmap={series.heatmap}
          activeCcaa={activeCcaa}
          onToggleCcaa={toggleCcaa}
          filtrado={filtrado}
          isLoading={isLoading}
        />
      </div>

      {/* El mercado por segmento: dónde está concentrado, quién manda en cada
          trozo y a qué baja se gana. Antes del ranking porque responde a
          «dónde entrar», que el ranking (quién gana) no contesta. */}
      <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
        <CompetidoresSegmentos />
        <CompetidoresBajas />
      </div>

      <CompetidoresRanking
        ordenados={series.ordenados}
        tabla={series.tabla}
        metrica={metrica}
        totalEmpresas={totalEmpresas}
        search={search}
        sortKey={sortKey}
        sortDir={sortDir}
        onSort={toggleSort}
        abierta={abierta?.nombre ?? null}
        rival={rival?.nombre ?? null}
        vigiladas={vigiladas}
        onAbrir={abrirDesdeRanking}
        onComparar={compararCon}
        isLoading={isLoading}
      />
    </div>
  );
}
