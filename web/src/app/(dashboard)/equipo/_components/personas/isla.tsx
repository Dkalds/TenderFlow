"use client";

import * as React from "react";
import type { OrganizationMember } from "@/hooks/use-organization";
import { medidas } from "@/lib/medidas";
import { cn, formatNumber } from "@/lib/utils";
import type { OrganizationInvitation } from "../../_hooks/use-invitations";
import { ROLE_LABELS } from "../../_lib/etiquetas";
import { alturaEn, type Isla as Geometria, type Punto, repartir } from "../../_lib/isla";
import {
  cuantasLleva,
  deCorreo,
  type Elegida,
  esperaDe,
  inicial,
  nombreCorto,
  ofertas,
  type Pulso,
  ROLES,
  TONO_ALTURA,
} from "../../_lib/personas";
import { Bandera, IslaDibujo } from "./isla-dibujo";

/** Por debajo de esto, un pulso con la mano poco firme sigue siendo un clic. */
const PIXELES_DE_ARRASTRE = 6;
const SITIO =
  "absolute top-0 left-0 [translate:calc(var(--x)*1cqw)_calc(var(--y)*1px)] transition-[translate] duration-200 motion-reduce:transition-none";

interface Props {
  isla: Geometria;
  equipo: readonly OrganizationMember[];
  invitaciones: readonly OrganizationInvitation[];
  pulso: Pulso | undefined;
  elegida: Elegida | null;
  onElegir: (elegida: Elegida) => void;
  onVerLista: () => void;
  puedeMover: (persona: OrganizationMember) => boolean;
  /** `null` es el agua. Hasta que se resuelve, la persona se queda donde se soltó. */
  onSoltar: (persona: OrganizationMember, altura: number | null) => Promise<void> | void;
}

/** El equipo como una isla: cada altura es un rol, y en el agua esperan las invitaciones. */
export function Isla({
  isla,
  equipo,
  invitaciones,
  pulso,
  elegida,
  onElegir,
  onVerLista,
  puedeMover,
  onSoltar,
}: Props) {
  const mapa = React.useRef<HTMLDivElement>(null);
  const [sobre, setSobre] = React.useState<number | null>();
  const alturas = ROLES.map((rol, i) =>
    repartir(
      equipo.filter(({ role }) => role === rol),
      isla.sitios[i].length,
    ),
  );
  const mar = repartir(invitaciones, isla.mar.length);
  const cima = isla.sitios[3][0];

  const enElMapa = (evento: React.PointerEvent): Punto => {
    const caja = mapa.current!.getBoundingClientRect();
    return { x: ((evento.clientX - caja.left) / caja.width) * isla.ancho, y: evento.clientY - caja.top };
  };
  const sitio = ({ x, y }: Punto) => medidas({ "--x": String((x / isla.ancho) * 100), "--y": String(y) });

  return (
    <div ref={mapa} className="@container relative" data-slot="isla">
      <div ref={medidas({ height: `${isla.alto}px` })} />
      <IslaDibujo isla={isla} sobre={sobre} />
      {alturas[3].caben.length > 0 ? (
        <span aria-hidden="true" ref={sitio(cima)} className={cn(SITIO, "pointer-events-none")}>
          <Bandera className="-mt-13 h-6 w-5 md:-mt-17 md:h-9 md:w-7.5" />
        </span>
      ) : null}
      <ul aria-label="Personas del equipo">
        {alturas.map(({ caben }, i) =>
          caben.map((persona, j) => (
            <Persona
              key={persona.user_id}
              persona={persona}
              altura={i}
              lleva={cuantasLleva(pulso, persona.user_id)}
              en={isla.sitios[i][j]}
              sitio={sitio}
              elegida={elegida?.persona === persona.user_id}
              movible={puedeMover(persona)}
              enElMapa={enElMapa}
              onElegir={() => onElegir({ persona: persona.user_id })}
              onSobre={(punto) => setSobre(punto && alturaEn(isla, punto))}
              onSoltar={(punto) => onSoltar(persona, alturaEn(isla, punto))}
            />
          )),
        )}
      </ul>
      {mar.caben.length > 0 ? (
        <ul aria-label="Invitaciones sin aceptar">
          {mar.caben.map((invitacion, i) => (
            <li key={invitacion.id} ref={sitio(isla.mar[i])} className={SITIO}>
              <Barca
                invitacion={invitacion}
                elegida={elegida?.invitacion === invitacion.id}
                onElegir={() => onElegir({ invitacion: invitacion.id })}
              />
            </li>
          ))}
        </ul>
      ) : null}
      {[...alturas, mar].map(({ fuera }, i) => {
        const libre = (isla.sitios[i] ?? isla.mar).at(-1)!;
        return fuera > 0 ? (
          <span key={i} ref={sitio(libre)} className={SITIO}>
            <button
              type="button"
              onClick={onVerLista}
              className="bg-rail/70 text-rail-foreground text-tf-lede hover:bg-rail -mt-7 grid size-11.5 -translate-x-1/2 cursor-pointer place-items-center rounded-full font-semibold md:size-14.5"
              aria-label={`${fuera} más ${i < ROLES.length ? `con el rol ${ROLE_LABELS[ROLES[i]]}` : "sin aceptar"}. Ver la lista`}
            >
              +{formatNumber(fuera)}
            </button>
          </span>
        ) : null;
      })}
    </div>
  );
}

