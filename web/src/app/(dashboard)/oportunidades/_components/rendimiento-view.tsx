"use client";

/**
 * «Resultados» — qué ha salido bien y qué no, y por qué: `?vista=rendimiento` de
 * Oportunidades. El `?vista=embudo` viejo de `/mi-pipeline` reenvía aquí.
 *
 * Arriba, el embudo como río: entra lo identificado, se desprenden las retiradas
 * y las perdidas y lo ganado llega al mar. Debajo, los motivos, lo que puede
 * entrar y si el Radar acierta.
 *
 * Todos los números (conteos, tasas, importe, mediana, calidad del Radar) vienen
 * del backend sobre el periodo pedido, y todos hablan **de la misma ventana**.
 * `rangoDePeriodo` sólo traduce la elección a `period_from`/`period_to`: quien
 * recorta el dataset es el backend (ADR-014). El selector va en la cabecera del
 * espacio (`rendimiento-acciones.tsx`).
 */
import * as React from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { PanelEmpty, PanelError } from "@/components/console/panel";
import { CifraBanda, CifrasBanda, FraseBanda, Recuadro } from "@/components/layout/banda";
import { MARCO } from "@/components/layout/marco";
import { VistaMarcoEsqueleto } from "@/components/layout/marco-esqueleto";
import { buttonVariants } from "@/components/ui/button";
import { useHidratado } from "@/hooks/use-hidratado";
import { useMediaQuery } from "@/hooks/use-media-query";
import type { PursuitMetrics } from "@/hooks/use-pursuits";
import { PERIODO_POR_DEFECTO, periodoDeUrl, rangoDePeriodo } from "@/lib/periodo";
import { cn, formatCompactCurrency } from "@/lib/utils";
import { useMetricasPeriodo } from "../_hooks/use-metricas-periodo";
import { cabeceraResultados, duracion, embudoDe } from "../_lib/embudo";
import { AciertoRadar } from "./rendimiento/acierto-radar";
import { EmbudoAncho, EmbudoEstrecho } from "./rendimiento/embudo";
import { type CausaCierre, causaDeEntrada, PorQue } from "./rendimiento/por-que";
import { ValorPonderado } from "./rendimiento/valor-ponderado";

/** Lo que la pantalla enseñará, para cuando aún no hay ninguna oportunidad. */
const LO_QUE_HABRA = [
  {
    titulo: "Dónde acaba cada una",
    descripcion: "Cuántas presentas, cuántas ganas y cuántas se quedan por el camino.",
  },
  { titulo: "Por qué pierdes", descripcion: "Los motivos de cada cierre, y los de cada retirada." },
  { titulo: "Lo que puede entrar", descripcion: "Lo abierto, ponderado y repartido por trimestre." },
];

export default function RendimientoView() {
  const params = useSearchParams();
  const periodo = periodoDeUrl(params.get("periodo"));
  // `new Date()` en cada render no desestabiliza la clave de la consulta:
  // `rangoDePeriodo` trunca al día, así que la ventana es la misma cadena
  // durante toda la sesión (el porqué, en `lib/periodo.ts`).
  // eslint-disable-next-line react-hooks/purity -- ver arriba
  const rango = rangoDePeriodo(periodo, new Date());
  const { data, isPending, isPlaceholderData, error, refetch } = useMetricasPeriodo(rango);
  // El histórico comparte su entrada de caché con la página, que se hidrata antes.
  const hidratado = useHidratado();

  if (error) {
    return (
      <div className="h-full overflow-y-auto">
        <Recuadro>
          <PanelError
            variant="inline"
            title="No se pudieron cargar los resultados"
            error={error}
            onRetry={() => void refetch()}
          />
        </Recuadro>
      </div>
    );
  }
  if (isPending || !hidratado) return <VistaMarcoEsqueleto />;

  // De un periodo vacío al histórico, lo que hay a la vista sigue siendo del periodo.
  if (data.pursuits_identified === 0 && periodo === PERIODO_POR_DEFECTO && !isPlaceholderData) {
    return (
      <div className="h-full overflow-y-auto">
        <Recuadro>
          <PanelEmpty
            size="pagina"
            title="Todavía no hay oportunidades"
            hint="Los resultados salen de las señales del Radar que conviertes en oportunidades."
            action={
              <Link href="/radar" className={buttonVariants()}>
                Abrir el Radar
              </Link>
            }
            muestra={LO_QUE_HABRA}
          />
        </Recuadro>
      </div>
    );
  }

  return (
    // Mientras llega el periodo nuevo sigue a la vista el anterior, atenuado.
    <div
      aria-busy={isPlaceholderData}
      className="h-full overflow-y-auto aria-busy:[&_dl]:opacity-60 aria-busy:[&_h2]:opacity-60 aria-busy:[&_li]:opacity-60"
    >
      {data.pursuits_identified === 0 ? (
        <div className={cn(MARCO, "space-y-2 px-4 pt-4 pb-7 md:px-7")}>
          <FraseBanda primera={cabeceraResultados(data).primera} />
          <p className="text-tf-lede font-normal">Elige un periodo más largo para ver las anteriores.</p>
        </div>
      ) : (
        <Resultados metrics={data} />
      )}
    </div>
  );
}

function Resultados({ metrics }: { metrics: PursuitMetrics }) {
  const ancho = useMediaQuery("(min-width: 80rem)");
  const [elegida, setElegida] = React.useState<CausaCierre | null>(null);
  const causa = elegida ?? causaDeEntrada(metrics);
  const paneles = React.useRef<HTMLDivElement>(null);
  const embudo = embudoDe(metrics);
  const titular = <Titular metrics={metrics} />;
  return (
    <>
      {ancho ? (
        <EmbudoAncho
          embudo={embudo}
          causa={causa}
          onCausa={(cual) => {
            setElegida(cual);
            // En un portátil el panel de los motivos queda por debajo del pliegue.
            requestAnimationFrame(() => paneles.current?.scrollIntoView?.({ block: "nearest" }));
          }}
        >
          {titular}
        </EmbudoAncho>
      ) : (
        <div className={MARCO}>
          <div className="px-4 pt-4 pb-5 md:px-6">{titular}</div>
          <EmbudoEstrecho embudo={embudo} />
        </div>
      )}
      <div ref={paneles} className="grid gap-4 px-4 py-5 md:grid-cols-2 md:px-6 xl:grid-cols-3">
        <PorQue metrics={metrics} causa={causa} onCausa={setElegida} />
        <ValorPonderado metrics={metrics} />
        <AciertoRadar calidad={metrics.radar_quality} className="md:max-xl:col-span-2" />
      </div>
    </>
  );
}

function Titular({ metrics }: { metrics: PursuitMetrics }) {
  const { primera, segunda, espera } = cabeceraResultados(metrics);
  const decision = duracion(metrics.median_decision_time_hours);
  return (
    <div className="flex flex-col gap-x-9 gap-y-3 xl:flex-row xl:items-start xl:justify-between">
      <FraseBanda primera={primera} segunda={segunda} espera={espera} />
      <CifrasBanda>
        {decision ? (
          <CifraBanda rotulo="en decidir" valor={decision} detalle="Mediana de identificada a Go/No-Go" />
        ) : null}
        {metrics.pursuits_won > 0 ? (
          <CifraBanda
            rotulo="adjudicados"
            valor={formatCompactCurrency(metrics.awarded_amount_eur)}
            detalle="Suma de las ganadas"
          />
        ) : null}
      </CifrasBanda>
    </div>
  );
}
