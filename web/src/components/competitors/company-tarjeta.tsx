"use client";

/** Al lado del mapa: las cifras de la empresa o, al pulsar una provincia, lo que le ha comprado ese organismo. */

import { ArrowLeft } from "lucide-react";

import { PanelError, SUPERFICIE_PANEL } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { Button } from "@/components/ui/button";
import { Pista } from "@/components/ui/pista";
import { Skeleton } from "@/components/ui/skeleton";
import { useAdjudicacionesEmpresa } from "@/hooks/use-empresa-competencia";
import { nombreCortoOrgano } from "@/lib/organo";
import { cn, formatCompactCurrency, formatNumber, formatPercent } from "@/lib/utils";

import { ConQueGana, Dato } from "@/app/(dashboard)/competencia/_components/competidores/piezas";
import type { AlcanceEmpresa } from "@/app/(dashboard)/competencia/_hooks/use-alcance-empresa";
import { fraseOfertas, notasDeAntes } from "@/app/(dashboard)/competencia/_lib/analisis";
import { sumaPublicada } from "@/app/(dashboard)/competencia/_lib/resumen-empresa";
import { MINIMO_COMPARABLES } from "@/app/(dashboard)/competencia/_lib/preguntas";
import { diaCorto } from "@/app/(dashboard)/competencia/_lib/tramo";

import type { CompanyBreakdown, CompanyProfileData } from "./company-profile-types";

/** La cabecera de la tarjeta: adónde se salta al pulsar una provincia con la tarjeta debajo. */
export const ID_TARJETA = "analisis-empresa";
/** Por debajo de esta parte de contratos que dicen sus ofertas, no se da su media. */
const COBERTURA_MINIMA = 50;
const CONTRATOS_A_LA_VISTA = 5;

const TITULO = "font-display text-tf-title font-semibold text-balance outline-none";

export function CompanyTarjeta({
  empresaId,
  profile,
  alcance,
  organo,
  onVolver,
  onVerTodos,
}: {
  empresaId: number;
  profile: CompanyProfileData;
  alcance: AlcanceEmpresa;
  organo: CompanyBreakdown | undefined;
  onVolver: () => void;
  onVerTodos: (organo: string) => void;
}) {
  return (
    <aside aria-label="Sus cifras" aria-live="polite" className={cn(SUPERFICIE_PANEL, "text-card-foreground p-5")}>
      {organo ? (
        <Comprador
          empresaId={empresaId}
          scopeQuery={alcance.scopeQuery}
          organo={organo}
          onVolver={onVolver}
          onVerTodos={onVerTodos}
        />
      ) : (
        <EnCorto profile={profile} alcance={alcance} />
      )}
    </aside>
  );
}

function EnCorto({ profile, alcance }: { profile: CompanyProfileData; alcance: AlcanceEmpresa }) {
  const { totales, posicion_mercado: mercado, concentracion_clientes: clientes } = profile;
  const antes = notasDeAntes(profile, alcance.clave);
  const ultimo = profile.contratos_recientes?.[0];
  const conOfertas = totales.ofertas_medias != null && totales.cobertura_ofertas_pct >= COBERTURA_MINIMA;
  const comparables = totales.comparables;
  const tecnologias = profile.por_tecnologia ?? [];

  return (
    <>
      <h3 id={ID_TARJETA} tabIndex={-1} className={TITULO}>
        {alcance.periodo.titulo}
      </h3>
      <p className="text-tf-body text-muted-foreground tf-tnum mb-2.5">
        {/* Sin «de N»: `mercado.empresas` cuenta aparte las identidades sin fusionar de los
            demás, y Competidores, que las junta, da otro total. */}
        {mercado.rank ? `N.º ${formatNumber(mercado.rank)} por importe` : "Sin posición calculable"}
      </p>
      {/* Debajo del mapa sobra ancho: en dos columnas, cada nota queda cerca de su cifra. */}
      <dl className="gap-x-10 md:max-xl:grid md:max-xl:grid-cols-2">
        <Dato rotulo="Adjudicado" valor={sumaPublicada(totales.importe_total)} nota={antes.importe} />
        <Dato rotulo="Contratos" valor={formatNumber(totales.contratos)} nota={antes.contratos} />
        <Dato
          rotulo="Cuota"
          valor={formatPercent(totales.importe_total ? mercado.cuota_pct : null)}
          nota={mercado.importe_segmento ? `de ${formatCompactCurrency(mercado.importe_segmento)}` : null}
        />
        <Dato
          rotulo="Baja media"
          valor={comparables >= MINIMO_COMPARABLES ? formatPercent(totales.baja_media_pct) : "Pocos datos"}
          nota={`${formatNumber(comparables)} ${comparables === 1 ? "contrato comparable" : "contratos comparables"}`}
        />
        <Dato
          rotulo="Lo normal"
          valor={formatCompactCurrency(totales.importe_mediano)}
          nota="por contrato, la mediana"
        />
        <Dato
          rotulo="Rivales"
          valor={
            conOfertas ? `${formatNumber(totales.ofertas_medias, "es-ES", { decimales: 1 })} ofertas` : "Pocos datos"
          }
          nota={
            conOfertas
              ? `de media${totales.pct_oferta_unica ? `; sin rival, el ${formatPercent(totales.pct_oferta_unica, 0)}` : ""}`
              : `solo el ${formatPercent(totales.cobertura_ofertas_pct, 0)} dice sus ofertas`
          }
        />
        <Dato
          rotulo="Le compran"
          valor={totales.organos === 1 ? "1 organismo" : `${formatNumber(totales.organos)} organismos`}
          nota={totales.organos > 1 ? `el mayor, el ${formatPercent(clientes.top1_importe_pct, 0)}` : null}
        />
        {ultimo?.fecha_adjudicacion ? (
          <Dato
            rotulo="Último"
            valor={diaCorto(ultimo.fecha_adjudicacion)}
            nota={ultimo.organo_contratacion ? nombreCortoOrgano(ultimo.organo_contratacion) : null}
          />
        ) : null}
      </dl>
      <ConQueGana
        titulo="Con qué gana, por importe"
        partes={tecnologias.map((t) => ({
          valor: t.label,
          peso: t.importe,
          cifra: formatCompactCurrency(t.importe),
        }))}
        // Por nombre y no por importe: así una tecnología no cambia de tono con el periodo.
        orden={tecnologias.map((t) => t.label).sort((a, b) => a.localeCompare(b, "es"))}
      />
      {profile.organos_principales?.some((o) => o.importe > 0) ? (
        <p className="text-tf-body border-divider text-muted-foreground border-t pt-2.5">
          Pulsa una provincia del mapa para ver sus contratos.
        </p>
      ) : null}
    </>
  );
}

