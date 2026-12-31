"use client";

import { CompetenciaEsperadaBlock } from "@/components/competencia-esperada";
import { Panel } from "@/components/console/panel";
import { SimuladorPuntuacion } from "@/components/pliego/simulador-puntuacion";
import { CosteMargenPanel } from "@/components/pursuits/coste-margen";
import { MiBajaPanel } from "@/components/pursuits/mi-baja";
import { PriceScenariosPanel } from "@/components/pursuits/price-scenarios";
import { useUpdatePursuit } from "@/hooks/use-pursuits";
import { toast } from "@/lib/toast";
import { formatCurrency } from "@/lib/utils";
import { perfilDe } from "../_lib/rio-ficha";
import { Detalle, Escena } from "./escena";
import { useFicha } from "./ficha-contexto";

const CAUCE = perfilDe(() => 30);

/** Por cuánto ir, qué se gana a ese precio y contra quién. */
export function VistaPrecio() {
  const { pursuit } = useFicha();
  const actualizar = useUpdatePursuit(pursuit.id, { errorTitle: "No se pudo guardar la oferta prevista" });
  const usar = (precio: number) =>
    actualizar.mutate(
      { offer_price_eur: precio, expected_version: pursuit.version },
      { onSuccess: () => toast.success(`Oferta prevista: ${formatCurrency(precio)} sin IVA`) },
    );
  return (
    <>
      <Escena frase={{ primera: "Por cuánto ir.", segunda: null, espera: false }} perfil={CAUCE} />
      <Detalle>
        {/* Primero contra cuántos y contra quién: es con lo que se lee el precio. */}
        <Panel>
          <CompetenciaEsperadaBlock licitacionId={pursuit.licitacion_id} className="pb-0" />
        </Panel>
        <PriceScenariosPanel
          licitacionId={pursuit.licitacion_id}
          loteId={pursuit.lote_id ?? null}
          loteNumero={pursuit.lote_numero ?? null}
          ofertaPrevista={pursuit.offer_price_eur ?? null}
          onUsarPrecio={usar}
          usando={actualizar.isPending}
        />
        <CosteMargenPanel pursuitId={pursuit.id} licitacionId={pursuit.licitacion_id} />
        <MiBajaPanel organo={pursuit.tender_organo ?? null} />
        <Panel>
          <SimuladorPuntuacion licitacionId={pursuit.licitacion_id} />
        </Panel>
      </Detalle>
    </>
  );
}
