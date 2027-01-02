"use client";

import * as React from "react";
import Link from "next/link";
import { EnlaceIr } from "@/components/console/panel";
import { MARCO } from "@/components/layout/marco";
import { Button } from "@/components/ui/button";
import { Pista } from "@/components/ui/pista";
import { cn, formatCompactCurrency, formatNumber } from "@/lib/utils";
import { agruparPorExpediente, FASES, FASES_ABIERTAS, type Fase } from "../../_lib/fases";
import { bloqueoDeFase } from "../../_lib/flujo";
import { ALTO_BANDA, REJILLA_FASES } from "../tablero-esqueleto";
import type { DatosEnJuego } from "../tablero-view";
import { FaseSola } from "./fase-sola";
import { RioDibujo } from "./rio-dibujo";
import { TarjetaOportunidad } from "./tarjeta-oportunidad";
import { Cifras, Titular } from "./titular";

/** Desde `xl`: el río en la banda de arriba y las tarjetas debajo, cada una en la columna de su fase. */
export function EnJuegoAncho({ datos, children }: { datos: DatosEnJuego; children?: React.ReactNode }) {
  const { enJuego, metrics, plazo, porFase, filtrando, foco, irAFase, tablero, etiquetasPorId } = datos;
  // Lo que lleva cada tarjeta a su columna nueva llega aparte: hasta que se pulsa no hace falta.
  const [viaje, setViaje] = React.useState<React.RefCallback<HTMLElement>>();
  React.useEffect(() => {
    import("@/lib/movimiento").then(
      (modulo) => setViaje(() => modulo.tarjetaQueViaja),
      () => undefined,
    );
  }, []);

  return (
    <div className="flex min-h-full flex-col">
      <div className={cn(MARCO, ALTO_BANDA, "relative flex-none overflow-hidden")}>
        <RioDibujo
          importes={[
            ...(enJuego?.fases.map((fase) => fase.importe) ?? [0, 0, 0, 0, 0]),
            metrics?.awarded_amount_eur ?? 0,
          ]}
          espera={Boolean(enJuego?.esperan)}
          boyas={FASES_ABIERTAS.map(({ key }) => (porFase.get(key) ?? []).map(datos.boyaDe))}
          onElegir={datos.irATarjeta}
        />
        {/* Sin eventos de puntero en el hueco: debajo están las boyas. */}
        <div className="pointer-events-none relative flex justify-between gap-6 px-7 pt-3.5 [&>*]:pointer-events-auto">
          <Titular enJuego={enJuego} plazo={plazo} onDecidir={datos.decidir} onReintentar={datos.recargarCifras} />
          {enJuego && metrics ? <Cifras enJuego={enJuego} metrics={metrics} className="flex-none" /> : null}
        </div>
        <div className={cn(REJILLA_FASES, "absolute inset-x-0 bottom-2")}>
          <div role="group" aria-label="Fase" className="contents">
            {FASES_ABIERTAS.map((fase, i) => (
              <BotonFase
                key={fase.key}
                fase={fase}
                n={filtrando ? (porFase.get(fase.key)?.length ?? 0) : enJuego?.fases[i].n}
                detalle={
                  !enJuego
                    ? null
                    : filtrando
                      ? `de ${formatNumber(enJuego.fases[i].n)}`
                      : enJuego.fases[i].importe
                        ? formatCompactCurrency(enJuego.fases[i].importe)
                        : null
                }
                espera={fase.key === "go_no_go" && Boolean(enJuego?.esperan)}
                elegida={foco === fase.key}
                onElegir={() => irAFase(foco === fase.key ? null : fase.key)}
              />
            ))}
          </div>
          <Link
            href="/oportunidades?vista=cartera"
            className="hover:bg-foreground/10 flex min-h-13 items-center gap-3 rounded-md px-2.5 transition-colors"
          >
            <Cuenta n={enJuego?.ganadas} titulo="Ganadas" detalle={dinero(metrics?.awarded_amount_eur)} />
          </Link>
        </div>
      </div>

      {datos.aviso}
      {children ??
        (foco ? (
          <FaseSola datos={datos} fase={FASES.find(({ key }) => key === foco)!} />
        ) : (
          <div className={cn(REJILLA_FASES, "flex-1 pt-3.5 pb-7")}>
            {FASES_ABIERTAS.map((fase) => (
              <Columna key={fase.key} fase={fase} datos={datos}>
                {agruparPorExpediente(porFase.get(fase.key) ?? []).map((grupo) => {
                  const tarjetas = grupo.items.map((pursuit) => (
                    <TarjetaOportunidad
                      key={pursuit.id}
                      ref={viaje}
                      pursuit={pursuit}
                      etiquetas={etiquetasPorId[String(pursuit.id)]}
                      tablero={tablero}
                      arrastrable
                    />
                  ));
                  if (tarjetas.length === 1) return tarjetas;
                  return (
                    <section
                      key={grupo.licitacionId}
                      aria-label={grupo.titulo}
                      className="border-input flex flex-col gap-2 rounded-xl border border-dashed p-1.5"
                    >
                      {/* Cada tarjeta enseña su lote: el título del expediente va aquí, una vez. */}
                      <p className="text-tf-micro text-muted-foreground line-clamp-2 px-1.5 pt-1">
                        {tarjetas.length} de «{grupo.titulo}»
                      </p>
                      {tarjetas}
                    </section>
                  );
                })}
              </Columna>
            ))}
            <Columna fase={FASES.at(-1)!} datos={datos}>
              <Cerradas datos={datos} />
            </Columna>
          </div>
        ))}
    </div>
  );
}

