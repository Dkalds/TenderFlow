"use client";

/** La calle de El primer día: solares que se levantan con lo que ha ganado la empresa y, al lado, su gente. */
import { useMediaQuery } from "@/hooks/use-media-query";
import type { Schemas } from "@/lib/api-types";
import { curva, puedeMoverse } from "@/lib/movimiento";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn } from "@/lib/utils";
import type { PrimerDiaEnCurso } from "../../_hooks/use-primer-dia";
import { fachadaDe } from "../../_lib/alcance";
import { deCorreo, inicial } from "../../_lib/personas";
import { contratosEnTexto } from "../../_lib/primer-dia";
import { Ciudad, Edificio, escalaDe } from "../empresa/ciudad";

const PIE = "text-tf-body flex h-14 flex-col justify-center pr-2";
/** Los círculos que caben junto a la ciudad; con más, el último dice cuántas faltan. */
const CABEN = 4;
/** Las torres que caben junto al equipo: las de más contratos. */
const TORRES = 5;

const torresDe = (calle: HTMLElement) =>
  [...calle.querySelectorAll<HTMLElement>("[data-torre]")].map(
    (torre) => [torre.dataset.torre, torre.querySelector("svg")!] as const,
  );
let anterior: { calle: HTMLElement; alturas: ReadonlyMap<string | undefined, number> } | null = null;

/** `ref` de lo ganado y de la ciudad que lo sustituye: cada torre pasa de la altura que tenía a la suya. */
function alturaDeTorres(calle: HTMLElement | null) {
  if (!calle) return;
  // En desarrollo, React suelta y vuelve a enganchar la recién montada: de sí misma no viene.
  const alturas = anterior && anterior.calle !== calle && puedeMoverse(calle) ? anterior.alturas : null;
  for (const [tecnologia, torre] of alturas ? torresDe(calle) : []) {
    const antes = (alturas?.get(tecnologia) ?? 0) / torre.getBoundingClientRect().height;
    torre.animate([{ scale: `1 ${antes}` }, { scale: "1 1" }], { duration: 500, easing: curva("--ease-in-out") });
  }
  return () => {
    anterior = {
      calle,
      alturas: new Map(
        torresDe(calle).map(([tecnologia, torre]) => [tecnologia, torre.getBoundingClientRect().height]),
      ),
    };
    // Solo cuenta la que se monta en el mismo commit.
    queueMicrotask(() => {
      anterior = null;
    });
  };
}

export function Calle({ dia, yo }: { dia: PrimerDiaEnCurso; yo: string }) {
  const { alcance, creada, propuesta, invitadas } = dia;
  const correos = invitadas ? [...invitadas.entran, ...invitadas.invitados] : [];
  return (
    <div className="flex min-w-max items-end gap-6 md:gap-10">
      {/* Sin concursos abiertos hoy, los edificios saldrían apagados: se queda lo ganado. */}
      {creada !== null && alcance.data?.total ? (
        <div key="ciudad" ref={alturaDeTorres}>
          <Ciudad alcance={alcance.data} />
        </div>
      ) : (
        <div key="ganadas" ref={alturaDeTorres}>
          <Ganadas tecnologias={propuesta?.tecnologias ?? []} />
        </div>
      )}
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
function Ganadas({ tecnologias }: { tecnologias: Schemas["TecnologiaDeContratos"][] }) {
  const ancha = useMediaQuery("(min-width: 48rem)");
  const torres = tecnologias.slice(0, TORRES).map((torre) => ({ ...torre, fachada: fachadaDe(torre.contratos) }));
  if (!torres.length) return <Solares />;
  const escala = escalaDe(
    torres.map(({ fachada }) => fachada),
    ancha,
  );
  return (
    <ul className="tf-stagger pointer-events-none flex items-end gap-3 overflow-hidden md:gap-6">
      {torres.map(({ tecnologia, contratos: ganados, fachada }, i) => (
        <li
          key={tecnologia}
          data-torre={tecnologia}
          className="animate-in slide-in-from-bottom anim-duration-500 flex-none"
        >
          <Edificio
            fachada={fachada}
            escala={escala}
            tejado={i % 4}
            concursos={fachada.ventanas.map((_, ventana) => ({ id_externo: String(ventana), estado: "cumple" }))}
          />
          <span className={PIE}>
            <span className="font-semibold">{nombreTecnologia(tecnologia)}</span>{" "}
            <span className="text-rail-muted tf-tnum">{contratosEnTexto(ganados)}</span>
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
