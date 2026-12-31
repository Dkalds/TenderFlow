"use client";

import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { GuionOfertaPanel } from "@/components/pliego/guion-oferta";
import { AdjuntosPanel } from "@/components/pursuits/adjuntos-panel";
import { KitPresentacionPanel } from "@/components/pursuits/kit-presentacion";
import { cn } from "@/lib/utils";
import { perfilDe } from "../_lib/rio-ficha";
import { Detalle, Escena } from "./escena";
import { useFicha } from "./ficha-contexto";
import { RevisionOferta } from "./revision-oferta";

const CAUCE = perfilDe(() => 30);

/** Qué hay que presentar y qué falta para poder hacerlo. */
export function VistaOferta() {
  const { pursuit, abiertas, alternar } = useFicha();
  return (
    <>
      <Escena frase={{ primera: "Lo que hay que presentar.", segunda: null, espera: false }} perfil={CAUCE} />
      <Detalle>
        <KitPresentacionPanel pursuitId={pursuit.id} organizationId={pursuit.organization_id} />
        <div id="ficha-entrega" tabIndex={-1} className={cn(SUPERFICIE_PANEL, "outline-none")}>
          <RevisionOferta
            pursuit={pursuit}
            abierta={abiertas.entrega}
            onAlternar={(abierta) => alternar("entrega", abierta)}
          />
        </div>
        <AdjuntosPanel pursuitId={pursuit.id} />
        <GuionOfertaPanel licitacionId={pursuit.licitacion_id} className={cn(SUPERFICIE_PANEL, "px-4 py-4 md:px-5")} />
      </Detalle>
    </>
  );
}
