"use client";

import dynamic from "next/dynamic";
import { PanelLoading } from "@/components/console/panel";
import { EtiquetaChips } from "@/components/etiquetas/etiqueta-chips";
import { EtiquetasEditorDiferido } from "@/components/etiquetas/etiquetas-diferidas";
import { useEtiquetasDe } from "@/hooks/use-etiquetas";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { usePursuitChecklist } from "@/hooks/use-pursuit-checklist";
import { resumenKit, usePursuitKit } from "@/hooks/use-pursuit-kit";
import type { Pursuit } from "@/hooks/use-pursuits";
import { frenteDe } from "../_lib/fases-ficha";
import { fraseDeFase } from "../_lib/frase-fase";
import { perfilDe } from "../_lib/rio-ficha";
import { BotonesFase } from "./botones-fase";
import { DibujoFases, Dique, FasesEnFila, FasesEnVertical } from "./dibujo-fases";
import { DOS_COLUMNAS, Detalle, Escena } from "./escena";
import { useFicha } from "./ficha-contexto";
import { LoSiguiente } from "./lo-siguiente";
import { ParaDecidir } from "./para-decidir";

// El acta y el visor del pliego añaden unos 20 KB: solo si hubo adjudicación.
const AdjudicacionDetectada = dynamic(
  () => import("@/components/pursuits/adjudicacion-detectada").then((modulo) => modulo.AdjudicacionDetectada),
  { loading: () => <PanelLoading height={140} /> },
);

const RecursoAdjudicacion = dynamic(
  () => import("@/components/pursuits/recurso-adjudicacion").then((modulo) => modulo.RecursoAdjudicacion),
  { loading: () => <PanelLoading height={260} /> },
);

/** Aquí el río no mide nada: es el camino. */
const CAMINO = perfilDe(() => 36);

function Etiquetas({ pursuit }: { pursuit: Pursuit }) {
  const objetoId = String(pursuit.id);
  const puedeEscribir = usePuedeEscribir();
  const aplicadas = useEtiquetasDe("oportunidad", [objetoId]).data?.[objetoId];
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <span className="text-tf-meta text-rail-muted font-mono break-all">{pursuit.licitacion_id}</span>
      <EtiquetaChips etiquetas={aplicadas} />
      {puedeEscribir && (
        // El margen descuenta el relleno del botón: si baja de línea, queda a ras.
        <span className="-mx-2.5">
          <EtiquetasEditorDiferido
            objetoTipo="oportunidad"
            objetoId={objetoId}
            aplicadas={aplicadas}
            descripcion="esta oportunidad"
          />
        </span>
      )}
    </div>
  );
}

/** Dónde está la oportunidad, qué toca y con qué se decide. */
export function VistaResumen() {
  const { pursuit } = useFicha();
  const contraste = usePursuitChecklist(pursuit.id).data;
  const kit = usePursuitKit(pursuit.id).data;
  // Con el Go/No-Go delante, lo primero son los criterios; antes y después, lo que hay que hacer.
  const decidiendo = pursuit.status === "go_no_go" && pursuit.decision === "pending";
  const bloques = [
    <div key="siguiente" className="min-w-0 xl:col-start-2 xl:row-start-1">
      <LoSiguiente />
    </div>,
    <div key="decidir" className="min-w-0 xl:col-start-1 xl:row-start-1">
      <ParaDecidir />
    </div>,
  ];

  return (
    <>
      <Escena
        frase={fraseDeFase(pursuit, { contraste, kit: kit && resumenKit(kit) })}
        sub={<Etiquetas pursuit={pursuit} />}
        acciones={<BotonesFase />}
        perfil={CAMINO}
        frente={frenteDe(pursuit)}
        agua={<Dique pursuit={pursuit} />}
        dibujo={<DibujoFases pursuit={pursuit} />}
        tableta={<FasesEnFila pursuit={pursuit} />}
        estrecho={<FasesEnVertical pursuit={pursuit} />}
      />
      <Detalle>
        {/* Solo cuando la ingesta ya conoce una adjudicación de este expediente. */}
        {pursuit.adjudicacion ? <AdjudicacionDetectada pursuit={pursuit} /> : null}
        {pursuit.recurso_adjudicacion ? (
          <RecursoAdjudicacion pursuit={pursuit} recurso={pursuit.recurso_adjudicacion} />
        ) : null}
        <div className={DOS_COLUMNAS}>{decidiendo ? bloques.toReversed() : bloques}</div>
      </Detalle>
    </>
  );
}
