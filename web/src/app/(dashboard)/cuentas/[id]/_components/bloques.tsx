"use client";

/**
 * Los tres bloques de la ficha de una cuenta: publicaciones recientes,
 * contratos que vencen y oportunidades del equipo.
 *
 * Todo lo que enseñan lo calcula la API (`GET /cuentas/{id}`, ADR-014), y
 * cada bloque dice a la vista **sobre qué universo y en qué ventana** cuenta:
 * es el criterio de aceptación de F1.5, y es lo que impide leer «3
 * publicaciones» como «el cliente sólo publicó tres cosas». Cuando el bloque
 * trae menos filas que su total, lo dice.
 */

import type { ReactNode } from "react";
import Link from "next/link";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";

import { Badge } from "@/components/ui/badge";
import { Panel, PanelEmpty, PanelTitle } from "@/components/console/panel";
import { statusLabel } from "@/components/pursuits/pursuit-presenters";
import type { PursuitStatus } from "@/hooks/use-pursuits";
import type { AmbitoCifra, FichaCuenta } from "@/hooks/use-cuentas";
import { formatCurrency, formatDate, formatNumber } from "@/lib/utils";

function Ambito({ ambito }: { ambito: AmbitoCifra }) {
  return (
    <p className="text-tf-meta text-muted-foreground -mt-1.5 mb-3">
      {ambito.ventana} {ambito.universo}
    </p>
  );
}

/** El recuento del bloque, a la derecha del título. */
function Recuento({ children }: { children: ReactNode }) {
  return <span className="text-tf-meta text-muted-foreground">{children}</span>;
}

function Resto({ total, mostradas, nombre }: { total: number; mostradas: number; nombre: string }) {
  if (total <= mostradas) return null;
  return (
    <p className="text-tf-meta text-muted-foreground mt-2">
      Se muestran {mostradas} de {formatNumber(total)} {nombre}.
    </p>
  );
}

/** ADR-032 §A: el importe es la base sin IVA, y se dice cuándo no se sabe. */
function importeConBase(importe: number | null | undefined, tipo: string | null | undefined) {
  if (importe == null) return null;
  const base = tipo === "sin_iva" ? " sin IVA" : tipo === "con_iva" ? " con IVA" : "";
  return `${formatCurrency(importe)}${base}`;
}

export function BloquePublicaciones({
  bloque,
  conOrgano,
}: {
  bloque: FichaCuenta["publicaciones"];
  /** La cuenta tiene varios órganos: cada fila dice de cuál es. */
  conOrgano: boolean;
}) {
  const items = bloque.items ?? [];
  return (
    <Panel>
      <PanelTitle as="h2" title="Publicaciones recientes" actions={<Recuento>{formatNumber(bloque.total)}</Recuento>} />
      <Ambito ambito={bloque.ambito} />
      {items.length === 0 ? (
        <PanelEmpty size="sm" hint="Sus órganos no han publicado nada en la ventana." />
      ) : (
        <ul className="divide-divider flex flex-col divide-y">
          {items.map((publicacion) => (
            <li key={publicacion.id_externo} className="py-2 first:pt-0 last:pb-0">
              <div className="flex items-start justify-between gap-2">
                <EnlaceFicha
                  idExterno={publicacion.id_externo}
                  className="text-tf-body leading-tight font-medium hover:underline"
                >
                  {publicacion.titulo ?? publicacion.id_externo}
                </EnlaceFicha>
                {publicacion.abierta && (
                  <Badge variant="secondary" className="flex-none">
                    Abierta
                  </Badge>
                )}
              </div>
              <p className="text-tf-meta text-muted-foreground mt-0.5 flex flex-wrap gap-x-3">
                {conOrgano && publicacion.organo && <span>{publicacion.organo}</span>}
                {importeConBase(publicacion.importe, publicacion.importe_tipo) && (
                  <span className="text-foreground">
                    {importeConBase(publicacion.importe, publicacion.importe_tipo)}
                  </span>
                )}
                <span>Publicada {formatDate(publicacion.fecha_publicacion ?? publicacion.primera_extraccion)}</span>
                {publicacion.fecha_limite && <span>Plazo {formatDate(publicacion.fecha_limite)}</span>}
              </p>
            </li>
          ))}
        </ul>
      )}
      <Resto total={bloque.total} mostradas={items.length} nombre="publicaciones" />
    </Panel>
  );
}

