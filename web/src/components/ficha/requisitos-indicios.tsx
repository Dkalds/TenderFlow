import { Aviso } from "@/components/console/panel";
import type { IndicioPliego, PlazoRecursoEspecial } from "@/hooks/use-condiciones-oficiales";
import { diaISO, formatDate } from "@/lib/utils";

/**
 * Lo que conviene revisar antes de presentarse, con su artículo. Una sola
 * banda con la lista dentro, no una por indicio: son notas para leer, no
 * alertas que compitan entre sí.
 */
export function Indicios({ indicios, plazo }: { indicios: IndicioPliego[]; plazo: PlazoRecursoEspecial | null }) {
  if (indicios.length === 0) return null;
  return (
    <Aviso
      tone="warning"
      role="note"
      title={indicios.length === 1 ? "Una condición a revisar" : `${indicios.length} condiciones a revisar`}
    >
      <ul className="mt-1.5 space-y-2">
        {indicios.map((indicio) => (
          <li key={`${indicio.codigo}-${indicio.lote_numero ?? ""}-${indicio.titulo}`} className="space-y-0.5">
            <p className="text-tf-body leading-snug font-medium">
              {indicio.titulo}
              {indicio.lote_numero != null && (
                <span className="text-muted-foreground font-normal"> · Lote {indicio.lote_numero}</span>
              )}
            </p>
            <p className="text-tf-body leading-snug">{indicio.detalle}</p>
            {indicio.cita && (
              <p className="text-muted-foreground">
                Publicado: <q>{indicio.cita}</q>
              </p>
            )}
            <p className="text-muted-foreground">{indicio.base_legal}</p>
          </li>
        ))}
      </ul>
      {plazo && <PlazoRecurso plazo={plazo} />}
      <p className="text-muted-foreground mt-2.5">
        Son indicios: la ley admite excepciones justificadas en el expediente. Si te afectan, pide aclaración al órgano
        dentro del plazo de preguntas.
      </p>
    </Aviso>
  );
}

/**
 * Hasta cuándo se puede recurrir el pliego. La fecha llega calculada de la
 * API; aquí solo se elige el verbo según si ya pasó. Se formatea en UTC
 * porque es un día de calendario, no un instante.
 */
function PlazoRecurso({ plazo }: { plazo: PlazoRecursoEspecial }) {
  const vence = formatDate(plazo.vence, "es-ES", "UTC");
  return (
    <div className="border-divider mt-2.5 space-y-0.5 border-t pt-2.5">
      <p className="text-tf-body leading-snug font-medium">
        {plazo.vence < diaISO()
          ? `Según la fecha del anuncio, el plazo para recurrir los pliegos habría vencido el ${vence}`
          : `Puedes recurrir los pliegos hasta el ${vence}`}
      </p>
      <p className="text-muted-foreground">
        Fecha orientativa: {plazo.dias_habiles} días hábiles desde el anuncio de licitación (
        {formatDate(plazo.desde, "es-ES", "UTC")}), sin contar festivos autonómicos ni locales. Si los pliegos se
        publicaron más tarde, el plazo corre desde entonces: compruébalo en la publicación oficial.
      </p>
      <p className="text-muted-foreground">{plazo.base_legal}</p>
    </div>
  );
}
