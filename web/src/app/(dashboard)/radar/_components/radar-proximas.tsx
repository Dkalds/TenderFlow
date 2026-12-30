"use client";

import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { PanelEmpty, PanelError, ROTULO_DATO } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { GlosarioHint } from "@/components/ui/glosario-hint";
import { estadoLabel } from "@/lib/estados";
import { formatCompactCurrency, formatFechaExpediente, cn } from "@/lib/utils";
import type { RadarProxima, RadarProximasConsola } from "../_hooks/use-radar-proximas";
import { RadarEsqueleto } from "./radar-esqueleto";

/**
 * Bandeja «Próximas» (T5) — lo que se va a comprar y todavía no se puede ofertar.
 *
 * Universo: `PRE` (anuncio previo) y `CPM` (consulta preliminar) **abiertos**,
 * los dos códigos que normalizó la migración `v91`. El filtro, el orden y los
 * dos denominadores los resuelve `GET /radar/proximas`; aquí no se agrupa, no
 * se ordena y no se completa nada (ADR-014).
 *
 * Por qué no es una `RadarLista` más
 * ----------------------------------
 * Estas filas **no tienen score ni plazo**. El ranking del Radar puntúa
 * expedientes con fecha límite viva, y un anuncio previo no tiene a qué
 * presentarse todavía: pintarle un score obligaría a inventar la dimensión que
 * falta, y una columna «Plazo» vacía en todas las filas sería peor que no
 * tenerla. Tampoco hay triaje (seguir / descartar / abrir oportunidad): las tres
 * acciones sellan el score que el usuario tenía delante, y aquí no hay ninguno.
 * Lo que sí hay es la ficha completa, a un clic.
 *
 * Vacía es el caso normal
 * -----------------------
 * El spike de T5 midió el feed vivo de PLACSP y el anuncio previo es residual;
 * la consulta preliminar ni siquiera es un estado de esa sindicación —entra por
 * las plataformas autonómicas—. Por eso el estado vacío **explica qué es una
 * próxima y por qué hay tan pocas** en vez de decir «no hay resultados», que en
 * una consola de datos se lee como una avería.
 */

/** La fecha prevista, o el hueco declarado. Nunca una estimación. */
function FechaPrevista({ iso }: { iso: string | null | undefined }) {
  if (!iso) {
    return <span className="text-tf-micro text-muted-foreground font-medium">Sin fecha</span>;
  }
  return <span className="tf-tnum text-tf-meta text-foreground font-semibold">{formatFechaExpediente(iso)}</span>;
}

function ProximaFila({ item }: { item: RadarProxima }) {
  const codigo = item.estado?.trim() ?? "";
  // La mono solo para los códigos (expediente y CPV); la comunidad es una palabra.
  const codigos = [item.id_externo, item.cpv ? `CPV ${item.cpv}` : null].filter(Boolean).join(" · ");

  return (
    <div
      className={cn(
        "border-divider-subtle relative flex flex-col gap-2 border-b px-4 py-3 transition-colors md:px-3.5",
        "hover:bg-primary-hover has-[a:focus-visible]:bg-primary-hover has-[a:active]:bg-primary-selected has-[a:active]:duration-0",
        "lg:grid lg:grid-cols-[132px_1fr_176px_108px_120px] lg:items-center lg:gap-3 lg:px-3.5 lg:py-2.5",
      )}
    >
      {/* El enlace va EN CAPA, hermano del «?» del glosario: con la fila
          entera como enlace, el «?» era un botón dentro de un `<a>` y tocarlo
          abría la ficha. El «?» sube con `relative z-10`. */}
      <EnlaceFicha
        idExterno={item.id_externo}
        aria-label={item.titulo ?? item.id_externo}
        className="focus-visible:ring-ring absolute inset-0 focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset"
      />
      <span className="relative z-10 flex flex-none items-center gap-1.5">
        <Badge variant="info" size="sm">
          {estadoLabel(codigo) || "—"}
        </Badge>
        {/* La etiqueta dice el nombre; el glosario dice si puedes hacer algo
            con ella. «Consulta preliminar» no le explica a nadie que
            participar no compromete a ofertar. */}
        <GlosarioHint termino={codigo} />
      </span>

      <span className="min-w-0">
        <span className="text-tf-body line-clamp-2 block font-medium lg:line-clamp-1">{item.titulo ?? "—"}</span>
        <span className="text-tf-micro text-muted-foreground mt-0.5 block truncate">
          <span className="font-mono">{codigos}</span>
          {item.ccaa ? <> · {item.ccaa}</> : null}
        </span>
      </span>

      <span className="text-tf-meta text-muted-foreground min-w-0 truncate">{item.organo_contratacion ?? "—"}</span>

      <span className="tf-tnum text-tf-body font-semibold lg:text-right">{formatCompactCurrency(item.importe)}</span>

      <span className="flex items-baseline gap-1.5 lg:flex-col lg:items-end lg:gap-0.5">
        <span className={ROTULO_DATO}>Prevista</span>
        <FechaPrevista iso={item.fecha_prevista} />
      </span>
    </div>
  );
}

