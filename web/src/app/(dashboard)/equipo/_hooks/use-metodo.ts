"use client";

import { type Organization, useOrganizationMembers } from "@/hooks/use-organization";
import { useOrganizationSettings, useUpdateOrganizationSettings } from "@/hooks/use-organization-settings";
import { useGuardarPlantillaTareas, usePlantillaTareas } from "@/hooks/use-plantilla-tareas";
import { usePursuitMetrics } from "@/hooks/use-pursuits";
import { useGuardarReportSchedule, useReportSchedule, type GuardarProgramacion } from "@/hooks/use-report-schedule";
import { toast } from "@/lib/toast";
import { type Decision, enOrden, fasesParaGuardar, ofertaDeEjemplo } from "../_lib/metodo";
import { PANELES_DE_METODO } from "../_lib/pestanas";
import { useBorrador } from "./use-borrador";
import { useEfectoGoNoGo, useGuardarPesosGoNoGo, usePesosGoNoGo } from "./use-pesos-go-no-go";
import { usePulsoEquipo } from "./use-pulso";

/**
 * Las cuatro paradas de Método y lo que se ensaya en cada una. Los borradores viven
 * aquí y no en cada editor: cambiar de parada no pierde lo que aún no se ha guardado,
 * y la frase y los carteles cuentan ya con ello.
 */
export function useMetodo({ id, is_personal: esPersonal }: Organization, canManage: boolean) {
  // En la personal no hay equipo al que repartir tareas ni embudo que ponderar.
  const compartida = esPersonal ? null : id;
  // El resumen lo lee solo quien ve Dirección: al resto, la API le respondería 403.
  const deDireccion = canManage ? id : null;

  const pesos = usePesosGoNoGo(id);
  const guardados = pesos.data;
  const decision = useBorrador<Decision>(
    guardados && {
      pesos: Object.fromEntries(guardados.criterios.map(({ criterio, peso }) => [criterio, peso ?? 1])),
      umbral: guardados.umbral,
    },
  );
  const efecto = useEfectoGoNoGo(id, decision.valor);
  const guardarPesos = useGuardarPesosGoNoGo(id);

  const plantilla = usePlantillaTareas(compartida);
  const tareas = useBorrador(plantilla.data && enOrden(plantilla.data.tareas ?? []));
  const guardarTareas = useGuardarPlantillaTareas(compartida);
  const pulso = usePulsoEquipo(compartida);
  const ejemplo = pulso.data ? ofertaDeEjemplo(pulso.data.ofertas ?? [], tareas.valor ?? []) : null;

  const ajustes = useOrganizationSettings(compartida);
  const deSerie = ajustes.data?.probabilidades_etapa_default ?? {};
  const fasesGuardadas = ajustes.data && { ...deSerie, ...ajustes.data.probabilidades_etapa };
  const fases = useBorrador<Record<string, number>>(fasesGuardadas);
  const guardarAjustes = useUpdateOrganizationSettings(compartida);
  const metricas = usePursuitMetrics();

  const informe = useReportSchedule(deDireccion);
  const { data: programado } = informe;
  const resumen = useBorrador<GuardarProgramacion>(
    programado && {
      activo: programado.activo,
      dia_semana: programado.dia_semana,
      hora_utc: programado.hora_utc,
      destinatarios: programado.destinatarios?.length ? programado.destinatarios : null,
    },
  );
  const guardarInforme = useGuardarReportSchedule(deDireccion);
  const miembros = useOrganizationMembers(deDireccion, { errorEnLinea: true });
  const equipo = (miembros.data ?? []).filter(({ status }) => status === "active");
  /** Cuántos correos de quienes administran, o `undefined` mientras no se sepa. */
  const administran =
    miembros.data && equipo.filter(({ role, email }) => email && (role === "owner" || role === "admin")).length;

  const paradas = PANELES_DE_METODO.filter((parada) =>
    parada === "informe" ? canManage : parada === "pesos" || !esPersonal,
  );

  /** Qué hay que arreglar antes de guardar, o `null`. */
  const impedimento =
    tareas.sucio && tareas.valor?.some(({ titulo }) => !titulo.trim())
      ? "Falta el nombre de una tarea."
      : resumen.sucio && resumen.valor?.activo && resumen.valor.destinatarios?.length === 0
        ? "Marca a alguien, o apaga el resumen."
        : null;

  const guardar = async () => {
    const envios: Promise<unknown>[] = [];
    if (decision.sucio && decision.valor) {
      envios.push(guardarPesos.mutateAsync(decision.valor).then(() => decision.descartar(decision.valor)));
    }
    if (tareas.sucio && tareas.valor) {
      const limpias = tareas.valor.map((tarea) => ({ ...tarea, titulo: tarea.titulo.trim() }));
      envios.push(guardarTareas.mutateAsync(limpias).then(() => tareas.descartar(tareas.valor)));
    }
    const nuevas = fases.valor;
    if (fases.sucio && nuevas && fasesGuardadas) {
      envios.push(
        guardarAjustes
          .mutateAsync(({ probabilidades_etapa }) => ({
            probabilidades_etapa: fasesParaGuardar(probabilidades_etapa, fasesGuardadas, nuevas, deSerie),
          }))
          .then(() => fases.descartar(nuevas)),
      );
    }
    if (resumen.sucio && resumen.valor) {
      envios.push(guardarInforme.mutateAsync(resumen.valor).then(() => resumen.descartar(resumen.valor)));
    }
    const resultados = await Promise.allSettled(envios);
    // El fallo de cada uno lo avisa el global de mutaciones, y su borrador se queda.
    if (resultados.every(({ status }) => status === "fulfilled")) {
      toast.success(esPersonal ? "Guardado." : "Guardado para todo el equipo.");
    }
  };

  const borradores = [decision, tareas, fases, resumen];
  return {
    id,
    esPersonal,
    canManage,
    paradas,
    consultas: { pesos, tareas: plantilla, probabilidades: ajustes, informe },
    criterios: guardados?.criterios ?? [],
    pesosGuardados: Object.fromEntries((guardados?.criterios ?? []).map(({ criterio, peso }) => [criterio, peso ?? 1])),
    decision,
    efecto,
    tareas,
    maxTareas: plantilla.data?.max_tareas ?? 20,
    editaTareas: plantilla.data?.puede_editar ?? false,
    ejemplo,
    fases,
    deSerie,
    metricas,
    resumen,
    programado,
    miembros,
    equipo,
    administran,
    impedimento,
    sucio: borradores.some(({ sucio }) => sucio),
    guardando:
      guardarPesos.isPending || guardarTareas.isPending || guardarAjustes.isPending || guardarInforme.isPending,
    guardar,
    descartar: () => {
      for (const borrador of borradores) borrador.descartar();
    },
  };
}

export type Metodo = ReturnType<typeof useMetodo>;
