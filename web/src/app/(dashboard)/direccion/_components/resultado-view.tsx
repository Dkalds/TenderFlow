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
 * Cuatro estados de base, en vez de un hueco por panel:
 * - **Sin ninguna oportunidad**, abierta o cerrada (`sinOportunidades`): la
 *   pantalla es un solo vacío (`direccion-vacia.tsx`), sin periodo ni CSV.
 * - **Sin base en el histórico** (`cierres_historico < n_minimo`): un único
 *   aviso con las presentadas sin resultado y lo que la empresa ya ganó según
 *   las adjudicaciones publicadas a su NIF. Las cifras de pipeline y el
 *   objetivo sí se enseñan —no dependen de los cierres—.
 * - **Sin base en el periodo** pero sí en el histórico: lo dice y ofrece el
 *   histórico, en vez de cuatro cortes vacíos.
 * - Con base: la pantalla entera.
 */
import dynamic from "next/dynamic";
import Link from "next/link";
import { Download } from "lucide-react";

import { Panel, PanelError, PanelLoading, PanelTitle, ROTULO_DATO } from "@/components/console/panel";
import { PeriodoSelector } from "@/components/console/periodo-selector";
import { Button } from "@/components/ui/button";
import type { OrganizacionActiva } from "@/hooks/use-organization";
import { ApiError } from "@/lib/api-client";
import type { Schemas } from "@/lib/api-types";
import { etiquetaMotivo } from "@/lib/motivos-perdida";
import { etiquetaPeriodo } from "@/lib/periodo";
import { formatNumber } from "@/lib/utils";
import { useCuadroDireccion } from "../_hooks/use-cuadro-direccion";
import { sinOportunidades } from "../_lib/sin-oportunidades";
import { AjustesSugeridos } from "./ajustes-sugeridos";
import { CortesDireccion } from "./cortes-direccion";
import { DireccionEsqueleto } from "./direccion-esqueleto";
import { ObjetivoDireccion } from "./objetivo-direccion";
import { PendientesResultado, PocosCierresEnVentana, SinBaseDireccion } from "./pendientes-direccion";
import { PerdidasDireccion } from "./perdidas-direccion";
import { SinPermisoDireccion } from "./sin-permiso";
import { TarjetasDireccion, type EnlaceTarjeta } from "./tarjetas-direccion";
import { TitularDireccion } from "./titular-direccion";

// Solo sale sin base de cierres.
const HistorialPublico = dynamic(() => import("./historial-publico").then((modulo) => modulo.HistorialPublico), {
  loading: () => <PanelLoading height={160} />,
});
const RadarDireccion = dynamic(() => import("./radar-direccion").then((modulo) => modulo.RadarDireccion), {
  loading: () => <PanelLoading height={260} />,
});
const ProbabilidadesDireccion = dynamic(
  () => import("./probabilidades-direccion").then((modulo) => modulo.ProbabilidadesDireccion),
  { loading: () => <PanelLoading height={260} /> },
);
const DireccionVacia = dynamic(() => import("./direccion-vacia").then((modulo) => modulo.DireccionVacia), {
  loading: () => <DireccionEsqueleto />,
});

type Cuadro = Schemas["CuadroDireccion"];

/**
 * El desglose del valor ponderado, en la pantalla que lo pinta. Sin `periodo`:
 * Rendimiento entra en el histórico, la misma foto de hoy que esta tarjeta.
 */
const REPARTO: EnlaceTarjeta = {
  href: "/oportunidades?vista=rendimiento",
  texto: "Reparto por trimestre en Rendimiento",
};
/** Donde se pone importe a las que no cuentan. Sin prometer solo esas: el tablero no las filtra. */
const TABLERO: EnlaceTarjeta = { href: "/oportunidades", texto: "Abrir el tablero de Oportunidades" };

const euros = (valor: number) => `${formatNumber(valor, "es-ES", { decimales: 2 })} €`;

/** Sin registrar no compite con las cifras que sí están. */
function DatoPreventa({
  rotulo,
  valor,
  vacio = "Sin registro",
}: {
  rotulo: string;
  valor: string | null;
  vacio?: string;
}) {
  return (
    <div className="bg-card min-w-0 px-4 py-3 md:px-5">
      <dt className={ROTULO_DATO}>{rotulo}</dt>
      <dd
        className={
          valor == null
            ? "text-tf-body text-muted-foreground mt-1.5"
            : "font-display tf-tnum text-tf-title mt-0.5 font-semibold"
        }
      >
        {valor ?? vacio}
      </dd>
    </div>
  );
}

