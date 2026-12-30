"use client";

/**
 * F4.2 — Resultado: qué se ganó, dónde y si vamos mejor o peor.
 *
 * El orden es el de la lectura de un lunes: las cuatro cifras con su periodo
 * anterior; si llegamos al objetivo del año; dónde ganamos (cuatro cortes); por
 * qué perdemos y nos retiramos, junto a si aciertan el Radar y las
 * probabilidades; y lo que falta por registrar.
 *
 * Lo que viene —el reparto por trimestre del valor ponderado— no se pinta
 * aquí: vive en Oportunidades › Rendimiento, con el mismo cálculo
 * (`_valor_ponderado` de los dos endpoints) y sus supuestos. Allí lo ve
 * cualquier miembro, que es quien mueve las oportunidades; aquí solo entra un
 * owner o un admin, y repetirlo era mantener dos dibujos del mismo dato. La
 * cifra sigue en su tarjeta, con un enlace al reparto.
 *
 * Tres estados de base, en vez de un hueco por panel:
 * - **Sin base en el histórico** (`cierres_historico < n_minimo`): un único
 *   aviso con las presentadas sin resultado y lo que la empresa ya ganó según
 *   las adjudicaciones publicadas a su NIF. Las cifras de pipeline y el
 *   objetivo sí se enseñan —no dependen de los cierres—.
 * - **Sin base en el periodo** pero sí en el histórico: lo dice y ofrece el
 *   histórico, en vez de cuatro cortes vacíos.
 * - Con base: la pantalla entera.
 */
import Link from "next/link";

import { Panel, PanelError, PanelTitle } from "@/components/console/panel";
import { PeriodoSelector } from "@/components/console/periodo-selector";
import { Button } from "@/components/ui/button";
import type { OrganizacionActiva } from "@/hooks/use-organization";
import { ApiError } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { etiquetaMotivo } from "@/lib/motivos-perdida";
import { etiquetaPeriodo } from "@/lib/periodo";
import { formatDate, formatNumber } from "@/lib/utils";
import { useCuadroDireccion } from "../_hooks/use-cuadro-direccion";
import { CortesDireccion } from "./cortes-direccion";
import { DireccionEsqueleto } from "./direccion-esqueleto";
import { HistorialPublico } from "./historial-publico";
import { ObjetivoDireccion } from "./objetivo-direccion";
import { PendientesResultado, PocosCierresEnVentana, SinBaseDireccion } from "./pendientes-direccion";
import { PerdidasDireccion } from "./perdidas-direccion";
import { ProbabilidadesDireccion } from "./probabilidades-direccion";
import { RadarDireccion } from "./radar-direccion";
import { SinPermisoDireccion } from "./sin-permiso";
import { TarjetasDireccion, type EnlaceTarjeta } from "./tarjetas-direccion";

type Cuadro = Schemas["CuadroDireccion"];

/**
 * El desglose del valor ponderado, en la pantalla que lo pinta. Sin `periodo`:
 * Rendimiento entra en el histórico, la misma foto de hoy que esta tarjeta.
 */
const ENLACES_TARJETA: Partial<Record<string, EnlaceTarjeta>> = {
  valor_ponderado: { href: "/oportunidades?vista=rendimiento", texto: "Reparto por trimestre en Rendimiento" },
};

/** «Cierres desde el 9 oct 2025 · frente al mismo periodo de hace un año». */
function Ventana({ cuadro }: { cuadro: Cuadro | undefined }) {
  if (!cuadro?.periodo_desde) {
    return <>Cierres de todo el histórico, sin periodo con el que comparar</>;
  }
  const desde = formatDate(cuadro.periodo_desde);
  const hasta = cuadro.periodo_hasta ? formatDate(cuadro.periodo_hasta) : "hoy";
  return (
    <>
      Cierres del {desde} a {hasta}
      {cuadro.anterior_desde ? " · frente al mismo periodo de hace un año" : null}
    </>
  );
}

const euros = (valor: number) => `${formatNumber(valor, "es-ES", { decimales: 2 })} €`;

