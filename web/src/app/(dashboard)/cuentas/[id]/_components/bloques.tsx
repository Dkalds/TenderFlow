"use client";

/**
 * Los tres bloques de la ficha de una cuenta: publicaciones recientes,
 * contratos que vencen y oportunidades del equipo.
 *
 * Todo lo que enseñan lo calcula la API (`GET /cuentas/{id}`, ADR-014), y
 * cada bloque dice a la vista **sobre qué universo y en qué ventana** cuenta:
 * es el criterio de aceptación de F1.5, y es lo que impide leer «3
 * publicaciones» como «el cliente sólo publicó tres cosas». Va al pie, detrás
 * del dato que explica. Cuando el bloque trae menos filas que su total, lo dice.
 */

import * as React from "react";
import Link from "next/link";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EnlaceIr, Panel, PanelEmpty, PanelTitle } from "@/components/console/panel";
import { ChipPlazo, plazoVisual, statusLabel } from "@/components/pursuits/pursuit-presenters";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import type { PursuitStatus } from "@/hooks/use-pursuits";
import type { AmbitoCifra, CuentaOrgano, FichaCuenta } from "@/hooks/use-cuentas";
import { cn, diaISO, formatCurrency, formatDate, formatNumber } from "@/lib/utils";

import { AccionVencimiento } from "../../../organos/ficha/_components/accion-vencimiento";

/** Cuántas publicaciones se ven antes de «Ver»: las 20 que llegan eran dos pantallas. */
const PUBLICACIONES_A_LA_VISTA = 6;

const LISTA = "divide-divider flex flex-col divide-y";
const FILA = "grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-6 gap-y-1 py-2.5 first:pt-0";
const TITULO = "text-tf-body leading-snug font-medium hover:underline";
const DETALLE = "text-tf-meta text-muted-foreground mt-1 flex flex-wrap items-center gap-x-3 gap-y-1";

/** El filete ocupa el panel y la nota se queda en una medida de lectura. */
function Ambito({ ambito, abiertas }: { ambito: AmbitoCifra; abiertas?: AmbitoCifra | null }) {
  return (
    <div className="text-tf-micro text-muted-foreground border-divider mt-3 border-t pt-3">
      <p className="max-w-prose">
        {ambito.ventana} {ambito.universo}
      </p>
      {abiertas && <p className="mt-1 max-w-prose">Las abiertas se cuentan aparte. {abiertas.ventana}</p>}
    </div>
  );
}

/** El recuento del bloque, a la derecha del título. */
function Recuento({ children }: { children: React.ReactNode }) {
  return <span className="tf-tnum text-tf-lede font-display font-semibold">{children}</span>;
}

function Resto({ total, mostradas, nombre }: { total: number; mostradas: number; nombre: string }) {
  if (total <= mostradas) return null;
  return (
    <p className="text-tf-meta text-muted-foreground">
      Se muestran {mostradas} de {formatNumber(total)} {nombre}.
    </p>
  );
}

/** El importe, alineado a la derecha para compararlo de fila a fila, y debajo qué es. */
function Importe({ importe, nota }: { importe: number | null | undefined; nota?: string | null }) {
  if (importe == null) return null;
  return (
    <p className="text-right">
      <span className="tf-tnum text-tf-body block font-semibold whitespace-nowrap">{formatCurrency(importe)}</span>
      {nota && <span className="text-tf-micro text-muted-foreground block">{nota}</span>}
    </p>
  );
}

/** ADR-032 §A: el importe es la base sin IVA, y se dice cuándo no se sabe. */
function baseDelImporte(tipo: string | null | undefined) {
  return tipo === "sin_iva" ? "sin IVA" : tipo === "con_iva" ? "con IVA" : null;
}

type Publicacion = NonNullable<FichaCuenta["publicaciones"]["items"]>[number];

