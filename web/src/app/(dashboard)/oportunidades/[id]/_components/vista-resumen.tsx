"use client";

import dynamic from "next/dynamic";
import { PanelLoading } from "@/components/console/panel";
import { EtiquetaChips } from "@/components/etiquetas/etiqueta-chips";
import { EtiquetasEditorDiferido } from "@/components/etiquetas/etiquetas-diferidas";
import { AvatarResponsable } from "@/components/pursuits/pursuit-piezas";
import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { useEtiquetasDe } from "@/hooks/use-etiquetas";
import { usePursuitChecklist } from "@/hooks/use-pursuit-checklist";
import { resumenKit, usePursuitKit } from "@/hooks/use-pursuit-kit";
import { faltaPresentar, type Pursuit } from "@/hooks/use-pursuits";
import { cn, formatCompactCurrency, formatCurrency } from "@/lib/utils";
import { CifraBanda, CifrasBanda } from "../../_components/banda";
import { diaCorto, frenteDe } from "../_lib/fases-ficha";
import { cuantos, fraseDeFase } from "../_lib/frase-fase";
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

/** Aquí el río no mide nada: es el camino. */
const CAMINO = perfilDe(() => 36);

/** El importe en juego o, ya resuelta, el que se adjudicó. */
function CifraImporte({ pursuit }: { pursuit: Pursuit }) {
  const adjudicado = pursuit.status === "won" || pursuit.status === "lost" ? pursuit.awarded_amount_eur : null;
  const sinIva = pursuit.presupuesto_sin_iva;
  const importe = adjudicado ?? sinIva ?? pursuit.tender_importe;
  if (importe == null) {
    return <CifraBanda rotulo="presupuesto" valor="Sin publicar" detalle="El anuncio no trae el importe." />;
  }
  return (
    <CifraBanda
      rotulo={adjudicado != null ? "importe adjudicado" : sinIva != null ? "presupuesto sin IVA" : "presupuesto"}
      valor={formatCompactCurrency(importe)}
      detalle={`${formatCurrency(importe)}${adjudicado == null && sinIva == null ? ". El anuncio no aclara si lleva IVA" : ""}`}
    />
  );
}

/** Cuánto queda para presentar; con la oferta ya entregada, cuándo se entregó. */
function CifraPlazo({ pursuit }: { pursuit: Pursuit }) {
  if (!faltaPresentar(pursuit.status)) {
    if (!pursuit.submitted_at) return null;
    return (
      <CifraBanda
        rotulo="oferta presentada"
        valor={diaCorto(pursuit.submitted_at)}
        detalle="El día en que se marcó como presentada."
      />
    );
  }
  const plazo = plazoVisual(pursuit.tender_deadline);
  if (!plazo) return <CifraBanda rotulo="para presentar" valor="Sin fecha" detalle="El anuncio no trae plazo." />;
  const vencido = plazo.banda === "pasado";
  return (
    <CifraBanda
      rotulo={vencido ? "acabó el plazo" : "para presentar"}
      valor={
        vencido ? diaCorto(pursuit.tender_deadline!) : plazo.dias === 0 ? "Hoy" : cuantos(plazo.dias, "día", "días")
      }
      detalle={`Hasta el ${plazo.fecha}${plazo.hora ? `, ${plazo.hora} (hora peninsular)` : ""}`}
      nota={vencido ? null : [diaCorto(pursuit.tender_deadline!), plazo.hora].filter(Boolean).join(", ")}
      espera={plazo.banda === "critico"}
    />
  );
}

function Etiquetas({ pursuit }: { pursuit: Pursuit }) {
  const objetoId = String(pursuit.id);
  const aplicadas = useEtiquetasDe("oportunidad", [objetoId]).data?.[objetoId];
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <span className="text-tf-meta text-rail-muted font-mono break-all">{pursuit.licitacion_id}</span>
      <EtiquetaChips etiquetas={aplicadas} />
      {/* El margen descuenta el relleno del botón: si baja de línea, queda a ras. */}
      <span className="-mx-2.5">
        <EtiquetasEditorDiferido
          objetoTipo="oportunidad"
          objetoId={objetoId}
          aplicadas={aplicadas}
          descripcion="esta oportunidad"
        />
      </span>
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
        cifras={
          <CifrasBanda>
            <CifraImporte pursuit={pursuit} />
            <CifraPlazo pursuit={pursuit} />
            <div className="flex items-center gap-2 xl:self-start xl:pt-1">
              <dt className="sr-only">Responsable</dt>
              <dd className="text-tf-body flex items-center gap-2">
                <AvatarResponsable nombre={pursuit.responsible_name} />
                <span className={cn("max-w-40 truncate", !pursuit.responsible_name && "text-rail-muted")}>
                  {pursuit.responsible_name ?? "Sin responsable"}
                </span>
              </dd>
            </div>
          </CifrasBanda>
        }
        perfil={CAMINO}
        frente={frenteDe(pursuit.status)}
        agua={<Dique pursuit={pursuit} />}
        dibujo={<DibujoFases pursuit={pursuit} />}
        tableta={<FasesEnFila pursuit={pursuit} />}
        estrecho={<FasesEnVertical pursuit={pursuit} />}
      />
      <Detalle>
        {/* Solo cuando la ingesta ya conoce una adjudicación de este expediente. */}
        {pursuit.adjudicacion ? <AdjudicacionDetectada pursuit={pursuit} /> : null}
        <div className={DOS_COLUMNAS}>{decidiendo ? bloques.toReversed() : bloques}</div>
      </Detalle>
    </>
  );
}
