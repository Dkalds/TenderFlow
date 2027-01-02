"use client";

import * as React from "react";
import { CompetenciaEsperadaBlock } from "@/components/competencia-esperada";
import { Panel, SUPERFICIE_PANEL } from "@/components/console/panel";
import { FichaRequisitos } from "@/components/ficha/ficha-requisitos";
import { SimuladorPuntuacion } from "@/components/pliego/simulador-puntuacion";
import { TarifasPresupuesto } from "@/components/pliego/tarifas-presupuesto";
import { CosteMargenPanel } from "@/components/pursuits/coste-margen";
import { MiBaja } from "@/components/pursuits/mi-baja";
import { Button } from "@/components/ui/button";
import { useLicitacion } from "@/hooks/use-licitacion";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { useUpdatePursuit } from "@/hooks/use-pursuits";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { toast } from "@/lib/toast";
import { cn, formatCurrency } from "@/lib/utils";
import { usePrecio } from "../_hooks/use-precio";
import { SIN_FRENTE } from "../_lib/fases-ficha";
import { fondoDe, fraseDePrecio, nombreDeParada, perfilDeBajas, xDeBaja } from "../_lib/precio";
import { LIENZO, perfilDe } from "../_lib/rio-ficha";
import { AguaPrecio, DibujoPrecio } from "./dibujo-precio";
import { DOS_COLUMNAS, Detalle, Escena, FranjaRio } from "./escena";
import { useFicha } from "./ficha-contexto";
import { FilaPlegable } from "./fila-plegable";
import { TablaPrecios } from "./tabla-precios";

const DEL_MERCADO = ["defensivo", "central", "competitivo"] as const;

/** Por cuánto ir, de qué está hecho ese precio y contra quién se compite. */
export function VistaPrecio() {
  const { pursuit, abrir } = useFicha();
  const { licitacion_id: licitacionId } = pursuit;
  const precio = usePrecio(pursuit);
  const { parada, paradas, elegir, distribucion, presupuesto, competencia } = precio;
  const licitacion = useLicitacion(licitacionId).data as LicitacionDetail | undefined;
  const editable = usePuedeEscribir() && pursuit.outcome === "pending";
  const [habitual, setHabitual] = React.useState(false);
  const actualizar = useUpdatePursuit(pursuit.id, { errorTitle: "No se pudo guardar la oferta prevista" });

  const resumen = precio.costes.data?.resumen;
  const equilibrio = resumen?.baja_equilibrio ?? null;
  const fondo = fondoDe(paradas, distribucion, equilibrio);
  const costeX = equilibrio == null ? null : xDeBaja(equilibrio, fondo);
  // Un coste muy lejos del presupuesto no cabe: el agua llega entonces hasta el mar.
  const coste =
    resumen && costeX != null && costeX < LIENZO.ancho - 60 ? { total: resumen.total_eur, x: costeX } : null;
  const esLaOferta = parada?.origenes.includes("oferta_prevista") ?? false;

  const guardar = () => {
    if (!parada) return;
    // En euros enteros: los céntimos de un percentil serían precisión inventada.
    const offer_price_eur = Math.round(parada.precio_eur);
    actualizar.mutate(
      { offer_price_eur, expected_version: pursuit.version },
      { onSuccess: () => toast.success(`Oferta prevista: ${formatCurrency(offer_price_eur)} sin IVA`) },
    );
  };

  const deMercado = DEL_MERCADO.flatMap((origen) => precio.de(origen) ?? []);
  const acciones =
    deMercado.length > 0 || editable ? (
      <>
        {deMercado.map((una) => (
          <Button
            key={una.clave}
            type="button"
            variant="outline"
            aria-pressed={una === parada}
            onClick={() => elegir(una)}
            className={cn(
              "max-md:h-11 max-md:flex-1 max-md:px-2",
              una === parada && "bg-rail-foreground text-rail hover:bg-rail-foreground hover:text-rail",
            )}
          >
            {nombreDeParada({ ...una, origenes: una.origenes.filter((origen) => origen !== "oferta_prevista") })}
          </Button>
        ))}
        {editable && parada && !esLaOferta ? (
          <Button
            type="button"
            disabled={actualizar.isPending}
            onClick={guardar}
            className="max-md:h-11 max-md:basis-full"
          >
            Guardar {formatCurrency(parada.precio_eur)}
          </Button>
        ) : null}
        {editable ? (
          <Button
            type="button"
            variant={deMercado.length > 0 ? "ghost" : "outline"}
            className="max-md:h-11"
            onClick={() => abrir("oferta")}
          >
            {pursuit.offer_price_eur == null ? "Escribir un importe" : "Cambiar el importe"}
          </Button>
        ) : null}
      </>
    ) : undefined;

  const perfil = perfilDe(perfilDeBajas(distribucion, fondo));
  const agua = <AguaPrecio presupuesto={presupuesto} costeX={coste?.x ?? null} />;
  const frente = coste?.x ?? SIN_FRENTE;
  const dibujo = (
    <DibujoPrecio
      paradas={paradas}
      parada={parada}
      elegir={elegir}
      fondo={fondo}
      presupuesto={presupuesto}
      mediana={distribucion?.p50_discount ?? null}
      coste={coste}
      competencia={competencia}
    />
  );
  const franja =
    paradas.length > 0 || distribucion ? (
      <FranjaRio perfil={perfil} frente={frente} agua={agua}>
        {dibujo}
      </FranjaRio>
    ) : null;

  return (
    <>
      <Escena
        frase={fraseDePrecio({
          parada,
          esLaOferta,
          distribucion,
          hayCoste: resumen != null,
          presupuesto,
          cargando: precio.cargando,
          fallo: precio.fallo,
        })}
        sub={
          distribucion && paradas.length > 1
            ? `Frente a ${distribucion.n} adjudicaciones parecidas. El río es más ancho donde hay más: mueve la boya.`
            : undefined
        }
        acciones={acciones}
        perfil={perfil}
        frente={frente}
        agua={agua}
        dibujo={dibujo}
        rotulado
        tableta={franja}
        estrecho={franja}
      />
      <Detalle>
        <div className={DOS_COLUMNAS}>
          <div className="flex min-w-0 flex-col gap-4">
            <CosteMargenPanel pursuitId={pursuit.id} licitacionId={licitacionId} precio={parada ?? null} />
            <TablaPrecios precio={precio} pursuit={pursuit} />
            {/* Las tarifas y el desglose son del expediente entero: con lote, no son los suyos. */}
            {pursuit.lote_numero == null ? <TarifasPresupuesto licitacionId={licitacionId} /> : null}
            <div className={SUPERFICIE_PANEL}>
              <FilaPlegable titulo="Tu baja frente al mercado" abierta={habitual} onAlternar={setHabitual}>
                <MiBaja organo={pursuit.tender_organo ?? null} />
              </FilaPlegable>
            </div>
          </div>
          <div className="flex min-w-0 flex-col gap-4">
            {/* El mismo GET que tipa /detalle: ver `ficha-flotante.tsx`. */}
            {licitacion ? <FichaRequisitos licitacion={licitacion} variante="completa" bloques={["ganar"]} /> : null}
            <Panel>
              <SimuladorPuntuacion
                licitacionId={licitacionId}
                lote={pursuit.lote_numero}
                parecidos={precio.escenarios.data}
              />
            </Panel>
            <Panel>
              <CompetenciaEsperadaBlock licitacionId={licitacionId} className="pb-0" />
            </Panel>
          </div>
        </div>
      </Detalle>
    </>
  );
}
