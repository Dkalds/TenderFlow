"use client";

/**
 * Cuánto hay de cada tecnología, antes de preguntar: un montón por cada una. Pulsarlo empieza la
 * frase por ella y ofrece cómo seguirla; no busca nada hasta que se envía.
 */

import { useMemo } from "react";
import { useMediaQuery } from "@/hooks/use-media-query";
import { cn, formatNumber } from "@/lib/utils";
import { useTecnologiasDibujadas, type TecnologiaDibujada } from "../_hooks/use-tecnologias-dibujadas";
import { pila, ponerDunas } from "../_lib/criba";
import { Franja, Granos, Malla } from "./granos";

const ANCHO = 1292;
const ALTO = 268;
const MALLA = 214;
/** Un punto tiene que seguir siendo un punto en la rejilla del móvil. */
const GRANOS_MOVIL = 1_500;
const COLUMNAS_MOVIL = 9;

/** Las que no son una marca van en minúscula dentro de la frase. */
const GENERICAS = /^(Ciberseguridad|Datos|Desarrollo|Sanidad|Administración|Gestión|Puesto|Infraestructura)/;
/** «Microsoft Dynamics / Azure» y «ERP (genérico)» se escriben sin lo que aclara la lista. */
const enFrase = (nombre: string) => {
  const limpio = nombre.split(/ \/ | \(/)[0];
  return GENERICAS.test(limpio) ? limpio[0].toLowerCase() + limpio.slice(1) : limpio;
};

const COLA = ["que vencen en los próximos seis meses", "en sanidad", "con una baja superior al 20 %"];

interface Props {
  texto: string;
  onTexto: (texto: string) => void;
  /** La frase la lee la IA: se puede empezar por «contratos de…» y seguirla. */
  preguntas: boolean;
  /** La búsqueda irá solo por el ámbito de la barra, y estos recuentos no lo llevan. */
  conAmbito: boolean;
}

export function DunasTecnologia({ texto, onTexto, preguntas, conAmbito }: Props) {
  const { data: tecnologias } = useTecnologiasDibujadas();
  const ancho = useMediaQuery("(min-width: 64rem)");
  const fraseDe = ({ nombre }: TecnologiaDibujada) => (preguntas ? "contratos de " : "") + enFrase(nombre);
  // Lo elegido es lo que dice la caja: al escribir otra cosa deja de estarlo.
  const elegida = tecnologias?.findLast((t) => texto.toLowerCase().includes(fraseDe(t).toLowerCase()));
  const dibujo = { tecnologias: tecnologias ?? [], elegida, onElegir: (t: TecnologiaDibujada) => onTexto(fraseDe(t)) };

  return (
    <div className="mt-3">
      {preguntas && elegida && (
        <div role="group" aria-label="Sigue con" className="text-tf-body flex flex-wrap items-center gap-2">
          <span className="text-rail-muted" aria-hidden="true">
            Sigue con
          </span>
          {[...COLA.map((cola) => `${fraseDe(elegida)} ${cola}`), `quién gana más ${fraseDe(elegida)}`].map(
            (frase, i) => (
              <button
                key={frase}
                type="button"
                onClick={() => onTexto(frase)}
                className="border-rail-line hover:bg-rail-hover focus-visible:ring-sol h-9 cursor-pointer rounded-md border px-3 font-medium transition-colors focus-visible:ring-2 focus-visible:outline-none max-md:h-11"
              >
                {COLA[i] ?? "quién gana más"}
              </button>
            ),
          )}
        </div>
      )}
      {conAmbito && dibujo.tecnologias.length > 0 && (
        <p className="text-tf-meta text-rail-muted">
          Cuántas hay en total de cada tecnología, también fuera de tu ámbito.
        </p>
      )}
      {ancho ? <AloAncho {...dibujo} /> : <EnRejilla {...dibujo} />}
    </div>
  );
}

interface PropsDibujo {
  tecnologias: readonly TecnologiaDibujada[];
  elegida: TecnologiaDibujada | undefined;
  onElegir: (tecnologia: TecnologiaDibujada) => void;
}

const BOTON =
  "group focus-visible:ring-sol pointer-events-auto flex w-full cursor-pointer flex-col items-center justify-end rounded-md text-center focus-visible:ring-2 focus-visible:outline-none";

function Nombre({ nombre, contratos, activa }: TecnologiaDibujada & { activa: boolean }) {
  return (
    <span className="text-tf-micro text-rail-muted block">
      <span
        className={cn(
          "inline-block rounded-sm px-1",
          activa ? "bg-rail-foreground text-rail font-semibold" : "group-hover:text-rail-foreground",
        )}
      >
        {nombre}
      </span>
      <strong className="text-rail-foreground tf-tnum block font-semibold">{formatNumber(contratos)}</strong>
    </span>
  );
}

const Escala = ({ cada }: { cada: number }) => (
  <p className="text-tf-meta text-rail-muted text-right">
    {cada === 1 ? "Cada punto es una licitación" : `Cada punto son ${cada} licitaciones`}
  </p>
);

function AloAncho({ tecnologias, elegida, onElegir }: PropsDibujo) {
  const { cada, paso, dunas } = useMemo(
    () =>
      ponerDunas(tecnologias, {
        ancho: ANCHO,
        suelo: MALLA - 3.5,
        paso: 4.2,
        esbeltez: 0.8,
        techo: () => MALLA - 20,
        granos: 6_000,
      }),
    [tecnologias],
  );
  return (
    <div className="relative mx-auto aspect-[1292/268] w-full max-w-[92rem]">
      <svg viewBox={`0 0 ${ANCHO} ${ALTO}`} aria-hidden="true" className="absolute size-full overflow-visible">
        {dunas.map((d) => (
          <Granos
            key={d.dato.nombre}
            granos={d.apagados}
            grosor={paso * 0.78}
            className={d.dato === elegida ? "stroke-rail-foreground" : "stroke-orilla/55"}
          />
        ))}
        {dunas.length > 0 && <Malla d={`M0 ${MALLA}H${ANCHO}`} />}
      </svg>
      {dunas.length > 0 && (
        <div className="absolute top-0 right-0">
          <Escala cada={cada} />
        </div>
      )}
      {dunas.map(({ dato, cx, ancho }) => (
        <Franja key={dato.nombre} x={cx - ancho / 2} w={ancho} ancho={ANCHO}>
          <button
            type="button"
            aria-pressed={dato === elegida}
            onClick={() => onElegir(dato)}
            className={cn(BOTON, "h-full")}
          >
            {/* El pie empieza en la malla, mida lo que mida el nombre. */}
            <span className="h-[19%]">
              <Nombre {...dato} activa={dato === elegida} />
            </span>
          </button>
        </Franja>
      ))}
    </div>
  );
}

/** Las nueve mayores, de más a menos: a lo ancho del móvil no caben una al lado de otra. */
function EnRejilla({ tecnologias, elegida, onElegir }: PropsDibujo) {
  const mayores = useMemo(() => tecnologias.toReversed().slice(0, COLUMNAS_MOVIL), [tecnologias]);
  const { cada, montones, columnas } = useMemo(() => {
    const total = mayores.reduce((a, t) => a + t.contratos, 0);
    const vale = [1, 5, 10, 15, 50, 100, 500].find((v) => total / v <= GRANOS_MOVIL) ?? 1_000;
    const pilas = mayores.map((t) => pila(Math.max(1, Math.round(t.contratos / vale)), 0.6));
    return {
      cada: vale,
      // Van de más a menos: el primero de cada fila es el más alto.
      montones: pilas.map((p, i) => ({
        granos: p.granos.map(({ x, y }) => ({ x: x * 5, y: -3 - y * 5 })),
        alto: pilas[i - (i % 3)].alto * 5 + 4,
      })),
      columnas: Math.max(0, ...pilas.map((p) => p.columnas)) * 5 + 8,
    };
  }, [mayores]);
  return (
    <div className="min-h-72">
      {mayores.length > 0 && <Escala cada={cada} />}
      <ul className="mt-1 grid grid-cols-3 gap-x-3 gap-y-4">
        {mayores.map((t, i) => (
          <li key={t.nombre}>
            <button
              type="button"
              aria-pressed={t === elegida}
              onClick={() => onElegir(t)}
              className={cn(BOTON, "gap-1")}
            >
              <svg
                viewBox={`${-columnas / 2} ${-montones[i].alto} ${columnas} ${montones[i].alto + 2}`}
                aria-hidden="true"
                className="w-full"
              >
                <Granos
                  granos={montones[i].granos}
                  grosor={4}
                  className={t === elegida ? "stroke-rail-foreground" : "stroke-orilla/55"}
                />
                <path d={`M${-columnas / 2} 0H${columnas / 2}`} className="stroke-orilla" strokeWidth="2" />
              </svg>
              <Nombre {...t} activa={t === elegida} />
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
