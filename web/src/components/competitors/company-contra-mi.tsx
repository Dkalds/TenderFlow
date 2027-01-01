"use client";

/**
 * F3.2 — «Contra mí»: los expedientes en los que nos cruzamos con este
 * competidor y cómo acabó cada uno.
 *
 * El perfil de empresa cuenta lo que esa empresa gana y no sabe nada de
 * nosotros. Esta pestaña cruza las oportunidades **presentadas** del equipo con
 * las adjudicaciones observadas (`GET /competitive/empresas/{key}/contra-mi`) y
 * enseña, por expediente, el resultado que el backend puede afirmar:
 *
 * - `ellos_ganaron` sólo cuando el adjudicatario observado **es** este
 *   competidor.
 * - `perdimos` cuando cerramos perdido y el adjudicatario es otro o no consta:
 *   no se le atribuye a este rival una victoria que quizá fue de un tercero.
 * - `ganamos` y `sin_resolver`, tal cual.
 *
 * Una fila con `contradiccion` es un cierre `lost` cuyo adjudicatario observado
 * es nuestra propia empresa: el backend la deja `sin_resolver` y la pestaña la
 * señala y cuenta aparte (`contradicciones`) para que alguien revise el cierre.
 *
 * Con `sin_nif_propio` el backend avisa de que no sabe cuál es nuestra empresa
 * en el maestro; la pestaña lo dice y manda a declararlo en Equipo, porque sin
 * ese aviso un historial lleno de «perdimos» parecería un rival invencible.
 *
 * Cuando la ficha suma varias identidades del maestro, la pestaña manda el
 * grupo entero (`empresa_ids`), como el perfil y el listado: lo que gana
 * cualquiera de ellas es una victoria de este competidor. Que cruzó el grupo lo
 * dice `claves`, que declara el backend: la pestaña no lo afirma por su cuenta.
 *
 * Las bajas llegan en tanto por uno, sobre el presupuesto sin IVA del lote o del
 * expediente, y `null` cuando falta un dato: la fila dice si es nuestro precio o
 * ese presupuesto en vez de dejar la celda en blanco.
 */

import * as React from "react";
import { EnlaceDeclararNif } from "@/components/enlace-declarar-nif";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { Aviso, PanelEmpty, PanelError, PanelLoading } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Pista } from "@/components/ui/pista";
import { useBatallasContraMi } from "@/hooks/use-empresa-competencia";
import type { Schemas } from "@/lib/api-types";
import { nombreCortoOrgano } from "@/lib/organo";
import { cn, EMPTY, formatCurrency, formatPercent } from "@/lib/utils";

import { Grupo } from "@/app/(dashboard)/competencia/_components/competidores/controles-marco";
import { CABECERA, CELDA, PAPEL } from "@/app/(dashboard)/competencia/_components/competidores/piezas";
import { titularContraMi } from "@/app/(dashboard)/competencia/_lib/analisis";
import { diaCorto } from "@/app/(dashboard)/competencia/_lib/tramo";

import { CompanyBanda } from "./company-banda";

type Batalla = Schemas["Batalla"];
type ResultadoBatalla = Batalla["resultado"];

/** Ventanas ofrecidas. El backend admite 1-120 meses; 24 es su defecto. */
const OPCIONES_VENTANA = (["12", "24", "36"] as const).map((value) => ({ value, label: `${value} meses` }));

/** Etiqueta y tono de cada resultado: los tintes /10 de la casa, vía `Badge`. */
export const RESULTADO_BATALLA: Record<
  ResultadoBatalla,
  { label: string; variant: "success" | "destructive" | "warning" | "neutral" }
> = {
  ganamos: { label: "Ganamos", variant: "success" },
  ellos_ganaron: { label: "Ganaron ellos", variant: "destructive" },
  perdimos: { label: "Perdimos", variant: "warning" },
  sin_resolver: { label: "Sin resolver", variant: "neutral" },
};

const baja = (valor: number | null | undefined) => (valor == null ? EMPTY : formatPercent(valor * 100));

