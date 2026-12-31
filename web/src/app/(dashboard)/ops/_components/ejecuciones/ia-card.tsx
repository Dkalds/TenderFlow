"use client";

/**
 * La IA: cuánto se ha gastado de cada tope, quién la usa hoy, qué modelo hace cada
 * tarea automática y el botón que la apaga para todos. Apagarla es la bandera
 * `ia_apagada`, la misma que sale en Feature flags.
 */

import { useEffect, useRef, useState } from "react";
import { BarraPct } from "@/components/console/dibujos";
import { Aviso, Panel, PanelError, PanelTitle, SectionTitle, StatCell, StatStrip } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDate, formatNumber, formatPercent } from "@/lib/utils";
import { useGuardarFeatureFlags } from "../../_hooks/use-feature-flags";
import { useIa, type GastoDeCuenta, type GastoDeVentana, type ModeloDeTarea } from "../../_hooks/use-ia";

const CAMBIO = {
  apagar: {
    boton: "Apagar la IA",
    titulo: "¿Apagar la IA para todos?",
    texto:
      "Dejan de funcionar el asistente, los resúmenes y los guiones de oferta; no se leen pliegos ni actas nuevos ni se etiquetan tecnologías, y el Investigador busca solo por palabras. Lo ya leído se sigue viendo. Tarda hasta un minuto en notarse.",
    si: "Sí, apagar",
  },
  encender: {
    boton: "Volver a encender",
    titulo: "¿Volver a encender la IA?",
    texto:
      "Vuelven el asistente, los resúmenes, los guiones y la lectura de pliegos, con los mismos topes de gasto. Tarda hasta un minuto en notarse.",
    si: "Sí, encender",
  },
} as const;

const TAREA: Record<ModeloDeTarea["tarea"], string> = {
  etiquetado: "Etiquetado de tecnologías",
  fichas: "Fichas de pliegos",
};

const usd = (valor: number) => `${formatNumber(valor, "es-ES", { decimales: 2 })} US$`;

function Gasto({
  label,
  gasto: { gastado_usd, tope_usd, pct },
  alAgotarse,
}: {
  label: string;
  gasto: GastoDeVentana;
  alAgotarse: string;
}) {
  const tope = tope_usd == null ? "Sin tope" : `Tope de ${usd(tope_usd)}`;
  if (gastado_usd == null) {
    return <StatCell label={label} value="Sin dato" hint={`No se pudo leer el contador de gasto. ${tope}.`} />;
  }
  if (pct == null) return <StatCell label={label} value={usd(gastado_usd)} hint={tope} />;
  const tono = pct >= 100 ? "destructive" : pct >= 80 ? "warning" : undefined;
  return (
    <StatCell
      label={label}
      value={usd(gastado_usd)}
      tono={tono}
      grafico={<BarraPct pct={pct} color={tono && `hsl(var(--${tono}))`} />}
      hint={`${tope}: ${formatNumber(pct)} % gastado${pct >= 100 ? `. ${alAgotarse}` : ""}`}
    />
  );
}

