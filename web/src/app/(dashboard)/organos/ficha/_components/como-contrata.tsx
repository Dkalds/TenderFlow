"use client";

import * as React from "react";
import Link from "next/link";

import { BarraPct } from "@/components/console/dibujos";
import { Panel, PanelError, PanelLoading, PanelTitle, SectionTitle } from "@/components/console/panel";
import { SenalesOrgano } from "@/components/senales-organo";
import { useContratacionOrgano, type OrganoCifras } from "@/hooks/use-organos";
import type { Schemas } from "@/lib/api-types";
import { cn, formatCompactCurrency, formatNumber, MESES_LARGOS } from "@/lib/utils";

import { MejorPuntuadas } from "./mejor-puntuadas";

type Detalle = Schemas["OrganoDetailResult"];

/** Con menos licitaciones, que dos meses destaquen es casualidad. */
const MINIMO_PARA_TENDENCIA = 12;

const nombreDelMes = (mes: number) => MESES_LARGOS[mes - 1];

function QuienGana({ mayores }: { mayores: NonNullable<Detalle["mayores_adjudicatarios"]> }) {
  const mayor = mayores[0]?.importe ?? 0;
  return (
    <section>
      <SectionTitle as="h3">Quién gana, por importe adjudicado</SectionTitle>
      {mayores.length === 0 && <p className="text-muted-foreground">Ningún contrato adjudicado con importe.</p>}
      <ul className="space-y-3">
        {mayores.map(({ nombre, empresa_id, importe }) => {
          const fila = (
            <>
              <span className="mb-1 flex items-baseline gap-3">
                <span className="min-w-0 flex-1 truncate underline-offset-4 group-hover:underline">{nombre}</span>
                <span className="tf-tnum flex-none font-medium">{formatCompactCurrency(importe)}</span>
              </span>
              <BarraPct pct={(importe / mayor) * 100} className="h-1.5" />
            </>
          );
          return (
            <li key={empresa_id ?? nombre}>
              {empresa_id == null ? (
                fila
              ) : (
                <Link href={`/competencia/empresa/${empresa_id}`} className="diana-tactil group block">
                  {fila}
                </Link>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

const ALTO_BARRAS = 62;

function CuandoPublica({ meses, destacar }: { meses: Detalle["estacionalidad"]; destacar: boolean }) {
  // La media por año cuando la API la da: el año en curso aún no ha pasado por todos los meses.
  const porMes = new Map((meses ?? []).map(({ mes_numero, media, count }) => [mes_numero, media ?? count]));
  const valores = Array.from({ length: 12 }, (_, i) => ({ mes: i + 1, valor: porMes.get(i + 1) ?? 0 }));
  const mayor = Math.max(...valores.map(({ valor }) => valor));
  if (mayor === 0) return null;
  const deMasAMenos = valores.toSorted((a, b) => b.valor - a.valor);
  // Los dos primeros, si se despegan del tercero: con empates elegiría el calendario.
  const punta = destacar
    ? deMasAMenos
        .slice(0, 2)
        .filter(({ valor }) => valor > deMasAMenos[2].valor)
        .map(({ mes }) => mes)
        .toSorted((a, b) => a - b)
    : [];
  const ancho = 100 / 12;
  return (
    <section className="border-divider border-t pt-4">
      <SectionTitle as="h3" hint="Licitaciones de media" className="mb-0.5">
        Cuándo publica
      </SectionTitle>
      {punta.length > 0 && (
        <p className="mb-2.5 font-medium">{`Sobre todo en ${punta.map(nombreDelMes).join(" y ")}`}</p>
      )}
      <svg
        role="img"
        aria-label={valores.map(({ mes, valor }) => `${nombreDelMes(mes)}, ${formatNumber(valor)}`).join("; ")}
        width="100%"
        height={ALTO_BARRAS + 20}
        className="block"
      >
        {valores.map(({ mes, valor }) => {
          const alto = Math.max(2, Math.round((valor / mayor) * ALTO_BARRAS));
          const enPunta = punta.includes(mes);
          return (
            <g key={mes}>
              <rect
                x={`${(mes - 1) * ancho + 0.6}%`}
                y={ALTO_BARRAS - alto}
                width={`${ancho - 1.2}%`}
                height={alto}
                rx="2"
                className={enPunta ? "fill-primary" : "fill-primary-ramp-2"}
              />
              <text
                x={`${(mes - 0.5) * ancho}%`}
                y={ALTO_BARRAS + 15}
                textAnchor="middle"
                className={cn("text-tf-micro", enPunta ? "fill-foreground font-semibold" : "fill-muted-foreground")}
              >
                {nombreDelMes(mes)[0].toUpperCase()}
              </text>
            </g>
          );
        })}
      </svg>
    </section>
  );
}

/**
 * Cómo contrata un órgano: quién le gana, cuándo publica y qué suele pedir. De uno en uno
 * cuando el cliente tiene varios: sumarlos aquí sería un agregado que la API no dio
 * (ADR-014).
 */
export function ComoContrata({ cliente, organos }: { cliente: string; organos: readonly OrganoCifras[] }) {
  const [elegido, setElegido] = React.useState<string>();
  // Si el elegido deja de ser del cliente, se vuelve al primero.
  const organo = (organos.find((o) => o.organo === elegido) ?? organos[0]).organo;
  const { data, isPending, error, refetch } = useContratacionOrgano(organo);

  return (
    <section aria-labelledby="como-contrata">
      <Panel className="text-tf-body">
        <PanelTitle as="h2" id="como-contrata" title="Cómo contrata" />
        {organos.length > 1 && (
          <select
            aria-label="Órgano"
            value={organo}
            onChange={(event) => setElegido(event.target.value)}
            className="border-input bg-card text-tf-body mb-4 h-8 w-full rounded-md border px-2 max-md:h-11"
          >
            {organos.map((o) => (
              <option key={o.organo_norm} value={o.organo}>
                {/* «Aena. Dirección de Contratación», en la ficha de Aena: sobra el nombre. */}
                {o.organo.startsWith(`${cliente}. `) ? o.organo.slice(cliente.length + 2) : o.organo}
              </option>
            ))}
          </select>
        )}
        {error ? (
          <PanelError
            variant="inline"
            title="No se pudo cargar cómo contrata"
            error={error}
            onRetry={() => void refetch()}
          />
        ) : isPending ? (
          <PanelLoading height={320} />
        ) : (
          <div className="space-y-4">
            <QuienGana mayores={data.mayores_adjudicatarios ?? []} />
            <CuandoPublica
              meses={data.estacionalidad}
              destacar={(data.kpis?.total_licitaciones ?? 0) >= MINIMO_PARA_TENDENCIA}
            />
            {data.kpis && (
              <div className="border-divider border-t pt-4">
                <SenalesOrgano kpis={data.kpis} />
              </div>
            )}
            {(data.top_scored ?? []).length > 0 && (
              <div className="border-divider border-t pt-4">
                <MejorPuntuadas
                  items={data.top_scored ?? []}
                  truncado={data.ranking_truncado}
                  corte={data.ranking_corte}
                />
              </div>
            )}
          </div>
        )}
      </Panel>
    </section>
  );
}
