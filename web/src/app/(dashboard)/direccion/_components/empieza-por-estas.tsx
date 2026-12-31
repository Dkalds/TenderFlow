"use client";

/** Las tres primeras del Radar, para abrir la primera oportunidad sin salir de Dirección. */
import Link from "next/link";

import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useAbrirOportunidad } from "@/hooks/use-abrir-oportunidad";
import { useRadar, type RadarTender } from "@/hooks/use-radar";
import { dinero } from "../_lib/cumbre";
import { Bloque } from "./hoja-resultado";

const CUANTAS = 3;

function Senal({ senal, primera }: { senal: RadarTender; primera: boolean }) {
  const { abrir, abriendo } = useAbrirOportunidad(senal.id_externo);
  const titulo = senal.titulo ?? senal.id_externo;
  const pie = [senal.organo_contratacion, plazoVisual(senal.fecha_limite)?.texto];
  return (
    <li className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-6 gap-y-2 py-3 sm:grid-cols-[minmax(0,1fr)_auto_auto]">
      <span className="min-w-0">
        <Link
          href={`/detalle?lic=${encodeURIComponent(senal.id_externo)}`}
          className="text-tf-lede block truncate font-medium hover:underline"
        >
          {titulo}
        </Link>
        <span className="text-tf-body text-muted-foreground block truncate">{pie.filter(Boolean).join(" · ")}</span>
      </span>
      <span className="tf-tnum text-tf-body font-semibold">{senal.importe ? dinero(senal.importe) : null}</span>
      <Button
        variant={primera ? "default" : "secondary"}
        className="h-11 max-sm:col-span-2"
        disabled={abriendo}
        aria-label={`Abrir oportunidad: ${titulo}`}
        onClick={() => void abrir()}
      >
        {abriendo ? "Abriendo…" : "Abrir oportunidad"}
      </Button>
    </li>
  );
}

export function EmpiezaPorEstas() {
  const radar = useRadar();
  const senales = radar.data?.items.slice(0, CUANTAS) ?? [];
  if (radar.isLoading) {
    return (
      <Bloque id="direccion-empieza" titulo="Empieza por una de estas">
        <div aria-hidden="true" className="mt-4 space-y-3">
          {Array.from({ length: CUANTAS }, (_, i) => (
            <Skeleton key={i} className="h-16 w-full" />
          ))}
        </div>
      </Bloque>
    );
  }
  if (senales.length === 0) {
    return (
      <Bloque id="direccion-empieza" titulo="Abre tu primera oportunidad">
        <p className="text-tf-body text-muted-foreground mt-2 max-w-prose">
          Elige en el Radar una licitación que te encaje y ábrela. Aquí verás cómo acaba.
        </p>
      </Bloque>
    );
  }
  return (
    <Bloque id="direccion-empieza" titulo={senales.length === 1 ? "Empieza por esta" : "Empieza por una de estas"}>
      <p className="text-tf-body text-muted-foreground mt-1">Lo que mejor te encaja hoy en el Radar.</p>
      <ul className="divide-divider border-divider mt-3 divide-y border-t">
        {senales.map((senal, i) => (
          <Senal key={senal.id_externo} senal={senal} primera={i === 0} />
        ))}
      </ul>
    </Bloque>
  );
}