function Comprador({
  empresaId,
  scopeQuery,
  organo,
  onVolver,
  onVerTodos,
}: {
  empresaId: number;
  scopeQuery: string;
  organo: CompanyBreakdown;
  onVolver: () => void;
  onVerTodos: (organo: string) => void;
}) {
  const params = new URLSearchParams(scopeQuery);
  params.set("organo", organo.label);
  params.set("sort", "importe_desc");
  params.set("limit", "25");
  const { data, isPlaceholderData, error, refetch } = useAdjudicacionesEmpresa(empresaId, params.toString());
  // El filtro busca por partes del nombre: «Ayuntamiento de Alcalá» trae también los de otros Alcalá.
  const suyos = isPlaceholderData
    ? undefined
    : data?.items?.filter((c) => c.organo_contratacion?.trim() === organo.label).slice(0, CONTRATOS_A_LA_VISTA);

  return (
    <>
      <Pista contenido={organo.label}>
        <h3 id={ID_TARJETA} tabIndex={-1} className={TITULO}>
          {nombreCortoOrgano(organo.label)}
        </h3>
      </Pista>
      <p className="text-tf-body text-muted-foreground tf-tnum mb-2.5">
        Le ha comprado {formatCompactCurrency(organo.importe)}, el {formatPercent(organo.cuota_empresa_pct, 0)}, en{" "}
        {organo.contratos === 1 ? "1 contrato" : `${formatNumber(organo.contratos)} contratos`}.
      </p>
      {suyos?.length === 0 ? (
        <p className="border-divider text-tf-body border-t py-2.5">
          Sus contratos se mezclan con los de otros organismos de nombre parecido. Búscalos en la lista completa.
        </p>
      ) : suyos ? (
        <ol>
          {suyos.map((c, i) => (
            <li
              // Dos lotes del mismo expediente pueden coincidir en fecha e importe.
              key={`${c.licitacion_id}-${i}`}
              className="border-divider text-tf-body grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 border-t py-2.5"
            >
              <EnlaceFicha
                idExterno={c.licitacion_id}
                className="decoration-muted-foreground/60 hover:decoration-foreground line-clamp-3 font-medium underline underline-offset-4"
              >
                {c.titulo ?? c.licitacion_id}
              </EnlaceFicha>
              <span className="tf-tnum font-medium whitespace-nowrap">
                {formatCompactCurrency(c.importe_adjudicado)}
              </span>
              <span className="text-muted-foreground col-span-2 mt-0.5">
                {c.fecha_adjudicacion ? diaCorto(c.fecha_adjudicacion) : "Sin fecha"},{" "}
                {fraseOfertas(c.n_ofertas_recibidas)}
              </span>
            </li>
          ))}
        </ol>
      ) : error ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar sus contratos"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : (
        <div className="border-divider space-y-2 border-t py-2.5">
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-40" />
        </div>
      )}
      <div className="mt-2 grid gap-2">
        {organo.contratos > CONTRATOS_A_LA_VISTA || suyos?.length === 0 ? (
          <Button className="h-11 md:h-10" onClick={() => onVerTodos(organo.label)}>
            {organo.contratos === 1 ? "Ver el contrato" : `Ver los ${formatNumber(organo.contratos)} contratos`}
          </Button>
        ) : null}
        <Button variant="outline" className="h-11 md:h-10" onClick={onVolver}>
          <ArrowLeft aria-hidden="true" />
          Volver a sus cifras
        </Button>
      </div>
    </>
  );
}
