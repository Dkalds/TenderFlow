"use client";

/**
 * Método: cómo trabaja el equipo, contado como el camino de una oferta. Cada parada es
 * algo que se decide una vez para todas, y se ensaya antes de guardarlo: la frase de
 * arriba y los carteles cambian con lo que se toca, y nada vale para el equipo hasta
 * que se guarda.
 */

import { useSearchParams } from "next/navigation";
import { AvisoCambiosSinGuardar, type Guardia } from "@/components/aviso-cambios-sin-guardar";
import { PanelError } from "@/components/console/panel";
import { FraseBanda } from "@/components/layout/banda";
import { MARCO } from "@/components/layout/marco";
import { Button } from "@/components/ui/button";
import type { Organization } from "@/hooks/use-organization";
import { cn } from "@/lib/utils";
import { type Metodo, useMetodo } from "../../_hooks/use-metodo";
import { ponerAncla } from "../../_lib/ancla";
import { aHorarioLocal, horarioLocalDisponible } from "../../_lib/horario-informe";
import { DIAS } from "@/hooks/use-report-schedule";
import { decimal, fraseDecision, fraseFases, fraseResumen, fraseTareas } from "../../_lib/metodo";
import { type Parada, paradaDe } from "../../_lib/pestanas";
import { Camino, type Cartel } from "./camino";
import { Decision } from "./decision";
import { Fases } from "./fases";
import { Informe } from "./informe";
import { Tareas } from "./tareas";

const EDITORES: Record<Parada, React.ComponentType<{ metodo: Metodo }>> = {
  pesos: Decision,
  tareas: Tareas,
  probabilidades: Fases,
  informe: Informe,
};

const PREGUNTAS: Record<Parada, string> = {
  pesos: "¿Vas a por ella?",
  tareas: "¿Qué hay que hacer?",
  probabilidades: "¿Cuánto cuenta?",
  informe: "¿Quién se entera?",
};

/** Lo que dice cada cartel, con lo que se está ensayando. */
function respuestaDe(parada: Parada, { decision, tareas, fases, resumen }: Metodo): string | null {
  if (parada === "pesos") return decision.valor ? `Desde ${decimal(decision.valor.umbral)} de 5` : null;
  if (parada === "tareas") {
    const n = tareas.valor?.length;
    return n === undefined ? null : n === 0 ? "Sin tareas" : `${n} ${n === 1 ? "tarea" : "tareas"}`;
  }
  if (parada === "probabilidades") {
    const valores = Object.values(fases.valor ?? {});
    if (!valores.length) return null;
    const [menos, mas] = [Math.min(...valores), Math.max(...valores)];
    return menos === mas ? `El ${mas} %` : `Del ${menos} al ${mas} %`;
  }
  if (!resumen.valor) return null;
  const { activo, dia_semana, hora_utc } = resumen.valor;
  if (!activo) return "Apagado";
  const { dia, hora } = horarioLocalDisponible()
    ? aHorarioLocal(dia_semana, hora_utc)
    : { dia: dia_semana, hora: hora_utc };
  const nombre = DIAS[dia] ?? "";
  return `${nombre.charAt(0).toUpperCase()}${nombre.slice(1)}, ${String(hora).padStart(2, "0")}:00`;
}

function fraseDe(parada: Parada, metodo: Metodo) {
  const { efecto, tareas, ejemplo, fases, metricas, resumen, administran } = metodo;
  const porFase = metricas.data?.pipeline_por_etapa;
  if (parada === "pesos") return efecto.data && fraseDecision(efecto.data);
  if (parada === "tareas") return tareas.valor && fraseTareas(tareas.valor, ejemplo);
  if (parada === "probabilidades") return fases.valor && porFase && fraseFases(porFase, fases.valor);
  return resumen.valor && fraseResumen(resumen.valor, administran);
}

export function MetodoView({
  organizacion,
  canManage,
  guardia,
}: {
  organizacion: Organization;
  canManage: boolean;
  guardia?: Guardia;
}) {
  // Next estrena objeto con cada URL, también si solo cambia el fragmento.
  useSearchParams();
  const metodo = useMetodo(organizacion, canManage);
  const { paradas, consultas } = metodo;
  const pedida = paradaDe(window.location.hash.slice(1));
  const abierta = pedida && paradas.includes(pedida) ? pedida : "pesos";
  const consulta = consultas[abierta];
  const Editor = EDITORES[abierta];
  const carteles: Cartel[] = paradas.map((parada) => ({
    parada,
    pregunta: PREGUNTAS[parada],
    respuesta: consultas[parada].isError ? "Sin leer" : respuestaDe(parada, metodo),
  }));

  return (
    <div className="flex h-full flex-col overflow-y-auto">
      <div className={cn(MARCO, "flex-none")}>
        <div aria-live="polite" className="px-4 pt-3 pb-4.5 md:px-7 md:pb-1.5">
          <FraseBanda primera="Así vive una oferta en tu equipo." {...fraseDe(abierta, metodo)} />
        </div>
        <Camino carteles={carteles} abierta={abierta} onAbrir={ponerAncla} />
      </div>
      <div className="flex-1 px-4 pt-7 pb-10 md:px-7">
        {!canManage && abierta !== "informe" ? (
          <p className="text-tf-body text-muted-foreground mb-4">Lo cambia quien administra el equipo.</p>
        ) : null}
        {consulta.isError ? (
          // Sin lo guardado, el editor enseñaría valores de partida como si fueran los del equipo.
          <PanelError
            title="No se pudo leer cómo trabaja tu equipo"
            error={consulta.error}
            onRetry={() => void consulta.refetch()}
          />
        ) : (
          <Editor metodo={metodo} />
        )}
      </div>
      {metodo.sucio ? <Guardar metodo={metodo} /> : null}
      <AvisoCambiosSinGuardar activo={metodo.sucio} guardia={guardia} />
    </div>
  );
}

function Guardar({ metodo }: { metodo: Metodo }) {
  const { esPersonal, impedimento, guardando, guardar, descartar } = metodo;
  return (
    <div className="sticky bottom-0 z-20 flex-none px-3 pb-3 md:px-7 md:pb-5">
      <div
        className={cn(
          MARCO,
          "text-tf-body flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl py-3 pr-3 pl-5 shadow-lg",
        )}
      >
        <p role="status" className="min-w-52 flex-1">
          {impedimento ?? (esPersonal ? "Hay cambios sin guardar." : "Has cambiado cómo trabaja todo el equipo.")}
        </p>
        <Button type="button" variant="ghost" className="max-md:h-11" disabled={guardando} onClick={descartar}>
          Descartar
        </Button>
        <Button
          type="button"
          className="max-md:h-11"
          disabled={guardando || impedimento !== null}
          onClick={() => void guardar()}
        >
          {guardando ? "Guardando…" : esPersonal ? "Guardar" : "Guardar para el equipo"}
        </Button>
      </div>
    </div>
  );
}
