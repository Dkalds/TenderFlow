"use client";

import * as React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { OutveyLogo } from "@/components/layout/outvey-logo";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { CampanaDiferida, MenuCuentaDiferido } from "@/components/layout/menus-diferidos";
import {
  isSpaceVisible,
  CONSOLE_GROUP_ORDER,
  CONSOLE_SPACES,
  type ConsoleSpace,
  GRUPOS_AL_PIE,
  landingHref,
  routeSlug,
  spaceAbsorbing,
} from "@/lib/console-spaces";
import { useAccesoEspacios } from "@/hooks/use-acceso-espacios";
import { useWithFilters } from "@/lib/filters";
import { initDensity } from "@/lib/density";
import { registrarEvento } from "@/lib/analytics";
import { ICONO_CONCEPTO } from "@/lib/iconos";
import { useUiStore } from "@/lib/ui-store";

/**
 * Rail de espacios, el único cromo permanente a la izquierda.
 *
 * Sustituye a la sidebar de 248px con sus once secciones desplegables. La
 * navegación no se pierde: las 25 rutas del dashboard viven ahora en los
 * espacios de `lib/console-spaces.ts`, y las absorbidas siguen siendo
 * alcanzables como `?vista=` (y por redirect desde su URL antigua).
 *
 * Cada destino es su icono y, debajo, su nombre entero en castellano. Hasta
 * 2026-09 el rail medía 56 px y bajo el icono iba un código de tres letras en
 * mono de 8 px (RES, MKT, OPS frente a OPX…) que había que aprenderse, y el
 * nombre real solo existía en un `sr-only`: el nombre accesible salía pegado
 * («RESResumen»). Ahora el texto que se ve es el nombre accesible entero.
 *
 * El rail es el marco del atlas: verde pino en los dos temas, y `sol` (el
 * amarillo de «estás aquí») solo en la pastilla del espacio activo y en el
 * anillo de foco, que en el verde de la marca no se vería sobre este fondo.
 *
 * El marcador de activo es la pastilla detrás del icono y no una caja del
 * ancho del rail: así el nombre dispone de todo el ancho del enlace. El nombre
 * más largo, «Oportunidades», mide unos 84 px a 12 px en Windows (77 a 11 px,
 * medido en /radar); a 84 px de rail salía «Oportunidad…». A 92 quedan 89, con
 * margen para el ~1,5 % que ensancha el texto el Chromium de Linux de la CI.
 * El `truncate` se queda como red, no como plan.
 */

/** Exportado para las cuentas de ancho que dependen de él (`radar-grid.test.ts`). */
export const RAIL_WIDTH = 92;

/** Activo también cuando estás en una ruta heredada que este espacio absorbió. */
export function useActiveSpaceKey(): string | undefined {
  const pathname = usePathname();
  const slug = routeSlug(pathname);
  const direct = CONSOLE_SPACES.find((space) => space.slug === slug);
  if (direct) return direct.key;
  return spaceAbsorbing(slug)?.space.key;
}

function RailButton({ space, active, href }: { space: ConsoleSpace; active: boolean; href: string }) {
  const Icon = space.icon;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Link
          href={href}
          // `space.key`, no la URL: la clave estable sobrevive a renombrar el
          // slug o a que el espacio absorba otra ruta, cosa que el pageview no
          // hace. Mide navegación *desde el rail*, no visitas: entrar por URL
          // guardada o por la paleta de comandos no pasa por aquí.
          onClick={() => registrarEvento("espacio_abierto", { espacio: space.key, origen: "rail" })}
          aria-current={active ? "page" : undefined}
          className={cn(
            // `scroll-mb-4`: al traerlo a la vista, por encima del desvanecido de abajo.
            "group flex w-full flex-none scroll-mb-4 flex-col items-center gap-0.5 rounded-md px-px py-0.5 transition-colors focus-visible:-outline-offset-2",
            active ? "text-rail-foreground" : "text-rail-muted hover:text-rail-foreground",
          )}
        >
          <span
            aria-hidden="true"
            className={cn(
              "grid h-7 w-12 place-items-center rounded-md transition-colors",
              active ? "bg-sol text-sol-foreground" : "group-hover:bg-rail-hover",
            )}
          >
            <Icon className="h-5 w-5" />
          </span>
          <span className="text-tf-micro w-full truncate text-center font-medium">{space.label}</span>
        </Link>
      </TooltipTrigger>
      <TooltipContent side="right">
        <span className="font-medium">{space.label}</span>
        <span className="text-tf-meta text-muted-foreground block max-w-56">{space.description}</span>
      </TooltipContent>
    </Tooltip>
  );
}

/** Los espacios que ve este usuario, en los grupos del rail. Lo comparten el rail y la barra inferior de móvil. */
export function useGruposDeEspacios() {
  const acceso = useAccesoEspacios();
  const spaces = CONSOLE_SPACES.filter((space) => isSpaceVisible(space, acceso));
  return CONSOLE_GROUP_ORDER.map((group) => ({
    group,
    items: spaces.filter((space) => space.group === group),
  })).filter((entry) => entry.items.length > 0);
}

const IconoBuscar = ICONO_CONCEPTO.buscar;

