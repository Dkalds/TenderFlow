"use client";

/**
 * F4.2 — Detalle: seis preguntas sobre el mismo cuadro que Resultado, con la
 * respuesta escrita. Se abre una cada vez y la abierta va en `?capa=`, así que
 * se puede enlazar.
 */
import * as React from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { PanelEmpty } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import type { Schemas } from "@/lib/api-types";
import { cn, formatNumber } from "@/lib/utils";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";
import { CAPAS, type Capa as ClaveCapa } from "../_lib/capas";
import {
  fraseCierres,
  fraseCoste,
  fraseDonde,
  frasePorQueNoSalen,
  frasePrevisto,
  fraseRadar,
  type FiltroCierres,
} from "../_lib/detalle";
import type { Corte } from "../_lib/formato";
import { sinOportunidades } from "../_lib/sin-oportunidades";
import { Capa, ENLACE_CAPA, idCapa } from "./detalle/capa";
import { Cierres, CierresLateral } from "./detalle/cierres";
import { Coste, CosteLateral } from "./detalle/coste";
import { Donde, DondeLateral } from "./detalle/donde";
import { Miniatura } from "./detalle/miniaturas";
import { Perdidas, PerdidasLateral } from "./detalle/perdidas";
import { Previsto, PrevistoLateral } from "./detalle/previsto";
import { Radar, RadarLateral } from "./detalle/radar";

type Cuadro = Schemas["CuadroDireccion"];

/** Con todas cerradas; sin `capa` en la URL se abre la primera. */
const NINGUNA = "ninguna";

function ComoSeCalculan({ cuadro }: { cuadro: Cuadro }) {
  const etapa = cuadro.probabilidades_etapa?.[0];
  const conMas = [
    etapa && `en cada etapa del previsto, ${formatNumber(etapa.n_minimo)}`,
    cuadro.radar_quality && `en cada banda del Radar, ${formatNumber(cuadro.radar_quality.minimo_por_banda)}`,
  ].filter(Boolean);
  return (
    <details className="text-tf-body w-full">
      <summary className={cn(ENLACE_CAPA, "cursor-pointer")}>Cómo se calculan estos números</summary>
      <ul className="max-w-[75ch] list-disc space-y-1.5 pt-1 pl-5">
        <li>Ganas sobre lo que se resolvió: ganadas entre ganadas y perdidas. Retiradas y desiertas van aparte.</li>
        <li>
          Con menos de {formatNumber(cuadro.n_minimo)} cierres no hay porcentaje: diría más del azar que de ti.
          {conMas.length > 0 && ` Hacen falta más donde la cifra sirve para cambiar un ajuste: ${conMas.join("; ")}.`}
        </li>
        <li>
          Solo se dice que algo está por encima o por debajo de tu media cuando su margen de error, al 95 %, queda
          entero a un lado.
        </li>
        <li>El previsto suma lo ganado y lo abierto, cada oferta por la probabilidad de su etapa.</li>
        <li>El coste de preparar una oferta sale de las horas y los costes apuntados en ella.</li>
        <li>Los importes van sin IVA.</li>
      </ul>
    </details>
  );
}

