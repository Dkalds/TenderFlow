"use client";

import * as React from "react";
import { ListaComparables } from "@/components/bajas-comparables";
import { Aviso, PanelEmpty, PanelError, SUPERFICIE_PANEL } from "@/components/console/panel";
import { PanelEsqueleto } from "@/components/pursuits/panel-esqueleto";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Pursuit } from "@/hooks/use-pursuits";
import { criteriosDeCohorte } from "@/lib/cohorte-precio";
import { cn, EMPTY, formatCurrency, formatPercent } from "@/lib/utils";
import type { Precio } from "../_hooks/use-precio";
import { mismoPrecio, nombreDeParada, type Parada } from "../_lib/precio";

const pct = (fraccion: number | null | undefined) => (fraccion == null ? EMPTY : formatPercent(fraccion * 100));

/** Por qué no hay precios de los que hablar. `null` cuando sí se pueden calcular. */
function motivoSinPrecios({ costes, escenarios, loteRetirado }: Precio, pursuit: Pursuit): string | null {
  if (loteRetirado) {
    return `El lote ${pursuit.lote_numero} ya no figura publicado. No hay presupuesto para calcular sus precios.`;
  }
  const presupuesto = costes.data?.presupuesto;
  const base = presupuesto?.base ?? escenarios.data?.tender_amount_base;
  if (!base || base === "sin_iva") return null;
  const de = pursuit.lote_numero ? `del lote ${pursuit.lote_numero}` : "del expediente";
  const cuanto = presupuesto?.importe_eur != null ? ` (${formatCurrency(presupuesto.importe_eur)})` : "";
  const duda = pursuit.offer_price_eur != null ? " Comprueba que tu oferta prevista no incluya IVA." : "";
  const porQue =
    base === "con_iva"
      ? `El presupuesto ${de}${cuanto} incluye IVA.`
      : base === "desconocido"
        ? `La fuente no dice si el presupuesto ${de}${cuanto} lleva IVA.`
        : `No consta el presupuesto ${de}.`;
  return `${porQue} Sin esa base no se calculan precios ni bajas.${duda}`;
}

/** De dónde salen los tres precios del mercado, y con qué muestra. */
function DeDondeSalen({ precio, conTecho }: { precio: Precio; conTecho: boolean }) {
  const { escenarios, acotar } = precio;
  const datos = escenarios.data;
  if (!datos) return null;
  const criterios = criteriosDeCohorte(datos.cohort);
  const techo = datos.scenarios?.find((uno) => uno.margen_implicito)?.margen_implicito;
  // La API acota solo si con esa competencia quedan comparables; si no, lo dice en `cohort`.
  const acotada = (datos.cohort ?? []).includes("competencia");
  return (
    <div className="border-divider-subtle text-tf-meta text-muted-foreground space-y-2 border-t px-4 py-3 text-pretty md:px-5">
      {datos.distribution ? (
        <p>
          <span className="text-foreground font-medium">
            Muestra {datos.sample_quality}: {datos.distribution.n}{" "}
            {datos.distribution.n === 1 ? "adjudicación" : "adjudicaciones"}.
          </span>{" "}
          {criterios.length > 0 ? `Comparables por: ${criterios.join(" · ")}.` : null}
        </p>
      ) : null}
      <ListaComparables datos={datos} />
      {datos.scenarios?.length ? (
        <p>
          {datos.scenarios
            .map(({ name, basis }) => `${nombreDeParada({ origenes: [name], baja: null })}: ${basis}`)
            .join(". ")}
          .
        </p>
      ) : null}
      {acotar.esperadas != null ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
          <Button
            type="button"
            size="sm"
            variant={acotar.puesto ? "secondary" : "outline"}
            aria-pressed={acotar.puesto}
            onClick={acotar.cambiar}
          >
            {acotar.puesto ? "Acotado" : "Acotar"} a la competencia esperada (~{acotar.esperadas} ofertas)
          </Button>
          {acotar.puesto && !escenarios.isPlaceholderData && !acotada ? (
            <p role="status">No hay bastantes adjudicaciones con esa competencia: los escenarios no la usan.</p>
          ) : null}
        </div>
      ) : null}
      {conTecho && techo ? (
        <p>
          Coste estimado {formatCurrency(techo.coste_estimado_eur)} con{" "}
          {techo.perfiles === 1 ? "1 perfil" : `${techo.perfiles} perfiles`}. {techo.fuente}
        </p>
      ) : null}
      <p>
        {datos.disclaimer}{" "}
        {datos.win_probability_gate?.available
          ? null
          : "Todavía no calculamos la probabilidad de ganar: hace falta un histórico de resultados propios y comprobar que acierta antes de publicarla."}
      </p>
    </div>
  );
}