function QuienMas({ titulo, cuentas, vacio }: { titulo: string; cuentas?: GastoDeCuenta[] | null; vacio: string }) {
  return (
    <div className="min-w-0">
      <SectionTitle as="h3">{titulo}</SectionTitle>
      {cuentas?.length ? (
        <ul className="divide-divider divide-y">
          {cuentas.map((cuenta) => (
            <li key={cuenta.id} className="flex items-baseline justify-between gap-3 py-1.5">
              <span className="min-w-0 break-words">{cuenta.nombre}</span>
              <span className="tf-tnum flex-none">{usd(cuenta.gastado_usd)}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-tf-meta text-muted-foreground">{cuentas ? vacio : "Sin dato."}</p>
      )}
    </div>
  );
}

function notaDeModelo(modelo: ModeloDeTarea): string {
  if (modelo.examinados === 0) return "Aún no ha corrido el examen de modelos: se usa el configurado.";
  if (!modelo.aprobado) {
    return `Ninguno de los modelos examinados (${formatNumber(modelo.examinados)}) aprueba: se usa el configurado.`;
  }
  return [
    modelo.medida != null && `Acierta el ${formatPercent(100 * modelo.medida)}`,
    modelo.evaluado_at && `examinado el ${formatDate(modelo.evaluado_at)}`,
    modelo.titular_desde && `elegido el ${formatDate(modelo.titular_desde)}`,
  ]
    .filter(Boolean)
    .join(" · ");
}

export function IaCard() {
  const { data: ia, isLoading, error, refetch } = useIa();
  const [pedido, setPedido] = useState<keyof typeof CAMBIO | null>(null);
  const cancelar = useRef<HTMLButtonElement>(null);
  // El botón que se pulsó ya no está: el foco pasa a la salida segura.
  useEffect(() => {
    if (pedido) cancelar.current?.focus();
  }, [pedido]);
  const guardar = useGuardarFeatureFlags();
  const corta = ia?.modo === "corta";

  return (
    <Panel id="ia">
      <PanelTitle
        as="h2"
        title="Inteligencia artificial"
        hint={ia && (corta ? "Al llegar a un tope, se corta" : "Al llegar a un tope solo se avisa: no se corta")}
        actions={
          ia &&
          !pedido && (
            <Button size="sm" variant="outline" onClick={() => setPedido(ia.apagada ? "encender" : "apagar")}>
              {CAMBIO[ia.apagada ? "encender" : "apagar"].boton}
            </Button>
          )
        }
      />
      {error && (
        <PanelError
          variant="inline"
          title={ia ? "No se pudo actualizar: lo que ves puede ser antiguo" : "No se pudo cargar el gasto de la IA"}
          error={error}
          onRetry={() => void refetch()}
        />
      )}
      {isLoading && <Skeleton className="h-48 w-full" />}
      {ia && (
        <div className="space-y-5">
          {pedido ? (
            <Aviso
              tone={pedido === "apagar" ? "danger" : "warning"}
              title={CAMBIO[pedido].titulo}
              action={
                <div className="flex flex-wrap gap-1.5">
                  <Button
                    size="sm"
                    variant={pedido === "apagar" ? "destructive" : "default"}
                    disabled={guardar.isPending}
                    onClick={() =>
                      guardar.mutate([{ flag: "ia_apagada", enabled: pedido === "apagar", rollout_pct: 100 }], {
                        onSuccess: () => setPedido(null),
                      })
                    }
                  >
                    {CAMBIO[pedido].si}
                  </Button>
                  <Button
                    ref={cancelar}
                    size="sm"
                    variant="ghost"
                    disabled={guardar.isPending}
                    onClick={() => setPedido(null)}
                  >
                    Cancelar
                  </Button>
                </div>
              }
            >
              {CAMBIO[pedido].texto}
            </Aviso>
          ) : (
            ia.apagada && (
              <Aviso tone="warning" title="La IA está apagada para todos">
                Quien la pide lee que la apagó el administrador. Los trabajos automáticos que la usan se saltan y siguen
                donde estaban cuando se enciende.
              </Aviso>
            )
          )}

          <div>
            <StatStrip columns={2} sinMarco className="border-divider border-y">
              <Gasto
                label="Gastado hoy"
                gasto={ia.hoy}
                alAgotarse={corta ? "Cortada hasta mañana" : "Sigue funcionando"}
              />
              <Gasto
                label="Gastado este mes"
                gasto={ia.mes}
                alAgotarse={corta ? "Cortada hasta el mes que viene" : "Sigue funcionando"}
              />
            </StatStrip>
            <p className="text-tf-meta text-muted-foreground mt-3 max-w-prose">
              Es un importe de referencia para limitar el uso: NVIDIA no lo factura. El etiquetado y el consenso que
              corren con cada carga de datos ni suman aquí ni se cortan con el tope: solo se paran apagando la IA. El
              día y el mes empiezan a medianoche UTC.
            </p>
          </div>

          <div className="grid gap-x-8 gap-y-5 md:grid-cols-2">
            <QuienMas
              titulo="Organizaciones que más gastan hoy"
              cuentas={ia.organizaciones}
              vacio="Ninguna organización ha gastado hoy. Lo de las organizaciones personales sale en personas."
            />
            <QuienMas
              titulo="Personas que más gastan hoy"
              cuentas={ia.usuarios}
              vacio="Ninguna persona ha gastado hoy."
            />
            {ia.trabajos_automaticos_hoy_usd != null && (
              <p className="md:col-span-2">
                Trabajos automáticos: <span className="tf-tnum">{usd(ia.trabajos_automaticos_hoy_usd)}</span>. Es lo de
                hoy que no es de ninguna organización ni persona, como leer pliegos de noche o examinar modelos.
              </p>
            )}
          </div>

          <div>
            <SectionTitle as="h3">Modelo de cada tarea automática</SectionTitle>
            <ul className="divide-divider divide-y">
              {ia.modelos.map((modelo) => (
                <li key={modelo.tarea} className="py-2 first:pt-0 last:pb-0">
                  <div className="flex flex-wrap items-baseline gap-x-2">
                    <span>{TAREA[modelo.tarea]}</span>
                    <span className="text-tf-meta font-mono break-words">{modelo.modelo}</span>
                  </div>
                  <p className="text-tf-meta text-muted-foreground">{notaDeModelo(modelo)}</p>
                  {modelo.degradado && (
                    <p className="text-tf-meta text-warning">Acierta bastante menos que el mejor que tuvo la tarea.</p>
                  )}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </Panel>
  );
}
