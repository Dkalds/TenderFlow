"use client";

/**
 * F4.2 — Resultado: cuánto llevas ganado este año, si llegas al objetivo y qué
 * falta por saber. Arriba, el año dibujado; debajo, tres respuestas del periodo.
 * Con «Año pasado», también el dibujo es el del año pasado: en enero el de este
 * está vacío y el que interesa es el que acaba de cerrar.
 *
 * Lo demás —márgenes de error, probabilidades, Radar, preventa, cierre a cierre—
 * está en Detalle, con el mismo cuadro.
 *
 * Cuatro estados de base, en vez de un hueco por bloque:
 * - **Sin ninguna oportunidad** (`sinOportunidades`): `primer-dia.tsx`.
 * - **Sin base en el histórico** (`cierres_historico < n_minimo`): la montaña y,
 *   en vez de tasas, los cierres que faltan (`pocos-cierres.tsx`).
 * - **Sin base en el periodo** pero sí en el histórico: lo dice y ofrece el
 *   histórico.
 * - Con base: la pantalla entera.
 */
import * as React from "react";
import dynamic from "next/dynamic";

import { PanelLoading } from "@/components/console/panel";
import { PeriodoSelector } from "@/components/console/periodo-selector";
import type { Schemas } from "@/lib/api-types";
import type { PeriodoClave } from "@/lib/periodo";
import { cn } from "@/lib/utils";
import { PERIODO_DIRECCION } from "../_lib/capas";
import { dinero } from "../_lib/cumbre";
import { sinOportunidades } from "../_lib/sin-oportunidades";
import { CumbreDireccion } from "./cumbre/cumbre-direccion";
import { DireccionEsqueleto } from "./direccion-esqueleto";
import { HojaResultado } from "./hoja-resultado";

// Los dos estados de arranque y la lista de pendientes no salen casi nunca.
const PrimerDia = dynamic(() => import("./primer-dia").then((modulo) => modulo.PrimerDia), {
  loading: () => <DireccionEsqueleto />,
});
const PocosCierres = dynamic(() => import("./pocos-cierres").then((modulo) => modulo.PocosCierres), {
  loading: () => <PanelLoading height={260} />,
});
const ApuntarResultados = dynamic(() => import("./apuntar-resultados").then((modulo) => modulo.ApuntarResultados), {
  loading: () => <PanelLoading height={260} />,
});
const ContratosQueAcaban = dynamic(() => import("./contratos-que-acaban").then((modulo) => modulo.ContratosQueAcaban));

export function ResultadoView({
  cuadro,
  periodo,
  onPeriodo,
  actualizando,
}: {
  cuadro: Schemas["CuadroDireccion"];
  periodo: PeriodoClave;
  onPeriodo: (periodo: PeriodoClave) => void;
  /** Lo que se ve es del periodo anterior mientras llega el elegido. */
  actualizando: boolean;
}) {
  const [apuntando, setApuntando] = React.useState(false);
  if (sinOportunidades(cuadro)) return <PrimerDia cuadro={cuadro} />;

  const pasado = cuadro.anio_anterior;
  const cerrado = periodo === "anio_pasado" && pasado != null;
  const { cumbre, objetivo } = cerrado ? pasado : cuadro;
  const sinBase = cuadro.cierres_historico < cuadro.n_minimo;
  const irAApuntar = () => {
    setApuntando(true);
    document.getElementById("apuntar-resultados")?.focus();
  };
  return (
    <>
      {/* Si la API vuelve a una versión sin montaña (ADR-042), la hoja se entiende igual. */}
      {cumbre && objetivo ? (
        <CumbreDireccion
          cumbre={cumbre}
          objetivo={objetivo}
          organizationId={cuadro.organization_id}
          pendientes={{ total: cuadro.pendientes_resultado, desde: cuadro.pendientes_resultado_muestra?.[0]?.desde }}
          sinBase={sinBase}
          cerrado={cerrado}
          otroAnio={
            cerrado
              ? { texto: `Ver ${objetivo.anio + 1}`, onVer: () => onPeriodo(PERIODO_DIRECCION) }
              : pasado && {
                  texto: `Ver ${pasado.objetivo.anio} (${dinero(pasado.objetivo.ganado_eur)})`,
                  onVer: () => onPeriodo("anio_pasado"),
                }
          }
          onApuntar={sinBase ? undefined : irAApuntar}
        />
      ) : null}
      <div className="space-y-10 pt-8" aria-busy={actualizando || undefined}>
        {sinBase ? (
          <PocosCierres cuadro={cuadro} />
        ) : (
          <>
            {apuntando ? (
              <ApuntarResultados
                pendientes={cuadro.pendientes_resultado_muestra ?? []}
                total={cuadro.pendientes_resultado}
                presentadas={cuadro.cumbre?.presentadas}
                enfocar
              />
            ) : null}
            <div className="space-y-6">
              <PeriodoSelector periodo={periodo} onChange={onPeriodo} />
              <div className={cn("space-y-10", actualizando && "opacity-60")}>
                <HojaResultado cuadro={cuadro} periodo={periodo} onVerHistorico={() => onPeriodo("historico")} />
              </div>
            </div>
          </>
        )}
        {cerrado ? null : <ContratosQueAcaban />}
      </div>
    </>
  );
}
