"use client";

/**
 * Votos del asistente: si sus respuestas ayudan y a qué preguntas responde mal.
 *
 * Los pulgares del chat se guardaban y nadie podía leerlos. Se enseña el
 * recuento con su población («3 de 4») y no un porcentaje: con pocos votos, un
 * 75 % aparenta una precisión que no hay. El texto de la pregunta solo está si
 * quien votó dio permiso para guardarlo; una ficha o un resumen no responden a
 * una pregunta, y se señalan por su expediente.
 */

import Link from "next/link";

import {
  Panel,
  PanelEmpty,
  PanelError,
  PanelTitle,
  ROTULO_DATO,
  StatCell,
  StatStrip,
} from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDate, formatNumber } from "@/lib/utils";
import { useVotosAsistente } from "../../_hooks/use-votos-asistente";

const DIAS = 90;

/** Los tres sitios desde los que se vota; uno que no esté aquí sale tal cual. */
const MODO: Record<string, string> = {
  ficha: "Ficha de la licitación",
  pregunta: "Preguntas del chat",
  resumen: "Resúmenes",
};

export function VotosAsistenteCard() {
  const { data, isLoading, error, refetch } = useVotosAsistente(DIAS);

  return (
    <Panel>
      <PanelTitle as="h2" title="Votos del asistente" hint={`Últimos ${DIAS} días`} />
      {error ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar los votos"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : isLoading || !data ? (
        <Skeleton className="h-16 w-full" />
      ) : data.modos.length === 0 ? (
        <PanelEmpty
          size="sm"
          title="Nadie ha votado todavía"
          hint="Aquí se verá qué respuestas del asistente ayudan y cuáles no."
        />
      ) : (
        <div className="space-y-4">
          <StatStrip columns={3}>
            {/* Los tres siempre: la API solo manda los que tienen votos. */}
            {[...new Set([...Object.keys(MODO), ...data.modos.map((m) => m.modo)])].map((modo) => {
              const votos = data.modos.find((m) => m.modo === modo);
              return (
                <StatCell
                  key={modo}
                  label={MODO[modo] ?? modo}
                  value={votos ? `${formatNumber(votos.utiles)} de ${formatNumber(votos.total)}` : "—"}
                  hint={!votos ? "sin votos" : votos.total === 1 ? "respuesta útil" : "respuestas útiles"}
                />
              );
            })}
          </StatStrip>
          {data.peores.length > 0 && (
            <div>
              <h3 className={ROTULO_DATO}>Con más votos en contra</h3>
              <ul className="divide-divider border-divider mt-2 divide-y rounded-md border">
                {data.peores.map((p) => (
                  <li
                    key={`${p.modo}-${p.pregunta_hash}-${p.licitacion_id ?? ""}`}
                    className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 p-3"
                  >
                    <p className="text-tf-body min-w-0 flex-1 basis-64">
                      {p.licitacion_id ? (
                        <Link
                          href={`/detalle?lic=${encodeURIComponent(p.licitacion_id)}`}
                          className="decoration-divider hover:text-foreground font-mono break-all underline underline-offset-4"
                        >
                          {p.licitacion_id}
                        </Link>
                      ) : (
                        (p.ejemplo ?? (
                          <span className="text-muted-foreground">
                            {p.modo === "pregunta" ? "Quien votó no dejó guardar el texto" : "Voto sin expediente"}
                          </span>
                        ))
                      )}
                    </p>
                    <p className="tf-tnum text-tf-meta text-muted-foreground">
                      {MODO[p.modo] ?? p.modo} · {formatNumber(p.negativos)} en contra de {formatNumber(p.total)}
                      {p.ultima_vez ? ` · ${formatDate(p.ultima_vez)}` : ""}
                    </p>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </Panel>
  );
}
