"use client";

import Link from "next/link";
import { Aviso } from "@/components/console/aviso";
import { EnlaceIr, PanelEmpty, PanelError, ROTULO_DATO } from "@/components/console/panel";
import { EnlaceDeclararNif } from "@/components/enlace-declarar-nif";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { duracionLegible } from "@/components/ficha/ficha-fechas";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Badge } from "@/components/ui/badge";
import { cn, formatCompactCurrency, formatFechaExpediente, formatNumber } from "@/lib/utils";
import type { AdjudicacionSubcontrata, RadarSubcontratasConsola } from "../_hooks/use-radar-subcontratas";
import { RadarEsqueleto } from "./radar-esqueleto";

/** Lo que dicen el pliego y el anuncio, cada uno con su nombre: uno puede remitir al otro. */
function Subcontratar({ item }: { item: AdjudicacionSubcontrata }) {
  const dicho = [
    { fuente: "Pliego", texto: item.segun_pliego },
    { fuente: "Anuncio", texto: item.segun_anuncio },
  ].filter(({ texto }) => texto);
  return (
    <div className="min-w-0">
      <span className={ROTULO_DATO}>Sobre subcontratar</span>
      {dicho.length > 0 ? (
        dicho.map(({ fuente, texto }) => (
          // El anuncio más largo visto (247 caracteres) cabe; el pliego entero está en la ficha.
          <p key={fuente} className="text-tf-meta line-clamp-6">
            <span className="text-muted-foreground">{fuente}:</span> {texto}
          </p>
        ))
      ) : (
        <p className="text-tf-meta text-muted-foreground">No consta</p>
      )}
    </div>
  );
}

function Fila({ item }: { item: AdjudicacionSubcontrata }) {
  const duracion = duracionLegible(item.duracion_valor, item.duracion_unidad);
  return (
    <li
      className={cn(
        "border-divider-subtle relative flex flex-col gap-2 border-b px-4 py-3 transition-colors md:px-3.5",
        "hover:bg-primary-hover has-[a:focus-visible]:bg-primary-hover has-[a:active]:bg-primary-selected has-[a:active]:duration-0",
        "lg:grid lg:grid-cols-[minmax(0,13rem)_minmax(0,1fr)_minmax(0,20rem)_7rem] lg:gap-4",
      )}
    >
      {/* En capa, como en Próximas: la fila abre la ficha y el ganador tiene su propio enlace encima. */}
      <EnlaceFicha
        idExterno={item.id_externo}
        aria-label={item.titulo ?? item.id_externo}
        className="focus-visible:ring-ring absolute inset-0 focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset"
      />
      <div className="min-w-0">
        <span className={ROTULO_DATO}>Ganador</span>
        <p className="text-tf-body font-semibold">
          {item.empresa_id != null ? (
            <Link
              href={`/competencia/empresa/${item.empresa_id}`}
              className="diana-tactil text-primary relative z-10 underline-offset-4 hover:underline"
            >
              {item.empresa}
            </Link>
          ) : (
            item.empresa
          )}
          {item.es_ute && (
            <Badge variant="info" size="sm" className="ml-1.5 align-middle">
              UTE
            </Badge>
          )}
        </p>
      </div>

      <div className="min-w-0">
        <p className="text-tf-body line-clamp-2 font-medium">
          <TituloLicitacion titulo={item.titulo ?? "—"} />
        </p>
        <p className="text-tf-meta text-muted-foreground mt-0.5 line-clamp-2">
          {[item.organo_contratacion, item.ccaa].filter(Boolean).join(" · ") || "—"}
        </p>
      </div>

      <Subcontratar item={item} />

      <p className="flex flex-wrap items-baseline gap-x-2 lg:flex-col lg:items-end lg:gap-y-0.5">
        <span className="tf-tnum text-tf-body font-semibold">{formatCompactCurrency(item.importe)}</span>
        <span className="tf-tnum text-tf-meta text-muted-foreground">
          {formatFechaExpediente(item.fecha_adjudicacion)}
        </span>
        {duracion && <span className="text-tf-meta text-muted-foreground">{duracion}</span>}
      </p>
    </li>
  );
}

/**
 * Contratos grandes de tu perfil que acaba de ganar otra empresa, para ofrecerte como
 * subcontrata. Qué entra y en qué orden lo decide `GET /radar/subcontratas`; el importe
 * mínimo y los días que dice la cabecera son los que aplicó.
 */
export function RadarSubcontratas({ consola }: { consola: RadarSubcontratasConsola }) {
  const { data, isPending, error, refetch } = consola;

  if (error)
    return (
      <div className="min-h-0 flex-1 overflow-y-auto">
        <PanelError
          title="No se pudieron cargar las subcontratas"
          error={error}
          onRetry={() => void refetch()}
          className="mx-auto my-10 max-w-[560px]"
        />
      </div>
    );
  if (isPending || !data)
    return (
      <div role="status" aria-label="Cargando subcontratas" className="min-h-0 flex-1 overflow-hidden">
        <RadarEsqueleto barras={5} />
      </div>
    );
  if (data.terminos_perfil === 0)
    return (
      <div className="min-h-0 flex-1 overflow-y-auto">
        <PanelEmpty
          size="pagina"
          className="md:px-3.5"
          title="Tu perfil no dice qué buscas"
          hint="Añade una palabra o un CPV y aquí saldrán los contratos grandes de lo tuyo que acaba de ganar otra empresa."
          action={<EnlaceIr href="/mi-perfil">Completar Mi perfil</EnlaceIr>}
        />
      </div>
    );

  const { items, total, importe_minimo, dias } = data;
  return (
    <>
      <div className="border-divider flex-none border-b px-4 py-2.5 md:px-3.5">
        <p className="text-tf-meta text-muted-foreground max-w-[95ch]">
          Contratos de tu perfil de más de {formatNumber(importe_minimo)} € que ha ganado otra empresa en los últimos{" "}
          {dias} días: puede necesitar quien haga una parte. Tu importe máximo no cuenta aquí. Los acuerdos marco no
          salen, porque su importe es un techo.
          {total > items.length && <> Se muestran los {formatNumber(items.length)} más recientes.</>}
        </p>
      </div>
      {!data.identidad_conocida && (
        <Aviso variant="banda" role="note" action={<EnlaceDeclararNif />}>
          Sin el NIF de tu empresa no podemos apartar lo que ha ganado ella, sola o en UTE.
        </Aviso>
      )}
      <div className="bg-card relative min-h-0 flex-1 overflow-y-auto">
        {items.length === 0 ? (
          <PanelEmpty
            size="pagina"
            className="md:px-3.5"
            title="Ningún contrato grande de tu perfil en estos días"
            hint="Salen los que llevan una de tus palabras o tus CPV y son de donde trabajas."
            action={<EnlaceIr href="/mi-perfil">Cambiarlo en Mi perfil</EnlaceIr>}
          />
        ) : (
          <ul aria-label="Contratos ganados por otras empresas">
            {items.map((item) => (
              <Fila key={`${item.id_externo}-${item.empresa_id ?? item.empresa}`} item={item} />
            ))}
          </ul>
        )}
      </div>
    </>
  );
}