export function CompanyContraMi({
  empresaKey,
  empresaIds,
}: {
  empresaKey: string;
  /** Todas las identidades que suma la ficha, la de `empresaKey` incluida. */
  empresaIds?: readonly number[];
}) {
  const [meses, setMeses] = React.useState<"12" | "24" | "36">("24");
  const { data, isPending, error, refetch } = useBatallasContraMi(empresaKey, Number(meses), empresaIds);
  const identidades = data?.claves?.length ?? 0;
  const batallas = data?.batallas ?? [];
  const contradicciones = data?.contradicciones ?? 0;

  return (
    <>
      <CompanyBanda
        titular={data ? titularContraMi(data) : error ? ["Los concursos en los que coincides", null] : null}
      >
        <div className="flex">
          <Grupo etiqueta="Ventana hacia atrás" opciones={OPCIONES_VENTANA} valor={meses} onCambiar={setMeses} />
        </div>
        {data && data.n > 0 ? <p className="text-tf-body text-rail-foreground">{detalle(data)}</p> : null}
        {identidades > 1 && (
          <p className="text-tf-body text-rail-muted">
            Cruza las {identidades} identidades del maestro que suma esta ficha.
          </p>
        )}
      </CompanyBanda>

      <div className="space-y-3 px-4 pt-6 pb-14 md:px-6">
        {isPending ? (
          <PanelLoading height={200} />
        ) : error || !data ? (
          <PanelError
            title="No se pudo cargar el historial contra este competidor"
            error={error ?? undefined}
            onRetry={() => void refetch()}
            height={200}
          />
        ) : (
          <>
            {data.sin_nif_propio && (
              <Aviso tone="info" role="note" action={<EnlaceDeclararNif />}>
                Tu organización no ha declarado su NIF, así que no sabemos cuál es tu empresa entre los adjudicatarios:
                de un cierre perdido solo se puede afirmar que tu equipo perdió, no quién ganó.
              </Aviso>
            )}

            {contradicciones > 0 && (
              <Aviso tone="warning" role="note">
                {contradicciones === 1
                  ? "Un expediente cerrado como perdido aparece adjudicado al NIF de tu organización."
                  : `${contradicciones} expedientes cerrados como perdidos aparecen adjudicados al NIF de tu organización.`}{" "}
                No se cuentan como derrota: revisa el cierre de la oportunidad o la adjudicación publicada.
              </Aviso>
            )}

            <div className={PAPEL}>
              {data.n === 0 ? (
                <PanelEmpty
                  title={`Ningún expediente en los ${data.ventana}`}
                  hint="Tu equipo no presentó oferta en ninguno en el que este competidor aparezca como adjudicatario."
                />
              ) : (
                <table className="tf-tnum w-full">
                  <caption className="sr-only">Concursos en los que tu equipo coincidió con este competidor</caption>
                  <thead className="max-lg:sr-only">
                    <tr className="border-border border-b">
                      {["Organismo", "Concurso", "Cómo acabó"].map((texto) => (
                        <th key={texto} scope="col" className={cn(CABECERA, "text-left")}>
                          {texto}
                        </th>
                      ))}
                      {["Tu baja", "Baja ganadora", "Adjudicación"].map((texto) => (
                        <th key={texto} scope="col" className={cn(CABECERA, "text-right")}>
                          {texto}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {batallas.map((batalla) => (
                      <Concurso key={batalla.licitacion_id} batalla={batalla} />
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </>
        )}
      </div>
    </>
  );
}

/** Lo que el titular no cuenta: de cuándo habla, lo que sigue abierto y los precios que faltan. */
function detalle({ ventana, batallas = [] }: Schemas["BatallasContraMi"]): string {
  const abiertos = batallas.filter((b) => b.resultado === "sin_resolver").length;
  const sinPrecio = batallas.filter((b) => b.precio_registrado === false).length;
  return [
    `En los ${ventana}`,
    abiertos ? `${abiertos} sin resolver` : null,
    sinPrecio ? `en ${sinPrecio} tu equipo no registró su precio` : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

/** En estrecho, el rótulo de la columna va delante de su cifra. */
function Rotulo({ children }: { children: string }) {
  return <span className="text-muted-foreground lg:hidden">{children} </span>;
}

function Concurso({ batalla }: { batalla: Batalla }) {
  const { label, variant } = RESULTADO_BATALLA[batalla.resultado];
  const organo = batalla.organo_contratacion;
  return (
    <tr className="border-divider border-b align-top last:border-0 max-lg:flex max-lg:flex-wrap max-lg:gap-x-4 max-lg:gap-y-1 max-lg:px-3 max-lg:py-3">
      <th scope="row" className={cn(CELDA, "text-left font-medium max-lg:flex-1 max-lg:p-0")}>
        <Pista contenido={organo}>
          <span className="line-clamp-2">{organo ? nombreCortoOrgano(organo) : "Sin organismo"}</span>
        </Pista>
      </th>
      <td className={cn(CELDA, "max-lg:order-1 max-lg:w-full max-lg:p-0")}>
        <EnlaceFicha
          idExterno={batalla.licitacion_id}
          className="decoration-muted-foreground/60 hover:decoration-foreground line-clamp-3 underline underline-offset-4 lg:line-clamp-2"
        >
          {batalla.titulo ?? batalla.licitacion_id}
        </EnlaceFicha>
        {batalla.importe != null && (
          <span className="text-tf-body text-muted-foreground mt-0.5 block">{formatCurrency(batalla.importe)}</span>
        )}
      </td>
      <td className={cn(CELDA, "max-lg:p-0")}>
        <Badge variant={variant} size="sm" className="whitespace-nowrap">
          {label}
        </Badge>
        {batalla.contradiccion && (
          <span className="text-tf-meta text-warning mt-1 block font-medium">
            Cerrado perdido, adjudicado a tu organización
          </span>
        )}
      </td>
      <td className={cn(CELDA, "max-lg:order-2 max-lg:p-0 lg:text-right")}>
        <Rotulo>Tu baja</Rotulo>
        {batalla.nuestra_baja == null ? (
          <span className="text-muted-foreground">
            {batalla.precio_registrado ? "Base sin IVA desconocida" : "Sin precio registrado"}
          </span>
        ) : (
          baja(batalla.nuestra_baja)
        )}
      </td>
      <td className={cn(CELDA, "max-lg:order-2 max-lg:p-0 lg:text-right")}>
        <Rotulo>Baja ganadora</Rotulo>
        {baja(batalla.baja_ganadora)}
      </td>
      <td className={cn(CELDA, "whitespace-nowrap max-lg:order-2 max-lg:p-0 lg:text-right")}>
        <Rotulo>Adjudicación</Rotulo>
        {batalla.fecha ? diaCorto(batalla.fecha) : EMPTY}
      </td>
    </tr>
  );
}