export function DetalleView({ cuadro, actualizando }: { cuadro: Cuadro; actualizando: boolean }) {
  const pedida = useSearchParams().get("capa") ?? CAPAS[0].clave;
  const [claveCorte, setClaveCorte] = React.useState<Corte["clave"]>("tecnologia");
  const [filtro, setFiltro] = React.useState<FiltroCierres>("todos");
  const porEnfocar = React.useRef(false);

  // Al saltar de una capa a los cierres que la sostienen, la vista y el foco van detrás.
  React.useEffect(() => {
    if (!porEnfocar.current) return;
    porEnfocar.current = false;
    const cabecera = document.getElementById(idCapa(pedida));
    cabecera?.scrollIntoView?.({ block: "start" });
    cabecera?.focus({ preventScroll: true });
  }, [pedida]);

  if (sinOportunidades(cuadro)) {
    return (
      <PanelEmpty
        size="pagina"
        title="Todavía no hay resultados que mirar"
        hint="Aquí verás dónde ganas, por qué se te escapan y cuánto te cuesta ofertar."
        action={
          <Button asChild>
            <Link href="/direccion">Empezar por el objetivo</Link>
          </Button>
        }
      />
    );
  }

  const abrir = (clave: string) => {
    const query = queryActual();
    query.set("capa", clave);
    reemplazarQuery(query);
  };
  const verCierres = (siguiente: FiltroCierres) => {
    setFiltro(siguiente);
    porEnfocar.current = true;
    abrir("cierres");
  };

  const cortes = cuadro.cortes ?? [];
  const corte = cortes.find((candidato) => candidato.clave === claveCorte) ?? cortes[0];
  const contenido: Record<ClaveCapa, { respuesta: string; lateral?: React.ReactNode; cuerpo: React.ReactNode }> = {
    previsto: {
      respuesta: frasePrevisto(cuadro),
      lateral: <PrevistoLateral cuadro={cuadro} />,
      cuerpo: <Previsto cuadro={cuadro} />,
    },
    donde: {
      respuesta: fraseDonde(corte),
      lateral: <DondeLateral cortes={cortes} activo={corte?.clave} onElegir={setClaveCorte} />,
      cuerpo: <Donde corte={corte} minimo={cuadro.n_minimo} />,
    },
    perdidas: {
      respuesta: frasePorQueNoSalen(cuadro),
      lateral: <PerdidasLateral cuadro={cuadro} onVer={verCierres} />,
      cuerpo: <Perdidas cuadro={cuadro} onVer={verCierres} />,
    },
    radar: {
      respuesta: fraseRadar(cuadro),
      lateral: <RadarLateral recomendaciones={cuadro.recomendaciones} />,
      cuerpo: <Radar cuadro={cuadro} />,
    },
    coste: {
      respuesta: fraseCoste(cuadro),
      lateral: <CosteLateral sinCoste={cuadro.gasto_preventa?.sin_coste ?? 0} onVer={() => verCierres("sin_coste")} />,
      cuerpo: <Coste cuadro={cuadro} />,
    },
    cierres: {
      respuesta: fraseCierres(cuadro, pedida === "cierres" ? filtro : "todos"),
      lateral: <CierresLateral cuadro={cuadro} filtro={filtro} onFiltrar={setFiltro} />,
      cuerpo: <Cierres key={filtro} cuadro={cuadro} filtro={filtro} />,
    },
  };

  return (
    // De borde a borde y hasta abajo: deshace el relleno del cuerpo del espacio.
    <div
      aria-busy={actualizando || undefined}
      className={cn(
        "-mx-4 -mt-1 -mb-8 flex min-h-[calc(100%+2.25rem)] flex-col md:-mx-6",
        actualizando && "opacity-60",
      )}
    >
      <div className="flex flex-1 flex-col gap-0.75">
        {CAPAS.map(({ clave, pregunta }, indice) => (
          <Capa
            key={clave}
            indice={indice}
            clave={clave}
            pregunta={pregunta}
            respuesta={contenido[clave].respuesta}
            miniatura={<Miniatura capa={clave} cuadro={cuadro} corte={corte} />}
            abierta={pedida === clave}
            onAlternar={() => abrir(pedida === clave ? NINGUNA : clave)}
            lateral={contenido[clave].lateral}
          >
            {contenido[clave].cuerpo}
          </Capa>
        ))}
      </div>
      <footer className="bg-rail text-foreground dark flex flex-wrap gap-x-7 px-4 pt-2 pb-6 [--ring:var(--sol)] md:px-14">
        <button
          type="button"
          disabled={actualizando}
          onClick={() => void import("../_lib/exportar-cuadro").then((modulo) => modulo.exportarCuadro(cuadro))}
          className={ENLACE_CAPA}
        >
          Descargar todo en CSV
        </button>
        <ComoSeCalculan cuadro={cuadro} />
      </footer>
    </div>
  );
}
