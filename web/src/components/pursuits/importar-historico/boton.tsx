"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { Upload } from "lucide-react";
import { Button, type ButtonProps } from "@/components/ui/button";
import { Pista } from "@/components/ui/pista";
import { usePuedeEscribir } from "@/hooks/use-organization";

const ROTULO = "Importar histórico";

// Solo se monta al pulsar: un `dynamic` que se renderiza siempre carga igual.
const Dialogo = dynamic(() => import("./dialogo").then((modulo) => modulo.DialogoImportarHistorico), { ssr: false });

/** Abre la importación del histórico de ofertas. Quien no puede crear oportunidades no lo ve. */
export function BotonImportarHistorico({
  soloIcono = false,
  ...props
}: { soloIcono?: boolean } & Pick<ButtonProps, "className" | "size">) {
  const puede = usePuedeEscribir();
  const [abierto, setAbierto] = React.useState(false);
  if (!puede) return null;
  const abrir = () => setAbierto(true);
  return (
    <>
      {soloIcono ? (
        <Pista contenido={ROTULO}>
          <Button type="button" variant="outline" size="icon-sm" aria-label={ROTULO} onClick={abrir} {...props}>
            <Upload aria-hidden="true" />
          </Button>
        </Pista>
      ) : (
        <Button type="button" variant="outline" onClick={abrir} {...props}>
          {ROTULO}
        </Button>
      )}
      {abierto ? <Dialogo onCerrar={() => setAbierto(false)} /> : null}
    </>
  );
}
