"use client";

import { MARCO } from "@/components/layout/marco";
import { fechaCorta } from "@/lib/adjudicacion-prevista";
import { cn, formatCompactCurrency } from "@/lib/utils";
import { barraDe, concursoEnCorto, haTerminado, pideRenovacion } from "../../_lib/contratos";
import type { DatosContratos } from "../cartera-view";
import { BarraContrato, LeyendaContratos, RayaHoy } from "./barra-contrato";
import { Compromisos } from "./compromisos";
import { ContratoFicha } from "./contrato-ficha";
import { ContratosTitular } from "./contratos-titular";

const SOBRE_MARCO = cn(MARCO, "bg-transparent");

/** Por debajo de `xl`: cada contrato con su barra a todo el ancho, y su ficha dentro al abrirlo. */
export function ContratosEstrecho({ datos }: { datos: DatosContratos }) {
  const { contratos, hoy, eje, importeMayor, elegido, elegir } = datos;
  return (
    <div className="bg-rail min-h-full px-4 pt-4 pb-6 md:px-6">
      <div className={MARCO}>
        <ContratosTitular datos={datos} />
      </div>
      <div className="relative mt-5 pt-8">
        <div className="absolute inset-0">
          <RayaHoy x={eje.hoy} />
        </div>
        <ul aria-label="Contratos por fecha de fin" className="relative">
          {contratos.map((contrato) => {
            const barra = barraDe(contrato, eje, importeMayor);
            const abierto = contrato === elegido;
            const espera = pideRenovacion(contrato, hoy);
            const terminado = haTerminado(contrato, hoy);
            const fin = contrato.fecha_fin_efectiva;
            const termina = terminado ? "Terminó" : fin && fin < hoy ? "Debía terminar" : "Termina";
            const concurso = concursoEnCorto(contrato, hoy);
            const importe = contrato.importe_adjudicado;
            return (
              <li key={contrato.id}>
                <button
                  type="button"
                  aria-expanded={abierto}
                  onClick={() => elegir(abierto ? null : contrato.id)}
                  className={cn(SOBRE_MARCO, "block w-full cursor-pointer rounded-md py-2 text-left active:opacity-60")}
                >
                  <span className="bg-rail relative flex w-fit max-w-full items-baseline gap-2 pr-2">
                    <span className="text-tf-lede truncate font-semibold">
                      {contrato.organo_contratacion ?? "Órgano sin publicar"}
                    </span>
                    <span className="tf-tnum text-tf-body flex-none">
                      {importe == null ? "Sin importe" : formatCompactCurrency(importe)}
                    </span>
                  </span>
                  {barra ? (
                    <span className="relative block h-11">
                      <BarraContrato barra={barra} eje={eje} espera={espera} terminado={terminado} />
                    </span>
                  ) : null}
                  <span
                    className={cn(
                      "bg-rail tf-tnum text-tf-meta relative block w-fit pr-2",
                      espera ? "text-sol font-medium" : terminado && "text-muted-foreground",
                    )}
                  >
                    {fin ? `${termina} el ${fechaCorta(fin)}` : "Sin fecha de fin"}
                    {concurso ? <span className="block">{concurso}</span> : null}
                  </span>
                </button>
                {abierto ? (
                  <div className="bg-card divide-divider relative mt-1 mb-4 divide-y rounded-xl px-4">
                    <div className="py-4">
                      <ContratoFicha contrato={contrato} hoy={hoy} />
                    </div>
                    <div className="py-4">
                      <Compromisos
                        carteraId={contrato.id}
                        hoy={hoy}
                        onAbrir={() => datos.abrirObligaciones(contrato.pursuit_id)}
                      />
                    </div>
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      </div>
      <LeyendaContratos className={cn(SOBRE_MARCO, "mt-4")} />
    </div>
  );
}