/** Con el plazo a la vista se dice cuánto queda; sin fecha, que sigue abierta. */
function EstadoAbierta({ publicacion }: { publicacion: Publicacion }) {
  if (!publicacion.abierta) return null;
  const plazo = plazoVisual(publicacion.fecha_limite);
  return plazo && plazo.banda !== "pasado" ? (
    <ChipPlazo plazo={plazo} />
  ) : (
    <Badge variant="secondary" size="sm">
      Abierta
    </Badge>
  );
}

/**
 * Lo que se puede ofertar hoy, con el enlace a buscarlo en Licitaciones. No es
 * parte del total del bloque: ese cuenta 90 días. Licitaciones busca un órgano
 * cada vez, así que con varios hay un enlace por órgano. `cierre_desde` va
 * porque allí «solo abiertas» mira el estado y no si el plazo ya pasó.
 */
function AbiertasHoy({ abiertas, organos }: { abiertas: number; organos: readonly CuentaOrgano[] }) {
  const varios = organos.length > 1;
  return (
    <div className="mb-3 flex flex-wrap items-baseline gap-x-4 gap-y-1">
      <p className="text-tf-body font-medium">
        {abiertas === 0
          ? "Ninguna abierta hoy"
          : `${formatNumber(abiertas)} ${abiertas === 1 ? "abierta" : "abiertas"} hoy`}
      </p>
      {abiertas > 0 &&
        organos.map(({ id, organo_nombre }) => (
          <EnlaceIr
            key={id}
            href={`/detalle?solo_abiertas=true&cierre_desde=${diaISO()}&q=${encodeURIComponent(organo_nombre)}`}
            aria-label={varios ? `Ver las abiertas de ${organo_nombre}` : undefined}
          >
            {varios ? organo_nombre : "Ver en Licitaciones"}
          </EnlaceIr>
        ))}
    </div>
  );
}