/**
 * Cabecera de la bandeja: qué se está mirando y con qué cobertura.
 *
 * La proporción «X de Y con fecha prevista» viene entera del backend —los dos
 * números son del universo, no de las filas servidas— y por eso se puede
 * enseñar. Calcularla contando los `fecha_prevista` de la página sería exactamente
 * el anti-patrón de ADR-014: un porcentaje sobre un denominador equivocado.
 */
function ProximasCabecera({ consola }: { consola: RadarProximasConsola }) {
  const { total, conFechaPrevista, truncadas, estados } = consola;

  return (
    <div className="border-divider flex-none border-b px-4 py-2.5 md:px-3.5">
      <p className="text-tf-meta text-muted-foreground">
        Compras que el órgano ya ha anunciado y que{" "}
        <strong className="font-semibold">todavía no han salido a licitación</strong>: aún no hay plazo al que
        presentarse, pero sirve para llegar antes al pliego.
        {/* Los estados que definen la bandeja llegan con la respuesta y se
            enseñan tal cual: la pantalla no da por hecho cuáles son, y si
            cambian, esta línea cambia con ellos. */}
        {estados.length > 0 && (
          <>
            {" "}
            Estados:{" "}
            <span className="text-foreground font-medium">
              {estados.map((codigo) => estadoLabel(codigo)).join(" · ")}
            </span>
            , solo abiertos.
          </>
        )}
      </p>
      {total != null && total > 0 && conFechaPrevista != null && (
        <p className="text-tf-micro text-muted-foreground mt-1">
          <span className="tf-tnum">
            {conFechaPrevista} de {total}
          </span>{" "}
          traen fecha prevista publicada; el resto salen «sin fecha». Es la fecha de inicio previsto del contrato, la
          única que se publica antes del pliego, y no se estima cuando falta.
          {truncadas > 0 && <> Se muestran las {total - truncadas} primeras.</>}
        </p>
      )}
    </div>
  );
}

/**
 * Estado vacío. No dice «no hay resultados»: dice qué es una próxima y por qué
 * casi nunca hay ninguna, que es la verdad del dato y no un fallo de carga.
 *
 * Sin cifras: el 0,14 % que midió el spike es una medición de una muestra
 * concreta del feed, no un dato vivo de esta pantalla, y pintarlo aquí sería
 * hardcodear analítica que el backend no ha dado (invariante 3 de
 * `web/AGENTS.md`).
 */
function ProximasVacia({ onVerBandeja }: { onVerBandeja: () => void }) {
  return (
    <PanelEmpty
      size="pagina"
      className="md:px-3.5"
      title="Ninguna compra anunciada por ahora"
      hint="Anunciar una compra antes del pliego es voluntario para el órgano, y las consultas preliminares llegan sobre todo de las plataformas autonómicas. Que esta bandeja esté vacía es lo habitual, no un fallo de carga."
      action={
        <Button type="button" variant="outline" size="sm" onClick={onVerBandeja}>
          Ver las licitaciones abiertas
        </Button>
      }
    />
  );
}

export function RadarProximas({ consola, onVerBandeja }: { consola: RadarProximasConsola; onVerBandeja: () => void }) {
  const { items, isLoading, error, refetch } = consola;

  return (
    <>
      <ProximasCabecera consola={consola} />
      <div data-slot="radar-proximas" className="bg-card relative min-h-0 flex-1 overflow-y-auto">
        {error ? (
          <PanelError
            title="No se pudieron cargar las próximas"
            error={error}
            onRetry={refetch}
            className="mx-auto my-10 max-w-[560px]"
          />
        ) : isLoading ? (
          <RadarEsqueleto barras={5} />
        ) : items.length === 0 ? (
          <ProximasVacia onVerBandeja={onVerBandeja} />
        ) : (
          items.map((item) => <ProximaFila key={item.id_externo} item={item} />)
        )}
      </div>
    </>
  );
}
