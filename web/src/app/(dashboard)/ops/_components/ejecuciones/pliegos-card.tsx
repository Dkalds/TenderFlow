"use client";

/**
 * Pliegos de lo que está en plazo: en qué paso se queda cada expediente, por qué
 * fallan las fichas y qué se hizo cada día.
 *
 * Solo cuenta lo que hoy admite ofertas: sobre todo el archivo, un día en el que no
 * sale ninguna ficha no se nota. Los que tienen el texto leído y no la ficha se
 * listan por fecha de cierre y se pueden adelantar a la tanda diaria.
 */

import { useState } from "react";

import {
  Panel,
  PanelEmpty,
  PanelError,
  PanelTitle,
  SectionTitle,
  StatCell,
  StatStrip,
} from "@/components/console/panel";
import { TablaDensa } from "@/components/console/tabla-densa";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, formatDateTime, formatFechaExpediente, formatNumber, formatPercent } from "@/lib/utils";
import { useLeerPliego, usePliegos, type PliegosResumen } from "../../_hooks/use-pliegos";
import { AvisoRecorte, BotonesDecision } from "../cola";

type Origen = PliegosResumen["motivos"][number]["origen"];

const ORIGENES: ReadonlyArray<{ origen: Origen; titulo: string }> = [
  { origen: "documento", titulo: "Por los documentos" },
  { origen: "proveedor", titulo: "Por el proveedor de IA" },
  { origen: "otro", titulo: "Por otra causa" },
];

const CELDA = "px-3 py-2.5 align-top";

function Embudo({ embudo }: { embudo: PliegosResumen["embudo"] }) {
  const total = embudo.en_plazo;
  const parte = (n: number) => `${formatPercent((100 * n) / total, 0)} de lo que está en plazo`;
  return (
    <StatStrip columns={5} sinMarco>
      <StatCell label="En plazo" value={formatNumber(total)} hint="Admiten ofertas hoy, sin duplicados" />
      <StatCell
        label="Con documentos"
        value={formatNumber(embudo.con_documentos)}
        hint={parte(embudo.con_documentos)}
      />
      <StatCell label="Con texto leído" value={formatNumber(embudo.con_texto)} hint={parte(embudo.con_texto)} />
      <StatCell label="Con ficha" value={formatNumber(embudo.con_ficha)} hint={parte(embudo.con_ficha)} />
      <StatCell
        label="Ficha fallida"
        value={formatNumber(embudo.ficha_fallida)}
        hint="El último intento no dio ficha"
        tono={embudo.ficha_fallida > 0 ? "destructive" : undefined}
      />
    </StatStrip>
  );
}