export function ConsoleRail() {
  const activeKey = useActiveSpaceKey();
  const withFilters = useWithFilters();
  const setCommandOpen = useUiStore((s) => s.setCommandOpen);
  const groups = useGruposDeEspacios();

  // La densidad guardada se aplica al cargar, no al llegar el menú de cuenta
  // (diferido), que es donde se cambia.
  React.useEffect(() => {
    initDensity();
  }, []);

  // Con poco alto los destinos se desplazan, y al entrar en Equipo o en Mi perfil
  // el activo quedaba bajo el pliegue. El nº de espacios cuenta: crece al llegar
  // el rol de la organización y empuja a los de abajo.
  const cajaRef = React.useRef<HTMLDivElement>(null);
  const visibles = groups.reduce((total, entry) => total + entry.items.length, 0);
  React.useEffect(() => {
    cajaRef.current?.querySelector<HTMLElement>('[aria-current="page"]')?.scrollIntoView?.({ block: "nearest" });
  }, [activeKey, visibles]);

  return (
    <>
      <nav
        aria-label="Espacios"
        // Una clase y no `style`: el rail se pinta en el HTML del servidor y una
        // CSP sin `'unsafe-inline'` bloquea ese atributo (C2.8). El test la ata
        // a `RAIL_WIDTH`. En rem: con la letra del navegador agrandada, los
        // nombres crecen y el rail con ellos.
        className="bg-rail rail-bajo sticky top-0 hidden h-dvh w-[5.75rem] shrink-0 flex-col items-center gap-1 py-3 [--ring:var(--sol)] md:flex"
      >
        <Link href={withFilters("/resumen")} aria-label="Outvey · ir al resumen" className="mb-3 shrink-0 rounded-md">
          <OutveyLogo showText={false} boxSize={32} sobreMarco />
        </Link>

        {/* `relative`, como toda caja con scroll del dashboard: un absoluto de
            dentro (el `sr-only` que llevó cada destino) colgaba del `<nav>` y no
            de este scroll, y con poco alto (1280×600) alargaba el documento.
            `desvanecer-abajo` y no una barra de scroll: donde no caben todos
            (`rail-bajo`), el último se corta y eso dice que hay más. */}
        <div
          ref={cajaRef}
          className="desvanecer-abajo sin-barra relative flex min-h-0 w-full flex-1 flex-col items-center overflow-y-auto pb-4"
        >
          {groups.map((entry, index) => (
            <React.Fragment key={entry.group}>
              {/* El primer grupo del pie se come el hueco libre: arriba queda lo
                  de cada día y abajo, junto a la cuenta, lo que se configura. */}
              {GRUPOS_AL_PIE.has(entry.group) && !GRUPOS_AL_PIE.has(groups[index - 1]?.group) && (
                <span className="mt-auto" aria-hidden="true" />
              )}
              {index > 0 && <span className="bg-rail-line my-1.5 h-px w-8 flex-none" aria-hidden="true" />}
              {entry.items.map((space) => (
                <RailButton
                  key={space.key}
                  space={space}
                  active={activeKey === space.key}
                  href={withFilters(landingHref(space))}
                />
              ))}
            </React.Fragment>
          ))}
        </div>

        <MenuCuentaDiferido />
      </nav>

      {/* Móvil: arriba, la marca y las tres utilidades que en escritorio viven
          en la barra de ámbito y el rail —buscar, campana y cuenta—; la
          navegación entre espacios baja a la barra inferior
          (`barra-inferior.tsx`), al alcance del pulgar. Hasta 2026-11 aquí iba
          la hamburguesa, y la campana y «Buscar» quedaban al final de la barra
          de ámbito, que en móvil se desplaza en horizontal: fuera de la
          pantalla, a 450 px de scroll que nada anunciaba.

          Sin borde de scroll propio: debajo de esta barra va la de ámbito, no
          el contenido, y el corte con el contenido lo marca el borde de
          aquélla. Fondo sólido y no vidrio: la barra va encima de la columna,
          no encima del contenido. El logotipo es el de la marca
          (`OutveyLogo`), con el wordmark en la display a 16 px. */}
      <header
        data-slot="barra-superior-movil"
        className="bg-rail text-rail-foreground sticky top-0 z-40 flex h-12 flex-none items-center gap-1 pr-2 pl-3 [--ring:var(--sol)] md:hidden"
      >
        <Link
          href={withFilters("/resumen")}
          aria-label="Outvey Sector público · ir al resumen"
          className="min-w-0 rounded-md"
        >
          <OutveyLogo boxSize={28} sobreMarco />
        </Link>
        {/* Los tres botones son los de la consola (`ghost`), pensados para ir
            sobre papel: aquí su tinta y su hover son los del marco, y miden lo
            que un dedo necesita. */}
        <span className="[&_button]:text-rail-foreground [&_button:hover]:bg-rail-hover ml-auto flex flex-none items-center [&_button]:size-11">
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Buscar"
            aria-keyshortcuts="Control+K Meta+K"
            onClick={() => setCommandOpen(true)}
          >
            <IconoBuscar aria-hidden="true" />
          </Button>
          <CampanaDiferida />
          <MenuCuentaDiferido />
        </span>
      </header>
    </>
  );
}
