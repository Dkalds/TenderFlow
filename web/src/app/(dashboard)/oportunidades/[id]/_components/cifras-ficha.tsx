import { CifraBanda, CifrasBanda } from "@/components/layout/banda";
import { AvatarResponsable } from "@/components/pursuits/pursuit-piezas";
import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { faltaPresentar, type Pursuit } from "@/hooks/use-pursuits";
import { cn, formatCompactCurrency, formatCurrency } from "@/lib/utils";
import { diaCorto } from "../_lib/fases-ficha";
import { cuantos } from "../_lib/frase-fase";

/** El importe en juego o, ya resuelta, el que se adjudicó. */
function CifraImporte({ pursuit }: { pursuit: Pursuit }) {
  const adjudicado = pursuit.status === "won" || pursuit.status === "lost" ? pursuit.awarded_amount_eur : null;
  const sinIva = pursuit.presupuesto_sin_iva;
  const importe = adjudicado ?? sinIva ?? pursuit.tender_importe;
  if (importe == null) {
    const lote = pursuit.lote_numero;
    const detalle =
      lote == null
        ? "El anuncio no trae el importe."
        : pursuit.lote_id == null
          ? `El lote ${lote} ya no figura publicado.`
          : `El anuncio no trae el importe del lote ${lote}.`;
    return <CifraBanda rotulo="presupuesto" valor="Sin publicar" detalle={detalle} />;
  }
  return (
    <CifraBanda
      rotulo={adjudicado != null ? "importe adjudicado" : sinIva != null ? "presupuesto sin IVA" : "presupuesto"}
      valor={formatCompactCurrency(importe)}
      detalle={`${formatCurrency(importe)}${adjudicado == null && sinIva == null ? ". No consta que vaya sin IVA" : ""}`}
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
  if (!plazo) {
    return pursuit.admite_empresas ? (
      <CifraBanda
        rotulo="para presentar"
        valor="Abierto"
        detalle="Se puede entrar mientras dure el sistema dinámico."
      />
    ) : (
      <CifraBanda rotulo="para presentar" valor="Sin fecha" detalle="El anuncio no trae plazo." />
    );
  }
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

/** De cuánto se habla, para cuándo y quién la lleva: lo mismo en las cinco vistas. */
export function CifrasFicha({ pursuit }: { pursuit: Pursuit }) {
  return (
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
  );
}