function Preventa({ cuadro }: { cuadro: Cuadro }) {
  const p = cuadro.preventa;
  if (!p) return null;
  return (
    <Panel>
      <PanelTitle as="h2" title="Preventa y resultado" hint={`Altas del periodo: ${formatNumber(p.oportunidades)}`} />
      <dl className="text-tf-meta tf-tnum grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <dt className="text-muted-foreground">Hasta la decisión · mediana de {p.decisiones}</dt>
          <dd>
            {p.horas_hasta_decision == null
              ? "Sin base suficiente"
              : `${formatNumber(p.horas_hasta_decision, "es-ES", { decimales: 1 })} h`}
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">
            Horas de preventa · {p.con_horas} de {p.oportunidades}
          </dt>
          <dd>{p.horas == null ? "Sin registro" : `${formatNumber(p.horas, "es-ES", { decimales: 2 })} h`}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">
            Coste de preventa · {p.con_coste} de {p.oportunidades}
          </dt>
          <dd>{p.coste_eur == null ? "Sin registro" : euros(p.coste_eur)}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">
            Margen de ejecución · {p.con_margen} de {p.ganadas} ganadas
          </dt>
          <dd>{p.margen_ejecucion_eur == null ? "Sin registro" : euros(p.margen_ejecucion_eur)}</dd>
        </div>
      </dl>
      <p className="text-tf-meta mt-3">
        {p.saldo_eur == null
          ? "Para calcular el saldo, cierra todas las oportunidades y registra la preventa y los costes reales de los contratos ganados."
          : `Saldo: ${euros(p.saldo_eur)}. Adjudicaciones menos ejecución y preventa de todo el grupo.`}{" "}
        {/* Aquí y no en el `hint` del título, que en el móvil se recorta. */}
        Importes sin IVA.
      </p>
      <p className="text-tf-meta mt-1">
        Margen de ejecución ponderado hoy, con las probabilidades de etapa del pipeline y sin descontar la preventa:{" "}
        {cuadro.margen_ponderado_eur == null ? "sin datos suficientes" : euros(cuadro.margen_ponderado_eur)} (
        {cuadro.con_margen_ponderado ?? 0} de {cuadro.ofertas_abiertas ?? 0} ofertas abiertas con costes).
      </p>
      {cuadro.retrospectiva?.length ? (
        <details className="text-tf-meta mt-3">
          <summary className="cursor-pointer py-2 font-medium">
            Revisar victorias y derrotas · últimos {cuadro.retrospectiva.length} cierres del periodo
          </summary>
          <ol className="divide-divider divide-y">
            {cuadro.retrospectiva.map((c) => (
              <li key={c.pursuit_id} className="py-2 break-words">
                <Link className="text-primary underline" href={`/oportunidades/${c.pursuit_id}`}>
                  {c.titulo}
                </Link>
                <p>
                  {c.ganada ? "Ganada" : "Perdida"}
                  {c.motivo && ` · ${etiquetaMotivo(c.motivo)}`} · Adjudicatario: {c.adjudicatarios ?? "sin publicar"}
                </p>
                <p>
                  Oferta: {c.oferta_eur == null ? "sin dato" : euros(c.oferta_eur)} · Preventa:{" "}
                  {c.preventa_eur == null ? "sin dato" : euros(c.preventa_eur)} · Saldo:{" "}
                  {c.saldo_eur == null ? "incompleto" : euros(c.saldo_eur)}
                </p>
              </li>
            ))}
          </ol>
          <p className="text-muted-foreground">
            Abre la oportunidad para contrastar las diferencias por criterio cuando haya acta. En las pérdidas, el saldo
            descuenta solo la preventa registrada.
          </p>
        </details>
      ) : null}
      {cuadro.recomendaciones?.length ? (
        <div className="border-divider-subtle text-tf-meta mt-3 border-t pt-3">
          <h3 className="font-medium">Ajustes para revisar con el equipo</h3>
          <ul className="mt-1 list-disc pl-5">
            {cuadro.recomendaciones.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
          <Link className="text-primary hover:underline" href="/mi-perfil">
            Revisar perfil y pesos del Radar
          </Link>
        </div>
      ) : null}
    </Panel>
  );
}

function Contenido({ cuadro, onVerHistorico }: { cuadro: Cuadro; onVerHistorico: () => void }) {
  const minimo = cuadro.n_minimo ?? 5;
  const sinBaseHistorica = (cuadro.cierres_historico ?? 0) < minimo;
  const sinBaseVentana = !sinBaseHistorica && (cuadro.cierres ?? 0) < minimo;
  const tarjetas = cuadro.tarjetas ?? [];
  // La organización del cuadro y no la activa: la personal llega aquí resuelta.
  const objetivo = cuadro.objetivo ? (
    <ObjetivoDireccion objetivo={cuadro.objetivo} organizationId={cuadro.organization_id} />
  ) : null;

  if (sinBaseHistorica) {
    // Sólo la foto de hoy tiene algo que decir: el pipeline no depende de cierres.
    const pipeline = tarjetas.filter((tarjeta) => tarjeta.depende_del_periodo === false);
    return (
      <>
        <SinBaseDireccion cuadro={cuadro} />
        <PendientesResultado cuadro={cuadro} titulo="Lo que falta por registrar" />
        <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-2">
          <TarjetasDireccion tarjetas={pipeline} enlaces={ENLACES_TARJETA} />
          {objetivo}
        </div>
        {cuadro.historial_publico ? <HistorialPublico historial={cuadro.historial_publico} /> : null}
        {/* Retirarse o quedar desierta no suma cierres, pero es trabajo que se ve. */}
        {cuadro.retiradas > 0 || cuadro.desiertas > 0 ? <PerdidasDireccion cuadro={cuadro} /> : null}
      </>
    );
  }

  return (
    <>
      <TarjetasDireccion tarjetas={tarjetas} enlaces={ENLACES_TARJETA} />
      {objetivo}
      {sinBaseVentana ? (
        <PocosCierresEnVentana cuadro={cuadro} onVerHistorico={onVerHistorico} />
      ) : (
        <CortesDireccion cortes={cuadro.cortes ?? []} minimo={minimo} />
      )}
      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-2">
        <PerdidasDireccion cuadro={cuadro} />
        {/* Las dos preguntas sobre nuestras propias estimaciones, juntas. */}
        <div className="flex min-w-0 flex-col gap-6">
          <RadarDireccion cuadro={cuadro} />
          <ProbabilidadesDireccion etapas={cuadro.probabilidades_etapa ?? []} organizationId={cuadro.organization_id} />
        </div>
      </div>
      <PendientesResultado cuadro={cuadro} />
    </>
  );
}

export function ResultadoView({ organizationId }: { organizationId: OrganizacionActiva }) {
  const { periodo, cambiarPeriodo, data, isPending, isError, error, refetch, isPlaceholderData } =
    useCuadroDireccion(organizationId);

  if (isError) {
    // 403 es «tu rol no llega»; cualquier otro fallo es un fallo. Enseñarlo todo
    // como problema de permisos mandaba a un propietario a pelearse con un rol
    // correcto mientras la API estaba caída, y hacía invisible la caída.
    return error instanceof ApiError && error.status === 403 ? (
      <SinPermisoDireccion />
    ) : (
      <PanelError title="No se ha podido cargar Dirección" error={error} onRetry={() => void refetch()} />
    );
  }
  if (isPending) return <DireccionEsqueleto />;

  return (
    <div className="flex flex-col gap-6" aria-busy={isPlaceholderData || undefined}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-tf-meta text-muted-foreground">
          <span className="sr-only">{etiquetaPeriodo(periodo)}. </span>
          <span className="text-foreground font-medium">
            <Ventana cuadro={data} />
          </span>
          {" · "}
          <Link href="/oportunidades?vista=rendimiento" className="text-primary hover:underline">
            Embudo completo en Rendimiento
          </Link>
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <PeriodoSelector periodo={periodo} onChange={cambiarPeriodo} />
          <Button
            variant="outline"
            size="sm"
            disabled={isPlaceholderData}
            onClick={() => void import("../_lib/exportar-cuadro").then((modulo) => modulo.exportarCuadro(data))}
          >
            Exportar cuadro (CSV)
          </Button>
        </div>
      </div>
      <div className={isPlaceholderData ? "flex flex-col gap-6 opacity-60" : "flex flex-col gap-6"}>
        <Contenido cuadro={data} onVerHistorico={() => cambiarPeriodo("historico")} />
        <Preventa cuadro={data} />
      </div>
    </div>
  );
}