export function BloquePublicaciones({
  bloque,
  organos,
}: {
  bloque: FichaCuenta["publicaciones"];
  organos: readonly CuentaOrgano[];
}) {
  // Con un solo órgano, nombrarlo en cada fila es repetir la cuenta.
  const conOrgano = organos.length > 1;
  const [todas, setTodas] = React.useState(false);
  // Las abiertas, delante: con la lista recortada, la única a la que se puede
  // ofertar podía quedarse escondida la última.
  const items = [...(bloque.items ?? [])].sort((a, b) => Number(b.abierta) - Number(a.abierta));
  const visibles = todas ? items : items.slice(0, PUBLICACIONES_A_LA_VISTA);
  const ocultas = items.length - visibles.length;
  return (
    <Panel>
      <PanelTitle as="h2" title="Publicaciones recientes" actions={<Recuento>{formatNumber(bloque.total)}</Recuento>} />
      {bloque.abiertas != null && <AbiertasHoy abiertas={bloque.abiertas} organos={organos} />}
      {items.length === 0 ? (
        <PanelEmpty size="linea" hint="Sus órganos no han publicado nada en la ventana." />
      ) : (
        <ul className={LISTA}>
          {visibles.map((publicacion) => (
            <li key={publicacion.id_externo} className={FILA}>
              <div className="min-w-0">
                <EnlaceFicha
                  idExterno={publicacion.id_externo}
                  className={cn(TITULO, !publicacion.abierta && "text-muted-foreground")}
                >
                  <TituloLicitacion titulo={publicacion.titulo ?? publicacion.id_externo} />
                </EnlaceFicha>
                <p className={DETALLE}>
                  <EstadoAbierta publicacion={publicacion} />
                  {publicacion.fecha_limite && <span>Plazo {formatDate(publicacion.fecha_limite)}</span>}
                  <span>Publicada {formatDate(publicacion.fecha_publicacion ?? publicacion.primera_extraccion)}</span>
                  {conOrgano && publicacion.organo && <span>{publicacion.organo}</span>}
                </p>
              </div>
              <Importe importe={publicacion.importe} nota={baseDelImporte(publicacion.importe_tipo)} />
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        {items.length > PUBLICACIONES_A_LA_VISTA && (
          <Button variant="outline" size="sm" aria-expanded={todas} onClick={() => setTodas((previo) => !previo)}>
            {todas ? "Ver menos" : `Ver ${ocultas} más`}
          </Button>
        )}
        <Resto total={bloque.total} mostradas={visibles.length} nombre="publicaciones" />
      </div>
      <Ambito ambito={bloque.ambito} abiertas={bloque.abiertas != null ? bloque.ambito_abiertas : null} />
    </Panel>
  );
}

export function BloqueVencimientos({
  bloque,
  conOrgano,
  puedeEscribir,
}: {
  bloque: FichaCuenta["vencimientos"];
  /** La cuenta tiene varios órganos: cada fila dice de cuál es. */
  conOrgano: boolean;
  puedeEscribir: boolean;
}) {
  const items = bloque.items ?? [];
  return (
    <Panel>
      <PanelTitle as="h2" title="Contratos que vencen" actions={<Recuento>{formatNumber(bloque.total)}</Recuento>} />
      {items.length === 0 ? (
        <PanelEmpty size="linea" hint="Ningún contrato de sus órganos vence en la ventana." />
      ) : (
        <ul className={LISTA}>
          {items.map((contrato, indice) => (
            <li
              key={`${contrato.licitacion_id}-${contrato.empresa_id ?? contrato.empresa ?? indice}`}
              className={cn(FILA, "sm:grid-cols-[minmax(0,1fr)_auto_7.5rem]")}
            >
              <div className="min-w-0">
                <EnlaceFicha idExterno={contrato.licitacion_id} className={TITULO}>
                  <TituloLicitacion titulo={contrato.titulo ?? contrato.licitacion_id} />
                </EnlaceFicha>
                <p className={DETALLE}>
                  <span className="text-foreground font-medium">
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
                  {conOrgano && contrato.organo && <span>{contrato.organo}</span>}
                </p>
              </div>
              <Importe importe={contrato.importe_adjudicado} nota="adjudicados" />
              <div className="col-start-1 sm:col-start-3 sm:row-start-1 sm:text-right">
                <AccionVencimiento contrato={contrato} puedeEscribir={puedeEscribir} />
              </div>
            </li>
          ))}
        </ul>
      )}
      <Resto total={bloque.total} mostradas={items.length} nombre="contratos" />
      <Ambito ambito={bloque.ambito} />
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
      {items.length === 0 ? (
        <PanelEmpty size="linea" hint="El equipo no tiene oportunidades en expedientes de esta cuenta." />
      ) : (
        <ul className={LISTA}>
          {items.map((oportunidad) => (
            <li key={oportunidad.id} className="py-3 first:pt-0">
              <Link href={`/oportunidades/${oportunidad.id}`} className={TITULO}>
                <TituloLicitacion titulo={oportunidad.titulo ?? oportunidad.licitacion_id} />
                {oportunidad.lote_numero && ` · lote ${oportunidad.lote_numero}`}
              </Link>
              {oportunidad.activa &&
                (oportunidad.next_action ? (
                  <p className="text-tf-meta mt-1">
                    Próxima acción: {oportunidad.next_action}
                    {oportunidad.next_action_due && ` · ${formatDate(oportunidad.next_action_due)}`}
                  </p>
                ) : (
                  <p className="text-tf-meta text-muted-foreground mt-1">Sin próxima acción</p>
                ))}
              <p className={cn(DETALLE, "gap-x-2")}>
                <Badge variant={oportunidad.activa ? "secondary" : "outline"} size="sm">
                  {statusLabel(oportunidad.status as PursuitStatus) ?? oportunidad.status}
                </Badge>
                <span>{oportunidad.responsable ?? "Sin responsable"}</span>
              </p>
            </li>
          ))}
        </ul>
      )}
      <Ambito ambito={bloque.ambito} />
    </Panel>
  );
}
