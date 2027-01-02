"use client";

/**
 * El acuerdo marco o el sistema dinámico de adquisición de un expediente
 * (`GET /licitaciones/{id}/marco`; todo viene calculado, aquí no se cuenta
 * nada, ADR-014).
 *
 * En un marco o un SDA: cuántas empresas están admitidas, si la tuya es una de
 * ellas, hasta cuándo está vivo —la misma fecha que en Renovaciones—, los
 * contratos basados que lo citan y, aparte, los que ha adjudicado su órgano sin
 * que la fuente diga de cuál de sus marcos salen.
 *
 * En un contrato basado: los admitidos de su marco, que son los que compiten.
 * Solo si la fuente publica cuál es su marco y ese marco está aquí; si no, van
 * como «sin dato», nunca como cero, y el marco no se deduce del título.
 *
 * Un expediente corriente, o uno cuya fuente no dice qué es, no pinta nada ni
 * pide nada.
 */

import * as React from "react";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import {
  Admitidos,
  ListaDeAdmitidos,
  ListaDeContratos,
  NOTA,
  REJILLA,
  SinDato,
  TuOrganizacion,
  Vigencia,
  contar,
} from "@/components/ficha/ficha-marco-celdas";
import { Fact, PanelError, PanelLoading, PanelTitle, SectionTitle } from "@/components/console/panel";
import { useMarco } from "@/hooks/use-licitacion";
import type { MarcoDeLicitacion, Schemas } from "@/lib/api-types";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { ETIQUETA_SISTEMA, esMarco, sistemaRotulado, type SistemaRotulado } from "@/lib/sistema-contratacion";
import { formatCurrency, formatDate } from "@/lib/utils";

/** «acuerdo marco» o «sistema dinámico», para hablar del marco de cualquiera de los cuatro. */
function nombreCorto(sistema: SistemaRotulado): string {
  return sistema === "sda" || sistema === "basado_sda" ? "sistema dinámico" : "acuerdo marco";
}

/** «1.200.000 € en 4 contratos»; sin ningún importe publicado, solo cuántos. */
function adjudicado({ contratos, importe }: Schemas["NegocioDelMarco"]): string {
  const cuantos = contar(contratos, "contrato", "contratos");
  return importe == null ? `${cuantos}, sin importe publicado` : `${formatCurrency(importe)} en ${cuantos}`;
}

/** En el panel lateral el título es un rótulo de sección, como el de sus vecinos. */
type Variante = "inspector" | "completa";

export function FichaMarco({
  licitacion: l,
  variante = "completa",
}: {
  licitacion: LicitacionDetail;
  variante?: Variante;
}) {
  const sistema = sistemaRotulado(l.sistema_contratacion);
  if (!sistema) return null;
  return <Bloque licitacionId={l.id_externo} sistema={sistema} variante={variante} />;
}

function Bloque({
  licitacionId,
  sistema,
  variante,
}: {
  licitacionId: string;
  sistema: SistemaRotulado;
  variante: Variante;
}) {
  const id = React.useId();
  const { data, isPending, error, refetch } = useMarco(licitacionId);
  const titulo =
    variante === "inspector" ? (
      <SectionTitle as="h3" id={id}>
        {ETIQUETA_SISTEMA[sistema]}
      </SectionTitle>
    ) : (
      <PanelTitle as="h3" id={id} title={ETIQUETA_SISTEMA[sistema]} />
    );

  if (isPending || error || !data) {
    return (
      <section aria-labelledby={id}>
        {titulo}
        {isPending ? (
          <PanelLoading height={96} />
        ) : (
          <PanelError
            variant="inline"
            title="No se pudieron cargar los admitidos"
            error={error}
            onRetry={() => void refetch()}
          />
        )}
      </section>
    );
  }

  return (
    <section aria-labelledby={id}>
      {titulo}
      {esMarco(sistema) ? <Marco marco={data} sistema={sistema} /> : <Basado marco={data} sistema={sistema} />}
    </section>
  );
}

