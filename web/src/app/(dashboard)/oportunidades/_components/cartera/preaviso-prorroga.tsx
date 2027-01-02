"use client";

/**
 * Hasta cuándo puede el órgano avisar de la prórroga para que obligue (CU-58).
 * La fecha, lo que significa y cuándo no vale los da la API; sin prórroga
 * prevista o sin fecha de fin no llega nada, y aquí no se pinta nada.
 */
import * as React from "react";
import { PaginaPliegoDialog } from "@/components/pliego/pagina-pliego-dialog";
import { BotonCita } from "@/components/pliego/tarifas-presupuesto";
import { fechaCorta } from "@/lib/adjudicacion-prevista";
import type { EvidenceRef, Schemas } from "@/lib/api-types";

export function PreavisoProrroga({ preaviso }: { preaviso: Schemas["PreavisoProrroga"] }) {
  const [cita, setCita] = React.useState<EvidenceRef | null>(null);
  const tituloId = React.useId();
  return (
    <section aria-labelledby={tituloId} className="mt-5 max-w-[70ch]">
      <h4 id={tituloId} className="text-tf-body font-semibold">
        Preaviso de prórroga: {preaviso.pasado ? "acabó el" : "hasta el"}{" "}
        <span className="tf-tnum">{fechaCorta(preaviso.fecha_limite)}</span>
      </h4>
      <p className="text-tf-body text-muted-foreground mt-1">{preaviso.explicacion}</p>
      <details className="mt-1">
        <summary className="text-tf-body text-muted-foreground hover:text-foreground w-fit cursor-pointer font-medium max-md:py-2">
          De dónde sale y cuándo no vale
        </summary>
        <div className="text-tf-body text-muted-foreground mt-2 space-y-2 pl-1">
          <p>
            Son {preaviso.meses} meses antes del fin del contrato,{" "}
            {preaviso.origen === "pliego" ? "los que pide el pliego" : "los que pide la ley"} ({preaviso.base_legal}).
          </p>
          <p className="wrap-anywhere">
            {preaviso.cita ? "El pliego" : "El anuncio"} prevé la prórroga: «{preaviso.prorroga}»{" "}
            {preaviso.cita && <BotonCita evidencia={[preaviso.cita]} onVer={setCita} que="la prórroga" />}
          </p>
          <ul className="list-disc space-y-1 pl-4">
            {preaviso.salvedades?.map((salvedad) => (
              <li key={salvedad}>{salvedad}</li>
            ))}
          </ul>
        </div>
      </details>
      <PaginaPliegoDialog licitacionId={preaviso.expediente_pliego} cita={cita} onClose={() => setCita(null)} />
    </section>
  );
}