function Motivos({ motivos }: { motivos: PliegosResumen["motivos"] }) {
  return (
    <section>
      <SectionTitle as="h3">Por qué fallan las fichas</SectionTitle>
      {motivos.length === 0 ? (
        <PanelEmpty size="linea" title="Ninguna ficha de lo que está en plazo ha fallado" />
      ) : (
        <div className="grid gap-x-8 gap-y-4 md:grid-cols-2">
          {ORIGENES.map(({ origen, titulo }) => {
            const suyos = motivos.filter((m) => m.origen === origen);
            if (suyos.length === 0) return null;
            return (
              <div key={origen}>
                <h4 id={`motivos-${origen}`} className="text-tf-meta mb-1 font-medium">
                  {titulo}
                </h4>
                <ul aria-labelledby={`motivos-${origen}`} className="text-tf-body space-y-1">
                  {suyos.map((m) => (
                    <li key={m.motivo} className="flex items-baseline justify-between gap-4">
                      <span>{m.motivo}</span>
                      <span className="tf-tnum font-medium">{formatNumber(m.n)}</span>
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

function SinFicha({ resumen }: { resumen: PliegosResumen }) {
  // Una sola confirmación armada en toda la lista.
  const [armada, setArmada] = useState<string | null>(null);
  const [pedidos, setPedidos] = useState<readonly string[]>([]);
  const leer = useLeerPliego();
  const filas = resumen.sin_ficha;

  return (
    <section>
      <SectionTitle as="h3">Con texto y todavía sin ficha</SectionTitle>
      {filas.length === 0 ? (
        <PanelEmpty size="linea" title="Todo lo que tiene texto leído tiene ya su ficha" />
      ) : (
        <>
          <p className="text-tf-meta text-muted-foreground mb-3 max-w-prose">
            Los que antes cierran, primero. Se leen solos, por tandas diarias, salvo los que fallaron tres veces o por
            sus documentos: esos esperan a que cambie algún documento o a que los pidas tú. Cada lectura tarda unos
            minutos y gasta unos 0,03 $ de tu cupo diario de IA.
          </p>
          <ul
            aria-label="Expedientes en plazo con texto y sin ficha"
            className="divide-divider border-divider divide-y rounded-md border"
          >
            {filas.map((fila) => (
              <li key={fila.id_externo} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 p-3">
                <div className="min-w-0 flex-1 basis-72">
                  <EnlaceFicha
                    idExterno={fila.id_externo}
                    className="text-tf-body decoration-divider hover:text-foreground font-medium underline underline-offset-4"
                  >
                    {fila.titulo ?? fila.id_externo}
                  </EnlaceFicha>
                  <p className="text-tf-meta text-muted-foreground">
                    Cierra el {formatFechaExpediente(fila.fecha_limite)} · {fila.motivo ?? "Aún no se ha intentado"}
                    {fila.intentos > 0 &&
                      ` · ${formatNumber(fila.intentos)} ${fila.intentos === 1 ? "intento" : "intentos"}`}
                  </p>
                </div>
                {pedidos.includes(fila.id_externo) ? (
                  <p role="status" className="text-tf-meta text-muted-foreground">
                    En cola
                  </p>
                ) : (
                  <BotonesDecision
                    opciones={[
                      {
                        aceptar: true,
                        pedir: fila.intentos > 0 ? "Volver a leer" : "Leer ahora",
                        confirmar: "Sí, leer",
                      },
                    ]}
                    sujeto={fila.titulo ?? fila.id_externo}
                    armada={armada === fila.id_externo ? true : null}
                    ocupado={leer.isPending}
                    onArmar={(aceptar) => setArmada(aceptar === null ? null : fila.id_externo)}
                    onConfirmar={() =>
                      leer.mutate(fila.id_externo, {
                        onSuccess: () => setPedidos((antes) => [...antes, fila.id_externo]),
                        onSettled: () => setArmada(null),
                      })
                    }
                  />
                )}
              </li>
            ))}
          </ul>
          <AvisoRecorte
            mostrados={filas.length}
            total={resumen.sin_ficha_total}
            nota="Al salir la ficha de estos, entran los siguientes."
          />
        </>
      )}
    </section>
  );
}

function Dias({ dias }: { dias: PliegosResumen["dias"] }) {
  return (
    <section>
      <SectionTitle as="h3">Fichas por día</SectionTitle>
      <TablaDensa
        rotulo="Fichas hechas y fallidas de los últimos días, por modelo"
        columnas={["Día", "Modelo", "Hechas", "Fallidas"]}
        derecha={["Hechas", "Fallidas"]}
        className="min-w-[520px]"
      >
        {dias.map((d) => (
          <tr key={`${d.dia} ${d.modelo}`} className="border-divider border-b last:border-0">
            <td className={cn(CELDA, "tf-tnum whitespace-nowrap")}>{formatFechaExpediente(d.dia)}</td>
            {d.hechas + d.fallidas === 0 ? (
              <td colSpan={3} className={cn(CELDA, "text-muted-foreground")}>
                Ninguna ficha es de este día
              </td>
            ) : (
              <>
                <td className={cn(CELDA, "text-tf-meta text-muted-foreground font-mono break-all")}>
                  {d.modelo ?? "Sin modelo anotado"}
                </td>
                <td className={cn(CELDA, "tf-tnum text-right")}>{formatNumber(d.hechas)}</td>
                <td className={cn(CELDA, "tf-tnum text-right", d.fallidas > 0 && "text-destructive font-medium")}>
                  {formatNumber(d.fallidas)}
                </td>
              </>
            )}
          </tr>
        ))}
      </TablaDensa>
      <p className="text-tf-meta text-muted-foreground mt-3 max-w-prose">
        De cada expediente solo se guarda su última lectura: al releerlo, deja de contar en su día anterior. Entran
        también las fichas de lo que ya venció y las que pide alguien desde la app.
      </p>
    </section>
  );
}

export function PliegosCard() {
  const { data, isLoading, error, refetch } = usePliegos();

  return (
    <Panel>
      <PanelTitle
        as="h2"
        title="Pliegos de lo que está en plazo"
        hint={data ? `Medido el ${formatDateTime(data.generado_at)}` : undefined}
      />
      {error ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar los pliegos"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : isLoading || !data ? (
        <Skeleton className="h-[420px] w-full" />
      ) : (
        <div className="space-y-6">
          {data.embudo.en_plazo === 0 ? (
            <PanelEmpty
              size="linea"
              title="Nada admite ofertas ahora mismo"
              hint="Si las fuentes están al día, es raro: mira la frescura en Datos."
            />
          ) : (
            <>
              <Embudo embudo={data.embudo} />
              <Motivos motivos={data.motivos} />
              <SinFicha resumen={data} />
            </>
          )}
          <Dias dias={data.dias} />
        </div>
      )}
    </Panel>
  );
}
