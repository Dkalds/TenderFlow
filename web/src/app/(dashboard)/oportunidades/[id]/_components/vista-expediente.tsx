"use client";

import { ExpedientePanel } from "@/components/pursuits/expediente-panel";
import { perfilDe } from "../_lib/rio-ficha";
import { Detalle, Escena } from "./escena";
import { useFicha } from "./ficha-contexto";

const CAUCE = perfilDe(() => 30);

/** Lo que se publicó y cuánto dura el contrato. */
export function VistaExpediente() {
  const { pursuit } = useFicha();
  return (
    <>
      <Escena frase={{ primera: "El contrato.", segunda: null, espera: false }} perfil={CAUCE} />
      <Detalle>
        <ExpedientePanel licitacionId={pursuit.licitacion_id} />
      </Detalle>
    </>
  );
}