export function BloqueVencimientos({ bloque, conOrgano }: { bloque: FichaCuenta["vencimientos"]; conOrgano: boolean }) {
  const items = bloque.items ?? [];
  return (
    <Panel>
      <PanelTitle as="h2" title="Contratos que vencen" actions={<Recuento>{formatNumber(bloque.total)}</Recuento>} />
      <Ambito ambito={bloque.ambito} />
      {items.length === 0 ? (
        <PanelEmpty size="sm" hint="Ningún contrato de sus órganos vence en la ventana." />
      ) : (
        <ul className="divide-divider flex flex-col divide-y">
          {items.map((contrato, indice) => (
            <li
              key={`${contrato.licitacion_id}-${contrato.empresa_id ?? contrato.empresa ?? indice}`}
              className="py-2 first:pt-0 last:pb-0"
            >
              <EnlaceFicha
                idExterno={contrato.licitacion_id}
                className="text-tf-body leading-tight font-medium hover:underline"
              >
                {contrato.titulo ?? contrato.licitacion_id}
              </EnlaceFicha>
              <p className="text-tf-meta text-muted-foreground mt-0.5 flex flex-wrap gap-x-3">
                <span className="text-foreground">
                  Fin {formatDate(contrato.fecha_fin)}
                  {contrato.fecha_fin_origen !== "real" && " (estimado)"}
                </span>
                {contrato.empresa &&
                  (contrato.empresa_id != null ? (
                    <Link href={`/competencia/empresa/${contrato.empresa_id}`} className="hover:underline">
                      Lo tiene {contrato.empresa}
                    </Link>
                  ) : (
                    <span>Lo tiene {contrato.empresa}</span>
                  ))}
                {contrato.importe_adjudicado != null && (
                  <span>{formatCurrency(contrato.importe_adjudicado)} adjudicados</span>
                )}
                {conOrgano && contrato.organo && <span>{contrato.organo}</span>}
              </p>
            </li>
          ))}
        </ul>
      )}
      <Resto total={bloque.total} mostradas={items.length} nombre="contratos" />
    </Panel>
  );
}

export function BloqueOportunidades({ bloque }: { bloque: FichaCuenta["oportunidades"] }) {
  const items = bloque.items ?? [];
  return (
    <Panel>
      <PanelTitle
        as="h2"
        title="Oportunidades del equipo"
        actions={
          <Recuento>
            {formatNumber(bloque.activas)} {bloque.activas === 1 ? "activa" : "activas"}
          </Recuento>
        }
      />
      <Ambito ambito={bloque.ambito} />
      {items.length === 0 ? (
        <PanelEmpty size="sm" hint="El equipo no tiene oportunidades en expedientes de esta cuenta." />
      ) : (
        <ul className="divide-divider flex flex-col divide-y">
          {items.map((oportunidad) => (
            <li key={oportunidad.id} className="py-2 first:pt-0 last:pb-0">
              <div className="flex items-start justify-between gap-2">
                <Link
                  href={`/oportunidades/${oportunidad.id}`}
                  className="text-tf-body leading-tight font-medium hover:underline"
                >
                  {oportunidad.titulo ?? oportunidad.licitacion_id}
                  {oportunidad.lote_numero && ` · lote ${oportunidad.lote_numero}`}
                </Link>
                <Badge variant={oportunidad.activa ? "secondary" : "outline"} className="flex-none">
                  {statusLabel(oportunidad.status as PursuitStatus) ?? oportunidad.status}
                </Badge>
              </div>
              <p className="text-tf-meta text-muted-foreground mt-0.5 flex flex-wrap gap-x-3">
                {oportunidad.activa &&
                  (oportunidad.next_action ? (
                    <span className="text-foreground">
                      Próxima acción: {oportunidad.next_action}
                      {oportunidad.next_action_due && ` · ${formatDate(oportunidad.next_action_due)}`}
                    </span>
                  ) : (
                    <span>Sin próxima acción</span>
                  ))}
                <span>{oportunidad.responsable ?? "Sin responsable"}</span>
              </p>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