function Preventa({ cuadro }: { cuadro: Cuadro }) {
  const p = cuadro.preventa;
  if (!p) return null;
  return (
    <Panel>
      <PanelTitle as="h2" title="Preventa y resultado" hint={`Altas del periodo: ${formatNumber(p.oportunidades)}`} />
      {/* Sin caja propia: la tira va dentro del panel, separada por filetes. */}
      <dl className="border-divider bg-divider -mx-4 grid gap-px border-y sm:grid-cols-2 md:-mx-5 lg:grid-cols-4">
        <DatoPreventa
          rotulo={`Hasta la decisión · mediana de ${p.decisiones}`}
          valor={
            p.horas_hasta_decision == null
              ? null
              : `${formatNumber(p.horas_hasta_decision, "es-ES", { decimales: 1 })} h`
          }
          vacio="Sin base suficiente"
        />
        <DatoPreventa
          rotulo={`Horas de preventa · ${p.con_horas} de ${p.oportunidades}`}
          valor={p.horas == null ? null : `${formatNumber(p.horas, "es-ES", { decimales: 2 })} h`}
        />
        <DatoPreventa
          rotulo={`Coste de preventa · ${p.con_coste} de ${p.oportunidades}`}
          valor={p.coste_eur == null ? null : euros(p.coste_eur)}
        />
        <DatoPreventa
          rotulo={`Margen de ejecución · ${p.con_margen} de ${p.ganadas} ganadas`}
          valor={p.margen_ejecucion_eur == null ? null : euros(p.margen_ejecucion_eur)}
        />
      </dl>
      <p className="text-tf-body mt-4 max-w-[80ch]">
        {p.saldo_eur == null
          ? "Para calcular el saldo, cierra todas las oportunidades y registra la preventa y los costes reales de los contratos ganados."
          : `Saldo: ${euros(p.saldo_eur)}. Adjudicaciones menos ejecución y preventa de todo el grupo.`}{" "}
        {/* Aquí y no en el `hint` del título, que en el móvil se recorta. */}
        Importes sin IVA.
      </p>
      <p className="text-tf-meta text-muted-foreground mt-1.5 max-w-[80ch]">
        Margen de ejecución ponderado hoy, con las probabilidades de etapa del pipeline y sin descontar la preventa:{" "}
        {cuadro.margen_ponderado_eur == null ? "sin datos suficientes" : euros(cuadro.margen_ponderado_eur)} (
        {cuadro.con_margen_ponderado ?? 0} de {cuadro.ofertas_abiertas ?? 0} ofertas abiertas con costes).
      </p>
      {cuadro.retrospectiva?.length ? (
        <details className="text-tf-body mt-3">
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
          <p className="text-muted-foreground max-w-[80ch]">
            Abre la oportunidad para contrastar las diferencias por criterio cuando haya acta. En las pérdidas, el saldo
            descuenta solo la preventa registrada.
          </p>
        </details>
      ) : null}
      {cuadro.recomendaciones?.length ? (
        <div className="border-divider-subtle text-tf-meta mt-3 border-t pt-3">
          <h3 className="font-medium">Ajustes para revisar con el equipo</h3>
          <AjustesSugeridos recomendaciones={cuadro.recomendaciones} />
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
  const enlaces = { valor_ponderado: cuadro.pipeline_sin_importe ? [TABLERO, REPARTO] : [REPARTO] };
  // La organización del cuadro y no la activa: la personal llega aquí resuelta.
  const objetivo = cuadro.objetivo ? (
    <ObjetivoDireccion objetivo={cuadro.objetivo} organizationId={cuadro.organization_id} />
  ) : null;

  if (sinBaseHistorica) {
    // Sólo la foto de hoy tiene algo que decir: el pipeline no depende de cierres.
    const pipeline = tarjetas.filter((tarjeta) => tarjeta.depende_del_periodo === false);
    // Primero las cifras que hay; el aviso de lo que falta, debajo y con su lista al lado.
    return (
      <>
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <TarjetasDireccion tarjetas={pipeline} enlaces={enlaces} />
          {objetivo}
        </div>
        <div className={cuadro.pendientes_resultado ? "grid grid-cols-1 gap-4 lg:grid-cols-2" : "grid grid-cols-1"}>
          <SinBaseDireccion cuadro={cuadro} />
          <PendientesResultado cuadro={cuadro} titulo="Lo que falta por registrar" />
        </div>
        {cuadro.historial_publico ? (
          <HistorialPublico historial={cuadro.historial_publico} organizationId={cuadro.organization_id} />
        ) : null}
        {/* Retirarse o quedar desierta no suma cierres, pero es trabajo que se ve. */}
        {cuadro.retiradas > 0 || cuadro.desiertas > 0 ? <PerdidasDireccion cuadro={cuadro} /> : null}
      </>
    );
  }

  return (
    <>
      <TarjetasDireccion tarjetas={tarjetas} enlaces={enlaces} />
      {objetivo}
      {sinBaseVentana ? (
        <PocosCierresEnVentana cuadro={cuadro} onVerHistorico={onVerHistorico} />
      ) : (
        <CortesDireccion cortes={cuadro.cortes ?? []} minimo={minimo} />
      )}
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
        <div className="flex min-w-0 flex-col gap-4">
          <PerdidasDireccion cuadro={cuadro} />
          <PendientesResultado cuadro={cuadro} />
        </div>
        {/* Las dos preguntas sobre nuestras propias estimaciones, juntas. */}
        <div className="flex min-w-0 flex-col gap-4">
          <RadarDireccion cuadro={cuadro} />
          <ProbabilidadesDireccion etapas={cuadro.probabilidades_etapa ?? []} organizationId={cuadro.organization_id} />
        </div>
      </div>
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
  if (sinOportunidades(data)) return <DireccionVacia cuadro={data} />;

  return (
    <div className="flex flex-col gap-6" aria-busy={isPlaceholderData || undefined}>
      <TitularDireccion
        cuadro={data}
        mandos={
          <>
            <PeriodoSelector periodo={periodo} onChange={cambiarPeriodo} />
            <Button
              variant="ghost"
              size="sm"
              disabled={isPlaceholderData}
              onClick={() => void import("../_lib/exportar-cuadro").then((modulo) => modulo.exportarCuadro(data))}
            >
              <Download aria-hidden="true" />
              Exportar cuadro (CSV)
            </Button>
          </>
        }
      >
        <span className="sr-only">. {etiquetaPeriodo(periodo)}</span>
        {" · "}
        <Link href="/oportunidades?vista=rendimiento" className="text-primary font-medium hover:underline">
          Embudo completo en Rendimiento
        </Link>
      </TitularDireccion>
      <div className={isPlaceholderData ? "flex flex-col gap-6 opacity-60" : "flex flex-col gap-6"}>
        <Contenido cuadro={data} onVerHistorico={() => cambiarPeriodo("historico")} />
        <Preventa cuadro={data} />
      </div>
    </div>
  );
}
