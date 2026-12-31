"use client";

import { PanelError } from "@/components/console/panel";
import { FichaRequisitos } from "@/components/ficha/ficha-requisitos";
import { ChecklistGoNoGo } from "@/components/pursuits/checklist-go-no-go";
import { PanelEsqueleto } from "@/components/pursuits/panel-esqueleto";
import { PreguntasOrganoPanel } from "@/components/pursuits/preguntas-organo";
import { useLicitacion } from "@/hooks/use-licitacion";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { llevarA } from "@/lib/llevar-a";
import { perfilDe } from "../_lib/rio-ficha";
import { Detalle, Escena } from "./escena";
import { useFicha } from "./ficha-contexto";

const CAUCE = perfilDe(() => 30);

/** Qué pide el pliego y qué se cumple de ello. */
export function VistaEncaje() {
  const { pursuit } = useFicha();
  const { data, isPending, error, refetch } = useLicitacion(pursuit.licitacion_id);
  return (
    <>
      <Escena frase={{ primera: "Lo que pide el pliego.", segunda: null, espera: false }} perfil={CAUCE} />
      <Detalle>
        <ChecklistGoNoGo
          pursuitId={pursuit.id}
          licitacionId={pursuit.licitacion_id}
          onAbrirPliego={() => llevarA("ficha-pliego")}
        />
        <div id="ficha-pliego" tabIndex={-1} className="outline-none">
          {isPending ? (
            <PanelEsqueleto />
          ) : !data ? (
            <PanelError title="No se pudieron cargar los requisitos" error={error} onRetry={() => void refetch()} />
          ) : (
            // El mismo GET que tipa /detalle: ver `ficha-flotante.tsx`.
            <FichaRequisitos licitacion={data as LicitacionDetail} variante="completa" />
          )}
        </div>
        <PreguntasOrganoPanel pursuitId={pursuit.id} licitacionId={pursuit.licitacion_id} />
      </Detalle>
    </>
  );
}