const dinero = (importe: number | null | undefined) => (importe ? formatCompactCurrency(importe) : null);

function Cuenta({
  n,
  titulo,
  detalle,
  espera = false,
}: {
  /** Sin las métricas no se sabe: un 0 lo afirmaría. */
  n: number | undefined;
  titulo: string;
  detalle: string | null;
  espera?: boolean;
}) {
  return (
    <>
      {n == null ? null : (
        <span className={cn("tf-tnum font-display text-tf-hero font-semibold", espera && "text-sol")}>
          {formatNumber(n)}
        </span>
      )}{" "}
      <span className="min-w-0 text-left leading-tight">
        <span className="text-tf-body block truncate font-semibold">{titulo}</span>{" "}
        {detalle ? <span className="tf-tnum text-tf-meta block truncate">{detalle}</span> : null}
      </span>
    </>
  );
}

/** La cabecera de su columna y, pulsada, la forma de ver solo esa fase. */
function BotonFase({
  fase,
  n,
  detalle,
  espera,
  elegida,
  onElegir,
}: {
  fase: Fase;
  n: number | undefined;
  detalle: string | null;
  espera: boolean;
  elegida: boolean;
  onElegir: () => void;
}) {
  return (
    <Pista contenido={fase.descripcion}>
      <button
        type="button"
        id={`boton-${fase.key}`}
        aria-pressed={elegida}
        onClick={onElegir}
        className={cn(
          "flex min-h-13 min-w-0 cursor-pointer items-center gap-3 rounded-md px-2.5 transition-colors",
          elegida ? "bg-foreground/15" : "hover:bg-foreground/10",
        )}
      >
        <Cuenta n={n} titulo={fase.titulo} detalle={detalle} espera={espera} />
      </button>
    </Pista>
  );
}

/**
 * Una columna: su zona de soltado y sus tarjetas. La cabecera es el botón de la
 * fase, arriba en la banda.
 *
 * Una fase que el flujo no deja pisar no llama a `preventDefault`, y el
 * navegador enseña el cursor de «aquí no» en vez de dejar soltar para que luego
 * el backend lo rechace.
 */
function Columna({ fase, datos, children }: { fase: Fase; datos: DatosEnJuego; children: React.ReactNode }) {
  const { tablero, arrastrada, porFase } = datos;
  const acepta = arrastrada == null || bloqueoDeFase(arrastrada, fase.key) === null;
  const activa = tablero.columnaActiva === fase.key;
  const vacia = fase.key !== "cerrada" && !porFase.get(fase.key)?.length;
  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- zona de soltado: arrastrar es un atajo de puntero sobre lo que el teclado tiene entero en los botones y el menú de cada tarjeta
    <section
      aria-label={fase.titulo}
      onDragOver={(event) => {
        if (!acepta) return;
        event.preventDefault();
        tablero.sobrevolar(fase.key);
      }}
      onDragLeave={(event) => {
        // `dragleave` también salta al pasar de la zona a una tarjeta suya: eso
        // no es salir, y apagarla y volver a encenderla la haría parpadear.
        const destino = event.relatedTarget;
        if (destino instanceof Node && event.currentTarget.contains(destino)) return;
        tablero.salirDe(fase.key);
      }}
      onDrop={(event) => {
        event.preventDefault();
        if (acepta && arrastrada) tablero.moverA(arrastrada, fase.key);
      }}
      className={cn(
        "flex min-w-0 flex-col gap-2 rounded-xl transition-[background-color,opacity]",
        activa && "bg-primary-selected ring-primary-line-strong ring-1",
        !acepta && "opacity-55",
      )}
    >
      {vacia ? <p className="text-tf-meta text-muted-foreground px-2.5 py-3">{datos.vacioDe(fase)}</p> : children}
    </section>
  );
}

function Cerradas({ datos }: { datos: DatosEnJuego }) {
  const { enJuego, irAFase } = datos;
  return (
    <div className="flex flex-col items-start gap-2 px-2.5 pt-3">
      {enJuego ? (
        <>
          <CuentaCerradas n={enJuego.perdidas} una="perdida" varias="perdidas" />
          <CuentaCerradas n={enJuego.retiradas} una="retirada" varias="retiradas" />
        </>
      ) : null}
      <Button
        type="button"
        id="boton-cerrada"
        variant="link"
        size="sm"
        className="diana-tactil px-0"
        onClick={() => {
          irAFase("cerrada");
          // Este botón desaparece con las columnas: el foco sigue a lo que se abre.
          requestAnimationFrame(() => document.getElementById("fase-cerrada")?.focus());
        }}
      >
        Ver cerradas
      </Button>
      <EnlaceIr href="/oportunidades?vista=rendimiento">Por qué</EnlaceIr>
    </div>
  );
}

function CuentaCerradas({ n, una, varias }: { n: number; una: string; varias: string }) {
  return (
    <p className="text-tf-meta text-muted-foreground">
      <span className="tf-tnum text-tf-lede text-foreground mr-1.5">{formatNumber(n)}</span>
      {n === 1 ? una : varias}
    </p>
  );
}