/** Los mismos precios del río, uno por fila: lo que se baja y lo que queda. */
export function TablaPrecios({ precio, pursuit }: { precio: Precio; pursuit: Pursuit }) {
  const id = React.useId();
  const { escenarios, costes, paradas, parada, elegir } = precio;
  if (precio.cargando) return <PanelEsqueleto filas={5} />;

  const datos = escenarios.data;
  const motivo = motivoSinPrecios(precio, pursuit);
  const conCoste = costes.data?.resumen != null;
  const techoDe = ({ precio_eur }: Parada) =>
    datos?.scenarios?.find((uno) => mismoPrecio(uno.price_eur, precio_eur))?.margen_implicito;
  // Sin tu coste, lo más que se podría ganar con las tarifas que publica el pliego.
  const conTecho = !conCoste && paradas.some(techoDe);

  return (
    <section aria-labelledby={id} className={cn(SUPERFICIE_PANEL, "min-w-0")}>
      <div className="flex min-h-14 flex-wrap items-center gap-x-3 px-4 py-2 md:px-5">
        <h2 id={id} className="font-display text-tf-title font-semibold">
          Precio a precio
        </h2>
        {pursuit.lote_numero ? <p className="text-tf-meta text-muted-foreground">Lote {pursuit.lote_numero}</p> : null}
      </div>
      {motivo ? (
        <Aviso tone={precio.loteRetirado ? "info" : "warning"} role="note" className="mx-4 mb-4 md:mx-5">
          {motivo}
        </Aviso>
      ) : null}
      {escenarios.error ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar los escenarios de precio"
          error={escenarios.error}
          onRetry={() => void escenarios.refetch()}
          className="px-4 pb-4 md:px-5"
        />
      ) : null}
      {paradas.length > 0 ? (
        <div className={cn(escenarios.isPlaceholderData && "opacity-60")} aria-busy={escenarios.isPlaceholderData}>
          <Table aria-labelledby={id}>
            <TableHeader>
              <TableRow>
                <TableHead className="pl-4 md:pl-5">Precio</TableHead>
                <TableHead className="text-right">Baja</TableHead>
                <TableHead className="text-right">Sin IVA</TableHead>
                {conCoste || conTecho ? (
                  <TableHead className="pr-4 text-right md:pr-5">{conTecho ? "Margen techo" : "Margen"}</TableHead>
                ) : null}
              </TableRow>
            </TableHeader>
            <TableBody>
              {paradas.map((una) => {
                const techo = techoDe(una);
                const margen = conTecho ? techo?.margen_eur : una.margen_eur;
                const margenPct = conTecho ? techo?.margen_pct : una.margen_pct;
                return (
                  <TableRow key={una.clave} data-state={una === parada ? "selected" : undefined}>
                    <TableCell className="py-0 pl-2 md:pl-3">
                      <button
                        type="button"
                        aria-pressed={una === parada}
                        onClick={() => elegir(una)}
                        className="hover:text-primary min-h-11 w-full rounded-md px-2 py-1.5 text-left font-medium text-balance"
                      >
                        {nombreDeParada(una)}
                      </button>
                    </TableCell>
                    <TableCell numeric>{pct(una.baja)}</TableCell>
                    <TableCell numeric className="whitespace-nowrap">
                      {formatCurrency(una.precio_eur)}
                    </TableCell>
                    {conCoste || conTecho ? (
                      <TableCell
                        numeric
                        className={cn(
                          "pr-4 whitespace-nowrap md:pr-5",
                          margen != null && margen < 0 && "text-destructive",
                        )}
                      >
                        {margen == null ? EMPTY : formatCurrency(margen)}
                        {margenPct != null ? (
                          <span
                            className={cn(
                              "md:inline-block md:w-16",
                              margen != null && margen >= 0 && "text-muted-foreground",
                              "max-md:block",
                            )}
                          >
                            {" "}
                            {pct(margenPct)}
                          </span>
                        ) : null}
                      </TableCell>
                    ) : null}
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      ) : null}
      {datos && !motivo && !datos.scenarios?.length ? (
        <PanelEmpty
          size="linea"
          title="Sin comparables suficientes"
          hint="Hacen falta más adjudicaciones parecidas para proponer precios de mercado."
          className="px-4 py-3 md:px-5"
        />
      ) : null}
      {motivo ? null : <DeDondeSalen precio={precio} conTecho={conTecho} />}
    </section>
  );
}
