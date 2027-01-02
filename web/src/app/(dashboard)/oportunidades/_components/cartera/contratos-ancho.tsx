"use client";

import * as React from "react";
import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { Sitio } from "@/components/console/sitio";
import { MARCO } from "@/components/layout/marco";
import { Button } from "@/components/ui/button";
import { fechaCorta } from "@/lib/adjudicacion-prevista";
import { type ContratoCartera, plazoRestante } from "@/lib/cartera";
import { cn, formatCompactCurrency } from "@/lib/utils";
import { barraDe, concursoEnCorto, type Eje, haTerminado, pideRenovacion } from "../../_lib/contratos";
import type { DatosContratos } from "../cartera-view";
import { BarraContrato, LeyendaContratos, RayaHoy } from "./barra-contrato";
import { Compromisos } from "./compromisos";
import { ContratoFicha } from "./contrato-ficha";
import { ContratosTitular } from "./contratos-titular";

/** Los que caben sin que la ficha se vaya de la pantalla; el resto, a petición. */
const DE_ENTRADA = 8;
/** La columna de los nombres y, a la derecha del carril, el sitio de las últimas fechas. */
const REJILLA = "grid grid-cols-[15.5rem_minmax(0,1fr)_10rem] gap-3";

/** Desde `xl`: un renglón por contrato sobre el eje de tiempo y, debajo, la ficha del elegido. */
export function ContratosAncho({ datos }: { datos: DatosContratos }) {
  const { contratos, hoy, eje, importeMayor, elegido, elegir } = datos;
  const [todos, setTodos] = React.useState(false);
  const ficha = React.useRef<HTMLDivElement>(null);
  // El que llega elegido por la URL se ve aunque caiga fuera de los primeros.
  const visibles = todos || contratos.indexOf(elegido!) >= DE_ENTRADA ? contratos : contratos.slice(0, DE_ENTRADA);
  return (
    <div className="flex min-h-full flex-col">
      <div className={cn(MARCO, "px-7 pt-5 pb-5")}>
        <ContratosTitular datos={datos} />
        <div className="relative mt-5 pt-8">
          <CarrilDeMeses eje={eje} />
          <ul aria-label="Contratos por fecha de fin" className="relative">
            {visibles.map((contrato) => (
              <Renglon
                key={contrato.id}
                contrato={contrato}
                hoy={hoy}
                eje={eje}
                importeMayor={importeMayor}
                elegido={contrato === elegido}
                onElegir={() => {
                  elegir(contrato.id);
                  requestAnimationFrame(() => ficha.current?.scrollIntoView?.({ block: "nearest" }));
                }}
              />
            ))}
          </ul>
          <div aria-hidden="true" className={cn(REJILLA, "pointer-events-none absolute inset-0")}>
            <span className="relative col-start-2">
              <RayaHoy x={eje.hoy} />
            </span>
          </div>
        </div>
        <div className="mt-4 flex items-center gap-5 pl-[16.25rem]">
          <LeyendaContratos />
          {visibles.length < contratos.length ? (
            <Button type="button" variant="outline" size="sm" className="ml-auto" onClick={() => setTodos(true)}>
              Ver los {contratos.length} contratos
            </Button>
          ) : null}
        </div>
      </div>
      {elegido ? (
        <div ref={ficha} className="grid grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)] items-start gap-4 px-6 py-5">
          <section aria-label="Contrato elegido" className={cn(SUPERFICIE_PANEL, "p-5")}>
            <ContratoFicha contrato={elegido} hoy={hoy} conOrgano />
          </section>
          <section aria-label="Obligaciones" className={cn(SUPERFICIE_PANEL, "p-5")}>
            <Compromisos
              key={elegido.id}
              carteraId={elegido.id}
              hoy={hoy}
              onAbrir={() => datos.abrirObligaciones(elegido.pursuit_id)}
            />
          </section>
        </div>
      ) : null}
    </div>
  );
}

function CarrilDeMeses({ eje }: { eje: Eje }) {
  return (
    <div aria-hidden="true" className={cn(REJILLA, "absolute inset-0")}>
      <span className="relative col-start-2">
        {eje.marcas.map((marca) => (
          <Sitio key={marca.texto} x={`${marca.x}%`}>
            <span className="border-foreground/15 text-tf-meta text-muted-foreground border-l pl-1.5 whitespace-nowrap">
              {marca.texto}
            </span>
          </Sitio>
        ))}
      </span>
    </div>
  );
}

function Renglon({
  contrato,
  hoy,
  eje,
  importeMayor,
  elegido,
  onElegir,
}: {
  contrato: ContratoCartera;
  hoy: string;
  eje: Eje;
  importeMayor: number;
  elegido: boolean;
  onElegir: () => void;
}) {
  const barra = barraDe(contrato, eje, importeMayor);
  const espera = pideRenovacion(contrato, hoy);
  const terminado = haTerminado(contrato, hoy);
  const importe = contrato.importe_adjudicado;
  const concurso = concursoEnCorto(contrato, hoy);
  return (
    <li>
      <button
        type="button"
        aria-pressed={elegido}
        onClick={onElegir}
        className={cn(
          REJILLA,
          "-mx-3 h-13 w-[calc(100%+1.5rem)] cursor-pointer items-center rounded-md px-3 text-left transition-colors",
          elegido ? "bg-foreground/15" : "hover:bg-foreground/10",
        )}
      >
        <span className="min-w-0 leading-tight">
          <span className="text-tf-body block truncate font-semibold">
            {contrato.organo_contratacion ?? "Órgano sin publicar"}
          </span>{" "}
          <span className="tf-tnum text-tf-meta block truncate">
            {importe == null ? "Sin importe" : formatCompactCurrency(importe)}
            {contrato.titulo ? ` · ${contrato.titulo}` : null}
          </span>
        </span>
        <span className="relative block h-full">
          {barra ? <BarraContrato barra={barra} eje={eje} espera={espera} terminado={terminado} /> : null}
          {/* Detrás de todo lo dibujado: con prórrogas, el concurso cae después del fin. */}
          <Sitio x={`${barra ? Math.max(barra.hasta, barra.concurso?.hasta ?? 0) : eje.hoy}%`}>
            <span
              className={cn(
                "tf-tnum text-tf-meta relative self-center px-2.5 leading-tight font-medium whitespace-nowrap",
                espera ? "text-sol" : terminado && "text-muted-foreground",
              )}
            >
              {contrato.fecha_fin_efectiva ? (
                <>
                  <span className="sr-only">{plazoRestante(contrato)}, </span>
                  Fin {fechaCorta(contrato.fecha_fin_efectiva)}
                </>
              ) : (
                "Sin fecha de fin"
              )}
              {concurso ? <span className="block font-normal">{concurso}</span> : null}
            </span>
          </Sitio>
        </span>
      </button>
    </li>
  );
}
