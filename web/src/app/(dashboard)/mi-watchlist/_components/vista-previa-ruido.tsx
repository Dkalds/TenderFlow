"use client";

/**
 * F5.5 — cuántas alertas habría dado la regla cada semana, y si es demasiadas.
 *
 * Las ocho barras, el umbral y el aviso son la respuesta de
 * `POST /watchlist/rules/preview` tal cual: la escala del dibujo es lo único
 * que se calcula aquí. El aviso lo decide la API (`ruido_alto`), no una
 * comparación en cliente, para que diga lo mismo en el alta y en la edición.
 *
 * Accesible sin mirar el dibujo: el SVG es decorativo (`aria-hidden`) y la
 * serie va en una tabla de solo lectura para el lector de pantalla, con el
 * umbral en su pie.
 */

import { Aviso } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { formatDate, formatFechaExpediente, formatNumber } from "@/lib/utils";
import type { PreviewRegla } from "../_hooks/use-preview-regla";

const ANCHO = 240;
const ALTO = 56;
const HUECO = 4;

export function VistaPreviaRuido({ preview }: { preview: PreviewRegla }) {
  const serie = preview.serie_semanal ?? [];
  const umbral = preview.umbral_semanal ?? null;
  if (serie.length === 0) {
    return (
      <p className="text-tf-meta text-muted-foreground">
        {formatNumber(preview.total)} licitación(es) coincidirían hoy. Sin serie semanal que enseñar.
      </p>
    );
  }
  const tope = Math.max(1, umbral ?? 0, ...serie.map((s) => s.n));
  const anchoBarra = (ANCHO - HUECO * (serie.length - 1)) / serie.length;
  const yUmbral = umbral != null ? ALTO - (umbral / tope) * ALTO : null;

  return (
    <figure className="border-divider space-y-2 rounded-md border p-3">
      <figcaption className="text-tf-meta font-medium">
        {formatNumber(preview.total)} licitación(es) coincidirían hoy · coincidencias por semana, últimas {serie.length}
      </figcaption>
      <svg
        viewBox={`0 0 ${ANCHO} ${ALTO}`}
        className="h-14 w-full max-w-[20rem]"
        aria-hidden="true"
        preserveAspectRatio="none"
      >
        {serie.map((semana, i) => {
          const alto = Math.max((semana.n / tope) * ALTO, semana.n > 0 ? 2 : 0);
          return (
            <rect
              key={semana.semana}
              x={i * (anchoBarra + HUECO)}
              y={ALTO - alto}
              width={anchoBarra}
              height={alto}
              rx={1.5}
              className="fill-primary"
            />
          );
        })}
        {yUmbral != null && (
          <line
            x1={0}
            x2={ANCHO}
            y1={yUmbral}
            y2={yUmbral}
            strokeDasharray="4 3"
            strokeWidth={1}
            className="stroke-muted-foreground"
          />
        )}
      </svg>
      <div className="text-tf-micro text-muted-foreground flex max-w-[20rem] justify-between">
        <span>{formatDate(serie[0].semana)}</span>
        {umbral != null && <span>- - umbral {formatNumber(umbral)}/semana</span>}
        <span>{formatDate(serie[serie.length - 1].semana)}</span>
      </div>
      <table className="sr-only">
        <caption>Coincidencias por semana</caption>
        <thead>
          <tr>
            <th scope="col">Semana del</th>
            <th scope="col">Coincidencias</th>
          </tr>
        </thead>
        <tbody>
          {serie.map((semana) => (
            <tr key={semana.semana}>
              <td>{formatDate(semana.semana)}</td>
              <td>{semana.n}</td>
            </tr>
          ))}
        </tbody>
        {umbral != null && (
          <tfoot>
            <tr>
              <td colSpan={2}>Umbral de aviso: {umbral} por semana de media.</td>
            </tr>
          </tfoot>
        )}
      </table>
      {preview.ruido_alto && (
        <Aviso tone="warning">
          De media pasa de {umbral != null ? formatNumber(umbral) : "el umbral de"} coincidencias por semana: esta regla
          va a hacer ruido. Acótala con un CPV, un importe mínimo o una comunidad autónoma.
        </Aviso>
      )}
      <p className="text-tf-micro text-muted-foreground">
        Simulación al publicarse, con los criterios y señales actuales. No confirma que se enviaran avisos.
      </p>
      {preview.revision && <RevisionDeRegla revision={preview.revision} />}
    </figure>
  );
}

function RevisionDeRegla({ revision }: { revision: NonNullable<PreviewRegla["revision"]> }) {
  const media = (n: number) => formatNumber(n, "es-ES", { decimales: 1 });
  return (
    <section className="text-tf-meta border-divider space-y-2 border-t pt-3" aria-label="Oportunidades omitidas">
      <h3 className="font-medium">Oportunidades omitidas por esta regla</h3>
      <p>
        Coincidencias por semana: {media(revision.media_semanal_actual)} con la regla guardada y{" "}
        {media(revision.media_semanal_simulada)} con la propuesta.
      </p>
      {revision.analizadas === 0 ? (
        <p className="text-muted-foreground">
          No hay expedientes para comparar desde el {formatDate(revision.desde)}. Vigila empresas en Competencia para
          revisar sus adjudicaciones.
        </p>
      ) : (
        <>
          <p className="text-muted-foreground">
            {revision.analizadas} expedientes de empresas vigiladas, entre las últimas {revision.limite_adjudicaciones}{" "}
            adjudicaciones desde el {formatDate(revision.desde)}. Con el cambio recuperarías {revision.recuperadas} con
            llegada a tiempo y perderías {revision.perdidas}.
          </p>
          {revision.omitidas.length === 0 ? (
            <p>La regla guardada cubre todos los expedientes analizados.</p>
          ) : (
            <details>
              <summary className="text-primary cursor-pointer font-medium">
                Ver exclusiones y llegadas tardías ({revision.omitidas.length})
              </summary>
              <ul className="divide-divider divide-y">
                {revision.omitidas.map((item) => (
                  <li key={item.id_externo} className="space-y-1 py-3 wrap-anywhere">
                    <EnlaceFicha idExterno={item.id_externo} className="font-medium hover:underline">
                      {item.titulo ?? item.id_externo}
                    </EnlaceFicha>
                    <p>
                      {item.empresa} · {formatDate(item.adjudicacion)}
                    </p>
                    <p className="text-tf-micro text-muted-foreground">
                      Publicación: {formatFechaExpediente(item.publicacion)} · Primera captura:{" "}
                      {formatFechaExpediente(item.primera_extraccion)} · Cierre: {formatFechaExpediente(item.cierre)}
                    </p>
                    <p>Guardada: {item.exclusiones.join(" · ") || "coincide"}</p>
                    <p>Propuesta: {item.exclusiones_simuladas.join(" · ") || "coincide"}</p>
                    <p className="text-muted-foreground">
                      {item.llegada_tardia === true
                        ? "La primera captura llegó con el plazo vencido. Cambiar filtros no lo corrige."
                        : item.llegada_tardia === null
                          ? "Sin datos suficientes para saber si llegó a tiempo."
                          : "La primera captura llegó en plazo."}
                    </p>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
    </section>
  );
}
