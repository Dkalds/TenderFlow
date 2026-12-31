"use client";

import * as React from "react";
import { Aviso, EnlaceIr, PanelError, PanelLoading, SUPERFICIE_PANEL } from "@/components/console/panel";
import { useCompetenciaEsperada } from "@/hooks/use-competencia-esperada";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { usePursuitChecklist } from "@/hooks/use-pursuit-checklist";
import { usePursuitCostes } from "@/hooks/use-pursuit-costes";
import { usePursuitGoNoGo, type PuntuacionGoNoGo } from "@/hooks/use-pursuit-go-no-go";
import { esTerminal, type Pursuit } from "@/hooks/use-pursuits";
import { cn, formatNumber, formatPercent } from "@/lib/utils";
import { diaCorto } from "../_lib/fases-ficha";
import { cuantos } from "../_lib/frase-fase";
import { useFicha } from "./ficha-contexto";
import { FilaCriterio } from "./fila-criterio";

const DECISION = { go: "Go", no_go: "No-Go" } as const;
const esDecision = (valor: string | null | undefined): valor is keyof typeof DECISION =>
  valor === "go" || valor === "no_go";

/** Lo que la ficha ya sabe de cada criterio, sin puntuarlo por nadie. */
function useDatosDeCriterio(pursuit: Pursuit): Map<string, string> {
  const contraste = usePursuitChecklist(pursuit.id).data;
  const competencia = useCompetenciaEsperada(pursuit.licitacion_id).data;
  const costes = usePursuitCostes(pursuit.id).data;
  const datos = new Map<string, string>();
  if (contraste && contraste.requisitos_extraidos > 0) {
    datos.set(
      "capacidad",
      `Cumple ${contraste.cumple} de ${cuantos(contraste.requisitos_extraidos, "requisito", "requisitos")}.`,
    );
  }
  if (competencia?.ofertas.estimacion != null) {
    // Sin el punto de «S.L.»: el de la frase ya va detrás.
    const quien = competencia.incumbente?.adjudicatario?.replace(/\.$/, "");
    datos.set(
      "competencia",
      `Se esperan unas ${cuantos(competencia.ofertas.estimacion, "oferta", "ofertas")}.${quien ? ` La última la ganó ${quien}.` : ""}`,
    );
  }
  const margen = costes?.margenes?.find(({ origen }) => origen === "oferta_prevista")?.margen_pct;
  if (margen != null) datos.set("rentabilidad", `Margen del ${formatPercent(margen * 100, 1)} con la oferta prevista.`);
  return datos;
}

function Recuento({ data }: { data: PuntuacionGoNoGo }) {
  const sale = data.recomendacion;
  if (!esDecision(sale)) return null;
  return (
    <div className="flex items-center gap-3">
      <p className="tf-tnum font-display text-tf-title font-semibold" aria-label="Puntuación total">
        {/* Dos decimales: con uno, un 2,96 se leería como el 3,0 del umbral. */}
        {formatNumber(data.total, "es-ES", { decimales: 2 })}
        <span className="text-tf-body font-normal"> de 5</span>
      </p>
      <p
        className={cn(
          "text-tf-body rounded-md px-2.5 py-1 font-semibold whitespace-nowrap",
          sale === "go" ? "bg-primary-selected text-primary" : "bg-destructive/10 text-destructive",
        )}
      >
        Sale {DECISION[sale]}
      </p>
    </div>
  );
}

/**
 * Los cinco criterios del Go/No-Go con lo que se sabe de cada uno, y lo que sale
 * al ponderarlos (C6.4, D30).
 *
 * **Informa, no decide**: la decisión son los botones de arriba, y cuando
 * contradice a la matriz se dice (`discrepa`), sin impedirla. Nada se calcula
 * aquí (ADR-014): total, umbral, recomendación y discrepancia llegan de la API
 * con los pesos de la organización.
 */
export function ParaDecidir() {
  const { pursuit } = useFicha();
  const { data, isPending, error, refetch } = usePursuitGoNoGo(pursuit.id);
  const datos = useDatosDeCriterio(pursuit);
  const editable = usePuedeEscribir();
  const tituloId = React.useId();
  const decidida = esDecision(pursuit.decision) ? DECISION[pursuit.decision] : null;
  const cerrada = esTerminal(pursuit.status);

  return (
    <section
      id="ficha-decision"
      tabIndex={-1}
      aria-labelledby={tituloId}
      className={cn(SUPERFICIE_PANEL, "min-w-0 outline-none")}
    >
      <div className="flex min-h-14 flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-2 md:px-5">
        <h2 id={tituloId} className="font-display text-tf-title font-semibold">
          {decidida || cerrada ? "Con qué se decidió" : "Para decidir"}
        </h2>
        {data ? <Recuento data={data} /> : null}
      </div>

      {decidida ? (
        <p className="border-divider-subtle text-tf-body border-t px-4 py-3 wrap-anywhere md:px-5">
          <strong className="font-semibold">
            {decidida}
            {pursuit.decision_at ? `, ${diaCorto(pursuit.decision_at)}` : ""}.
          </strong>{" "}
          {pursuit.decision_reason ? <span>{pursuit.decision_reason}</span> : "Sin motivo anotado."}
        </p>
      ) : cerrada ? (
        <p className="border-divider-subtle text-tf-body border-t px-4 py-3 md:px-5">
          Se cerró sin decidir Go o No-Go.
        </p>
      ) : null}

      {isPending ? (
        <PanelLoading height={260} />
      ) : !data ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar los criterios"
          error={error}
          message={error ? undefined : "No hay respuesta que enseñar. Vuelve a intentarlo."}
          onRetry={() => void refetch()}
          className="px-4 md:px-5"
        />
      ) : cerrada && data.criterios_puntuados === 0 ? (
        // Cinco filas vacías pedirían puntuar lo que ya se cerró.
        <p className="border-divider-subtle text-tf-body text-muted-foreground border-t px-4 py-3 md:px-5">
          No se puntuó ningún criterio.
        </p>
      ) : (
        <>
          <ul aria-label="Criterios">
            {data.criterios.map((criterio) => (
              <FilaCriterio
                key={criterio.criterio}
                criterio={criterio}
                pursuitId={pursuit.id}
                dato={datos.get(criterio.criterio)}
                editable={editable}
              />
            ))}
          </ul>
          <div className="border-divider-subtle text-tf-meta text-muted-foreground flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-t px-4 py-2 md:px-5">
            <p>
              {data.criterios_puntuados === 0
                ? "Puntúa al menos un criterio para ver qué sale."
                : data.completa
                  ? `Sale Go desde ${formatNumber(data.umbral, "es-ES", { decimales: 1 })}.`
                  : `Provisional: ${data.criterios_puntuados} de ${data.criterios.length} criterios puntuados. Sale Go desde ${formatNumber(data.umbral, "es-ES", { decimales: 1 })}.`}
            </p>
            <EnlaceIr href="/equipo?tab=organizacion#pesos">Pesos de los criterios</EnlaceIr>
          </div>
          {data.discrepa && decidida && esDecision(data.recomendacion) ? (
            <div className="px-4 pb-4 md:px-5">
              <Aviso
                tone="warning"
                title={`Se decidió ${decidida} y los criterios dan ${DECISION[data.recomendacion]}`}
              >
                Puede estar justificado: queda a la vista para revisarlo después.
              </Aviso>
            </div>
          ) : null}
        </>
      )}
    </section>
  );
}
