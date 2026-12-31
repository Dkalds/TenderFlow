"use client";

import { EnlaceIr, PanelError } from "@/components/console/panel";
import { SociosUte } from "@/components/competitors/socios-ute";
import { alPulsarFicha, rutaFicha } from "@/components/ficha/enlace-ficha";
import { faltaDatoPropio } from "@/components/pursuits/veredicto-requisito";
import { useChecklistLicitacion } from "@/hooks/use-licitacion";
import { usePipelineAgenda } from "@/hooks/use-pursuits";
import type { RadarTender } from "@/hooks/use-radar";
import { daysLeft } from "@/lib/utils";
import { conclusionRequisitos, pliegoLeido } from "../../oportunidades/[id]/_lib/conclusion-requisitos";

/** Solo tras pedir el contraste: recorrer las filas con J/K no pide un checklist por fila. */
export default function RadarContraste({ tender }: { tender: RadarTender }) {
  const checklist = useChecklistLicitacion(tender.id_externo);
  const agenda = usePipelineAgenda({ soloMios: false, tecnologia: null, ccaa: null });
  const dias = daysLeft(tender.fecha_limite);
  const coinciden = agenda.data?.items?.filter(
    (item) =>
      dias !== null &&
      item.kind === "pursuit" &&
      item.pursuit_id != null &&
      item.due_kind === "plazo" &&
      !item.expediente_cerrado &&
      item.urgencia !== "vencida" &&
      item.dias_restantes === dias &&
      item.licitacion_id !== tender.id_externo,
  );
  const datos = checklist.data;
  const familias = datos?.familias ?? [];
  const incumple = familias.filter((f) => !f.sin_hechos && f.veredicto === "no_cumple");
  const dudas = familias.filter((f) => f.sin_hechos || f.veredicto === "desconocido");
  const faltaCapacidad = familias.some((familia) => familia.items?.some(faltaDatoPropio));
  return (
    <div className="space-y-2">
      {checklist.error ? (
        <PanelError
          title="No se pudieron contrastar los requisitos"
          variant="inline"
          error={checklist.error}
          onRetry={() => void checklist.refetch()}
        />
      ) : !datos ? (
        <p role="status">Consultando requisitos…</p>
      ) : (
        <>
          <p role="status">{conclusionRequisitos(datos)}.</p>
          {incumple.map((familia) => (
            <p key={familia.familia} className="text-destructive">
              {familia.etiqueta}: {familia.items?.find((item) => item.veredicto === "no_cumple")?.motivo ?? "No cumple"}
            </p>
          ))}
          {dudas.length > 0 && <p>Por comprobar: {dudas.map((f) => f.etiqueta).join(", ")}.</p>}
          {faltaCapacidad && (
            <EnlaceIr href="/equipo?tab=organizacion#capacidad">Completar los datos de capacidad que faltan</EnlaceIr>
          )}
          <EnlaceIr href={rutaFicha(tender.id_externo)} onClick={(evento) => alPulsarFicha(evento, tender.id_externo)}>
            {!datos.requisitos_extraidos || !pliegoLeido(datos.ficha_estado)
              ? "Revisar la documentación"
              : "Ver los requisitos y sus fuentes"}
          </EnlaceIr>
          {datos.no_cumple > 0 && (
            <>
              <p>Antes de descartar, comprueba en el pliego si una UTE podría cubrir el requisito.</p>
              <SociosUte cpv={tender.cpv} ccaa={tender.ccaa} />
            </>
          )}
        </>
      )}
      {agenda.error ? (
        <PanelError
          title="No se pudo consultar la agenda"
          variant="inline"
          error={agenda.error}
          onRetry={() => void agenda.refetch()}
        />
      ) : !agenda.data ? (
        <p role="status">Consultando la agenda del equipo…</p>
      ) : (
        <>
          {coinciden?.length ? (
            <>
              <p className="font-medium">Revisa la disponibilidad: otras ofertas cierran el mismo día.</p>
              <ul>
                {coinciden.slice(0, 3).map((item) => (
                  <li key={item.pursuit_id}>
                    <EnlaceIr href={`/oportunidades/${item.pursuit_id}`}>{item.titulo ?? item.licitacion_id}</EnlaceIr>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="text-muted-foreground">La agenda recoge compromisos, no las horas libres del equipo.</p>
          )}
          <EnlaceIr href="/mi-pipeline">
            {agenda.data.pursuits_truncados ? "Ver agenda parcial" : "Ver la agenda del equipo"}
          </EnlaceIr>
        </>
      )}
    </div>
  );
}
