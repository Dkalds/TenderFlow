"use client";

/** La calle de El primer día: solares que se levantan con lo que ha ganado la empresa y, al lado, su gente. */
import { useMediaQuery } from "@/hooks/use-media-query";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn, formatNumber } from "@/lib/utils";
import type { PrimerDiaEnCurso } from "../../_hooks/use-primer-dia";
import { fachadaDe } from "../../_lib/alcance";
import { deCorreo, inicial } from "../../_lib/personas";
import { torresDe } from "../../_lib/primer-dia";
import { Ciudad, Edificio, escalaDe } from "../empresa/ciudad";

const PIE = "text-tf-body flex h-14 flex-col justify-center pr-2";
/** Los círculos que caben junto a la ciudad; con más, el último dice cuántas faltan. */
const CABEN = 4;
/** Las torres que caben junto al equipo: las de más contratos. */
const TORRES = 5;

export function Calle({ dia, yo }: { dia: PrimerDiaEnCurso; yo: string }) {
  const { alcance, creada, contratos, invitadas } = dia;
  const correos = invitadas ? [...invitadas.entran, ...invitadas.invitados] : [];
  return (
    <div className="flex min-w-max items-end gap-6 md:gap-10">
      {/* Sin concursos abiertos hoy, los edificios saldrían apagados: se queda lo ganado. */}
      {creada !== null && alcance.data?.total ? <Ciudad alcance={alcance.data} /> : <Ganadas contratos={contratos} />}
      <div className="flex-none">
        <ul className="flex max-w-64 flex-wrap gap-2 pb-3">
          <Persona nombre={yo} />
          {correos.slice(0, correos.length > CABEN ? CABEN - 1 : CABEN).map((email) => (
            <Persona
              key={email}
              nombre={deCorreo({ email })}
              detalle={email}
              esperada={!invitadas?.entran.includes(email)}
            />
          ))}
          {correos.length > CABEN ? <Persona nombre={`+${correos.length - CABEN + 1}`} esperada /> : null}
        </ul>
        <span className={cn(PIE, "font-semibold")}>Tu equipo</span>
      </div>
    </div>
  );
}

/** Una torre por tecnología y una ventana por contrato ganado. */
function Ganadas({ contratos }: { contratos: PrimerDiaEnCurso["contratos"] }) {
  const ancha = useMediaQuery("(min-width: 48rem)");
  const torres = torresDe(contratos?.items ?? [])
    .slice(0, TORRES)
    .map((torre) => ({ ...torre, fachada: fachadaDe(torre.contratos) }));
  if (!contratos || !torres.length) return <Solares />;
  const escala = escalaDe(
    torres.map(({ fachada }) => fachada),
    ancha,
  );
  // Con más contratos de los que se piden, cada torre cuenta solo los últimos.
  const deLosUltimos = contratos.total > (contratos.items?.length ?? 0);
  return (
    <ul className="tf-stagger pointer-events-none flex items-end gap-3 overflow-hidden md:gap-6">
      {torres.map(({ tecnologia, contratos: ganados, fachada }, i) => (
        <li key={tecnologia} className="animate-in slide-in-from-bottom anim-duration-500 flex-none">
          <Edificio
            fachada={fachada}
            escala={escala}
            tejado={i % 4}
            concursos={fachada.ventanas.map((_, ventana) => ({ id_externo: String(ventana), estado: "cumple" }))}
          />
          <span className={PIE}>
            <span className="font-semibold">{nombreTecnologia(tecnologia)}</span>{" "}
            <span className="text-rail-muted tf-tnum">
              {deLosUltimos
                ? `${formatNumber(ganados)} de los últimos ${contratos.items?.length}`
                : ganados === 1
                  ? "1 contrato"
                  : `${formatNumber(ganados)} contratos`}
            </span>
          </span>
        </li>
      ))}
    </ul>
  );
}

function Solares() {
  return (
    <div>
      <div aria-hidden="true" className="flex items-end gap-3 md:gap-6">
        {["h-32 w-24 md:h-52 md:w-44", "h-24 w-16 md:h-36 md:w-28"].map((talla) => (
          <span
            key={talla}
            className={cn("border-rail-muted/60 rounded-t-md border-2 border-b-0 border-dashed", talla)}
          />
        ))}
      </div>
      <span className={cn(PIE, "font-semibold")}>Tus tecnologías</span>
    </div>
  );
}

function Persona({ nombre, detalle, esperada = false }: { nombre: string; detalle?: string; esperada?: boolean }) {
  return (
    <li
      className={cn(
        "font-display text-tf-lede md:text-tf-title grid size-11 place-items-center rounded-full font-semibold md:size-14",
        detalle && "animate-in fade-in-0 zoom-in-95 anim-duration-300",
        esperada ? "border-sol text-sol border-2 border-dashed" : "bg-rail-foreground text-rail",
      )}
    >
      <span aria-hidden="true">{nombre.startsWith("+") ? nombre : inicial(nombre)}</span>
      <span className="sr-only">{detalle ?? nombre}</span>
    </li>
  );
}