function Marco({ marco, sistema }: { marco: MarcoDeLicitacion; sistema: SistemaRotulado }) {
  const basados = marco.basados ?? [];
  const { negocio_enlazado: enlazado, negocio_del_organo: delOrgano } = marco;
  const enPlural = sistema === "sda" ? "sistemas dinámicos" : "acuerdos marco";
  return (
    <>
      {marco.admite_empresas ? (
        <p className="text-tf-body mb-3 text-pretty">
          Admite empresas nuevas mientras dure, aunque pase la fecha límite de la primera fase.
        </p>
      ) : null}
      <div className={REJILLA}>
        <Admitidos marco={marco} label="Empresas admitidas" esSda={sistema === "sda"} />
        <TuOrganizacion marco={marco} />
        <Vigencia vigencia={marco.vigencia} label="Vigencia" />
        <Fact
          label="Contratos basados"
          value={
            marco.basados_total != null ? (
              <>
                <span className="tf-tnum">{contar(marco.basados_total, "contrato lo cita", "contratos lo citan")}</span>
                <span className={NOTA}>
                  {enlazado ? `Adjudicado en 12 meses: ${adjudicado(enlazado)}. ` : null}
                  Solo los que su fuente enlaza con el {nombreCorto(sistema)}.
                </span>
              </>
            ) : (
              <SinDato>
                Ningún contrato basado de los que hay aquí lo cita. No todas las fuentes publican de qué{" "}
                {nombreCorto(sistema)} cuelga cada uno.
              </SinDato>
            )
          }
        />
        <Fact
          label={`Contratos basados en ${enPlural} de este órgano, en 12 meses`}
          value={
            delOrgano ? (
              <>
                <span className="tf-tnum">{adjudicado(delOrgano)}</span>
                <span className={NOTA}>
                  La fuente no dice si salen de este {nombreCorto(sistema)} o de otro del mismo órgano. Los de otros
                  órganos no se cuentan.
                </span>
              </>
            ) : (
              <SinDato>
                {marco.sin_organo
                  ? "Su órgano no está identificado, así que no se han podido contar."
                  : "No hay aquí ninguno adjudicado en ese tiempo."}
              </SinDato>
            )
          }
        />
      </div>
      <ListaDeAdmitidos marco={marco} />
      <ListaDeContratos
        resumen={`Ver ${marco.basados_total === 1 ? "el contrato basado" : "los contratos basados"}`}
        total={marco.basados_total}
        contratos={basados.map((basado) => ({
          id: basado.licitacion_id,
          titulo: basado.titulo,
          detalle: [
            basado.organo_contratacion,
            basado.importe != null ? formatCurrency(basado.importe) : null,
            basado.fecha_publicacion ? `publicado el ${formatDate(basado.fecha_publicacion)}` : null,
          ],
        }))}
      />
      <ListaDeContratos
        resumen={`Ver los últimos basados en ${enPlural} de este órgano`}
        total={delOrgano?.contratos}
        contratos={(marco.ultimos_del_organo ?? []).map((basado) => ({
          id: basado.licitacion_id,
          titulo: basado.titulo,
          detalle: [
            basado.importe_adjudicado != null ? formatCurrency(basado.importe_adjudicado) : "Sin importe",
            `adjudicado el ${formatDate(basado.fecha_adjudicacion)}`,
          ],
        }))}
      />
    </>
  );
}

function Basado({ marco, sistema }: { marco: MarcoDeLicitacion; sistema: SistemaRotulado }) {
  const elMarco = `el ${nombreCorto(sistema)}`;
  const intro = (
    <p className="text-tf-body mb-3 text-pretty">
      Solo pueden presentar oferta las empresas ya admitidas en {elMarco}.
    </p>
  );
  // La fuente enlaza el basado con su marco, no con uno de sus lotes: la cifra es la del marco entero.
  const admitidosEn = `Admitidos en su ${nombreCorto(sistema)}`;

  if (!marco.marco) {
    return (
      <>
        {intro}
        <div className={REJILLA}>
          <Fact
            label="Admitidos que compiten"
            value={
              marco.marco_referencia ? (
                <SinDato>
                  Su marco es el aviso {marco.marco_referencia}, que no está aquí: no es de tecnología o es anterior a
                  lo recogido.
                </SinDato>
              ) : (
                <SinDato>
                  La fuente no publica de qué {nombreCorto(sistema)} cuelga este contrato. El título o el pliego suelen
                  nombrarlo.
                </SinDato>
              )
            }
          />
          <Fact
            label="Tu organización"
            value={<SinDato>Sin los admitidos de su marco no se puede decir si estás entre ellos.</SinDato>}
          />
        </div>
      </>
    );
  }

  return (
    <>
      {intro}
      <div className={REJILLA}>
        <Fact
          label={`Su ${nombreCorto(sistema)}`}
          value={
            <>
              <EnlaceFicha idExterno={marco.marco.licitacion_id} className="hover:text-primary text-pretty underline">
                {marco.marco.titulo}
              </EnlaceFicha>
              {marco.marco.organo_contratacion ? <span className={NOTA}>{marco.marco.organo_contratacion}</span> : null}
            </>
          }
        />
        {marco.admitidos_total == null ? (
          <Fact
            label={admitidosEn}
            value={<SinDato>Todavía no se conocen los admitidos de su {nombreCorto(sistema)}.</SinDato>}
          />
        ) : (
          <>
            <Admitidos marco={marco} label={admitidosEn} esSda={marco.marco.sistema === "sda"} />
            <TuOrganizacion marco={marco} />
            <Vigencia vigencia={marco.vigencia} label={`Vigencia del ${nombreCorto(sistema)}`} />
          </>
        )}
      </div>
      {marco.admitidos_total ? (
        <p className="text-muted-foreground text-tf-meta mt-2 text-pretty">
          Son los de todos sus lotes: la fuente no dice de cuál cuelga este contrato, y a él solo concurren los de ese
          lote.
        </p>
      ) : null}
      <ListaDeAdmitidos marco={marco} />
    </>
  );
}