function Persona({
  persona,
  altura,
  lleva,
  en,
  sitio,
  elegida,
  movible,
  enElMapa,
  onElegir,
  onSobre,
  onSoltar,
}: {
  persona: OrganizationMember;
  altura: number;
  lleva: number | null;
  en: Punto;
  sitio: (punto: Punto) => (nodo: HTMLElement | null) => void;
  elegida: boolean;
  movible: boolean;
  enElMapa: (evento: React.PointerEvent) => Punto;
  onElegir: () => void;
  onSobre: (punto: Punto | undefined) => void;
  onSoltar: (punto: Punto) => Promise<void> | void;
}) {
  const [llevada, setLlevada] = React.useState<Punto | null>(null);
  const cogida = React.useRef<{ x: number; y: number; arrastra: boolean } | null>(null);
  const nombre = nombreCorto(persona);

  const alMover = (evento: React.PointerEvent) => {
    const inicio = cogida.current;
    if (!inicio) return;
    if (!inicio.arrastra && Math.hypot(evento.clientX - inicio.x, evento.clientY - inicio.y) < PIXELES_DE_ARRASTRE)
      return;
    inicio.arrastra = true;
    const punto = enElMapa(evento);
    setLlevada(punto);
    onSobre(punto);
  };
  const alSoltar = async (evento: React.PointerEvent) => {
    const inicio = cogida.current;
    cogida.current = null;
    onSobre(undefined);
    if (!inicio?.arrastra) return onElegir();
    await onSoltar(enElMapa(evento));
    setLlevada(null);
  };

  return (
    <li ref={sitio(llevada ?? en)} className={cn(SITIO, llevada && "z-10 transition-none")}>
      <button
        type="button"
        aria-pressed={elegida}
        // Empieza por lo que se ve, tal cual: es lo que dicta quien maneja la pantalla con la voz.
        aria-label={`${[nombre, lleva == null ? null : ofertas(lleva)].filter(Boolean).join(" ")}, ${ROLE_LABELS[persona.role]}`}
        // Con teclado o lector llega solo el `click` (`detail` 0); con puntero ya respondió al soltar.
        onClick={(evento) => (evento.detail === 0 || !movible ? onElegir() : undefined)}
        {...(movible && {
          onPointerDown: (evento: React.PointerEvent<HTMLButtonElement>) => {
            if (evento.button !== 0) return;
            evento.currentTarget.setPointerCapture(evento.pointerId);
            cogida.current = { x: evento.clientX, y: evento.clientY, arrastra: false };
          },
          onPointerMove: alMover,
          onPointerUp: (evento: React.PointerEvent) => void alSoltar(evento),
          onPointerCancel: () => {
            cogida.current = null;
            onSobre(undefined);
            setLlevada(null);
          },
        })}
        className={cn(
          "group -mt-5.75 flex w-22 -translate-x-1/2 flex-col items-center rounded-md text-center md:-mt-7.25 md:w-28",
          movible ? "cursor-grab touch-none active:cursor-grabbing" : "cursor-pointer",
          llevada ? "text-rail-foreground" : TONO_ALTURA[altura].tinta,
        )}
      >
        <Disco inicial={inicial(nombre)} elegida={elegida} />
        <span className="text-tf-body mt-1.5 w-full truncate leading-tight font-semibold md:mt-2">{nombre}</span>{" "}
        {lleva == null ? null : <span className="text-tf-meta tf-tnum max-md:hidden">{ofertas(lleva)}</span>}
      </button>
    </li>
  );
}

function Disco({ inicial: letra, elegida }: { inicial: string; elegida: boolean }) {
  return (
    <span
      aria-hidden="true"
      data-inicial={letra}
      className={cn(
        "bg-rail-foreground text-rail font-display text-tf-lede md:text-tf-title grid size-11.5 flex-none place-items-center rounded-full font-semibold transition-opacity group-hover:opacity-90 before:content-[attr(data-inicial)] md:size-14.5",
        elegida && "ring-rail-foreground inset-ring-rail ring-4 inset-ring-3",
      )}
    />
  );
}

function Barca({
  invitacion,
  elegida,
  onElegir,
}: {
  invitacion: OrganizationInvitation;
  elegida: boolean;
  onElegir: () => void;
}) {
  const espera = esperaDe(invitacion);
  const nombre = deCorreo(invitacion);
  return (
    <button
      type="button"
      aria-pressed={elegida}
      aria-label={`${nombre} ${espera.texto}, ${invitacion.email}, sin aceptar`}
      onClick={onElegir}
      className={cn(
        "-mt-5.75 flex w-22 -translate-x-1/2 cursor-pointer flex-col items-center rounded-md text-center md:-mt-7.25 md:w-28",
        espera.urgente ? "text-sol" : "text-rail-muted",
      )}
    >
      <span
        aria-hidden="true"
        data-inicial={inicial(nombre)}
        className={cn(
          "font-display text-tf-lede md:text-tf-title grid size-11.5 place-items-center rounded-full border-2 border-dashed border-current font-semibold before:content-[attr(data-inicial)] md:size-14.5",
          elegida && "bg-rail-hover",
        )}
      />
      <svg aria-hidden="true" viewBox="0 0 64 15" className="-mt-2.5 h-3 w-14 md:h-4 md:w-18">
        <path d="M0 0h64L53 15H11z" className="fill-current" />
      </svg>
      <span
        className={cn(
          "text-tf-body mt-1.5 w-full truncate leading-tight font-semibold",
          !espera.urgente && "text-rail-foreground",
        )}
      >
        {nombre}
      </span>{" "}
      <span className="text-tf-meta">{espera.texto}</span>
    </button>
  );
}
