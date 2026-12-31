"use client";

/**
 * Dirección sin ninguna oportunidad, ni abierta ni cerrada. En vez de un hueco,
 * lo que se puede hacer hoy: fijar hasta dónde llegar —con lo que la empresa ganó
 * el año pasado de escala, si su NIF está declarado— y abrir la primera.
 */
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button";
import { useUpdateOrganizationSettings } from "@/hooks/use-organization-settings";
import type { Schemas } from "@/lib/api-types";
import { cn } from "@/lib/utils";
import { dinero } from "../_lib/cumbre";
import { frasePrimerDia, levantarAnioPublico, rotuloObjetivo } from "../_lib/primer-dia";
import { AjustesSugeridos } from "./ajustes-sugeridos";
import { CincoCierres } from "./cinco-cierres";
import { BotonObjetivo } from "./cumbre/boton-objetivo";
import { MARCO_CUMBRE, SITIO_CIFRA } from "./cumbre/cumbre-direccion";
import { MontanaPublica } from "./cumbre/montana-publica";
import { EmpiezaPorEstas } from "./empieza-por-estas";
import { HistorialPublico } from "./historial-publico";
import { Bloque } from "./hoja-resultado";

type Cuadro = Schemas["CuadroDireccion"];

function HastaDonde({ cuadro, objetivo }: { cuadro: Cuadro; objetivo: Schemas["ObjetivoAnual"] }) {
  const guardar = useUpdateOrganizationSettings(cuadro.organization_id);
  const historial = cuadro.historial_publico;
  const pasado = historial?.anio_anterior?.importe_eur ? historial.anio_anterior : null;
  // Mientras se guarda ya se ve el elegido; si falla, vuelve el que había.
  const enviado = guardar.isPending && typeof guardar.variables === "object" ? guardar.variables : null;
  const meta = (enviado ? enviado.objetivo_anual_eur : objetivo.objetivo_eur) ?? null;

  return (
    <section aria-labelledby="hasta-donde" className={MARCO_CUMBRE}>
      <div className={cn("relative", pasado && "lg:h-[560px]")}>
        <div className={cn(SITIO_CIFRA, pasado ? "lg:w-[min(41rem,56%)]" : "pb-8 lg:static lg:px-6 lg:pt-6 lg:pb-12")}>
          <h2
            id="hasta-donde"
            className="cifra-cumbre font-display max-w-[41rem] font-semibold text-balance [--largo:13]"
          >
            ¿Hasta dónde quieres llegar?
          </h2>
          <div className="font-display text-tf-title mt-4 max-w-[60ch] font-medium text-balance">
            <p role="status">
              {pasado
                ? frasePrimerDia(pasado, meta)
                : meta != null
                  ? `Tu objetivo de ${objetivo.anio} son ${dinero(meta)}.`
                  : null}
            </p>
            {!pasado && historial ? (
              <div className="text-tf-lede text-muted-foreground mt-2 font-sans">
                <HistorialPublico historial={historial} organizationId={cuadro.organization_id} />
              </div>
            ) : null}
          </div>
          <div
            role="group"
            aria-label={`Objetivo de ${objetivo.anio}`}
            className="mt-5 flex flex-wrap items-center gap-2"
          >
            {pasado?.objetivos?.map((sugerido) => {
              const elegido = meta === sugerido.importe_eur;
              return (
                <button
                  key={sugerido.clave}
                  type="button"
                  aria-pressed={elegido}
                  disabled={guardar.isPending}
                  onClick={() => guardar.mutate({ objetivo_anual_eur: sugerido.importe_eur })}
                  className={cn(
                    "tf-pressable text-tf-body min-h-11 rounded-md px-4 font-semibold hover:brightness-105",
                    elegido ? "bg-sol text-sol-foreground" : "bg-cumbre-cima text-rail",
                  )}
                >
                  {rotuloObjetivo(sugerido, pasado.anio)}
                </button>
              );
            })}
            <BotonObjetivo
              organizationId={cuadro.organization_id}
              anio={objetivo.anio}
              actual={meta}
              texto={pasado ? "Otra cifra" : undefined}
            />
          </div>
        </div>
        {pasado ? (
          <MontanaPublica
            montana={levantarAnioPublico(pasado, meta)}
            objetivo={meta}
            hoy={cuadro.cumbre?.hoy ?? null}
            anio={pasado.anio}
          />
        ) : null}
      </div>
    </section>
  );
}

export function PrimerDia({ cuadro }: { cuadro: Cuadro }) {
  return (
    <>
      {cuadro.objetivo ? <HastaDonde cuadro={cuadro} objetivo={cuadro.objetivo} /> : null}
      <div className="grid gap-x-18 gap-y-9 pt-8 lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
        <EmpiezaPorEstas />
        <div className="space-y-9">
          <CincoCierres ganadas={0} perdidas={0} minimo={cuadro.n_minimo} />
          {cuadro.recomendaciones?.length ? (
            <Bloque id="direccion-ajustes" titulo="Ajustes para revisar con el equipo">
              <div className="text-tf-body mt-2">
                <AjustesSugeridos recomendaciones={cuadro.recomendaciones} />
              </div>
            </Bloque>
          ) : null}
        </div>
      </div>
      <Link href="/radar" className={cn(buttonVariants({ variant: "outline" }), "mt-6 max-md:w-full")}>
        Ir al Radar
      </Link>
    </>
  );
}
