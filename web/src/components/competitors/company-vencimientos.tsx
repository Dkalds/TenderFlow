"use client";

/** Los contratos que se le acaban en doce meses: los próximos concursos en los que defenderá lo suyo. */

import * as React from "react";

import { PanelEmpty, PanelError, PanelLoading } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { cn, formatNumber } from "@/lib/utils";

import { FilaVencimiento } from "@/app/(dashboard)/competencia/_components/competidores/contratos";
import { PAPEL, Seccion } from "@/app/(dashboard)/competencia/_components/competidores/piezas";
import type { AlcanceEmpresa } from "@/app/(dashboard)/competencia/_hooks/use-alcance-empresa";
import { useVencimientos } from "@/app/(dashboard)/competencia/_hooks/use-vencimientos";
import { tituloVencimientos } from "@/app/(dashboard)/competencia/_lib/analisis";
import { esEstimada } from "@/app/(dashboard)/competencia/_lib/resumen-empresa";

const A_LA_VISTA = 8;

export function CompanyVencimientos({
  ids,
  alcance: { tecnologia, historico },
}: {
  ids: readonly number[];
  alcance: AlcanceEmpresa;
}) {
  const { data, error, refetch } = useVencimientos(tecnologia, ids, { sinAmbito: historico });
  const [todos, setTodos] = React.useState(false);
  const porFecha = [...(data ?? [])].sort((a, b) =>
    (a.fecha_fin_efectiva ?? "").localeCompare(b.fecha_fin_efectiva ?? ""),
  );

  return (
    <Seccion
      titulo={data ? tituloVencimientos(data) : "Lo que se le acaba en 12 meses"}
      nota={porFecha.some(esEstimada) ? "Las fechas estimadas salen de la duración de cada contrato." : null}
    >
      <div className={cn(PAPEL, "px-4.5 py-1")}>
        {error && !data ? (
          <PanelError
            variant="inline"
            title="No se pudieron cargar los vencimientos"
            error={error}
            onRetry={() => void refetch()}
          />
        ) : !data ? (
          <PanelLoading height={320} className="my-3" />
        ) : !porFecha.length ? (
          <PanelEmpty
            title="Ningún contrato vence en 12 meses"
            hint="Solo cuentan los que publican su duración o su fecha de fin."
          />
        ) : (
          <>
            <ol>
              {porFecha.slice(0, todos ? undefined : A_LA_VISTA).map((v, i) => (
                <FilaVencimiento key={`${v.licitacion_id}-${i}`} vencimiento={v}>
                  <p className="line-clamp-2">{v.titulo}</p>
                </FilaVencimiento>
              ))}
            </ol>
            {porFecha.length > A_LA_VISTA ? (
              <Button
                variant="outline"
                className="my-3 h-11 w-full md:h-9"
                aria-expanded={todos}
                onClick={() => setTodos(!todos)}
              >
                {todos ? "Ver menos" : `Ver los ${formatNumber(porFecha.length)}`}
              </Button>
            ) : null}
          </>
        )}
      </div>
    </Seccion>
  );
}
