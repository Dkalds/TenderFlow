"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useSyncExternalStore } from "react";
import { Check, Info } from "lucide-react";
import { EnlaceIr, SUPERFICIE_PANEL } from "@/components/console/panel";
import { Button, buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import {
  ambitoIntroVista,
  ambitoIntroVistaEnServidor,
  marcarAmbitoIntroVista,
  suscribirAmbitoIntro,
} from "@/components/onboarding/ambito-intro";
import {
  estaDescartado,
  estaDescartadoEnServidor,
  marcarDescartado,
  suscribirDescarte,
} from "@/components/onboarding/descarte";
import {
  debeMostrarse,
  derivarPasos,
  etiquetaProgreso,
  progresoDe,
  progresoParaTelemetria,
  type EstadoPaso,
  type PasoDerivado,
  type Progreso,
} from "@/components/onboarding/pasos";
import { registrarEvento } from "@/lib/analytics";
import { useSenalesOnboarding } from "@/hooks/use-estado-onboarding";
import { useOrganizacionPersonal } from "@/hooks/use-organization";
import { useActiveOrganizationId, useRolActivo } from "@/hooks/use-organization";

const Descubrir = dynamic(() => import("./descubrir"), {
  // Con el ancho y el alto de la búsqueda, para que nada salte al llegar.
  loading: () => (
    <p role="status" className="text-tf-meta text-muted-foreground min-h-7 min-w-0 grow basis-240">
      Cargando búsqueda…
    </p>
  ),
});

/**
 * Primeros pasos — la banda que le faltaba a la entrada.
 *
 * No es un tour, ni un modal, ni un carrusel: el repo tiene un presupuesto de
 * movimiento explícito (`docs/frontend-motion.md`) y una cultura de densidad.
 * Solo se carga la búsqueda si todavía no hay oportunidades.
 *
 * Lo que la hace distinta de un cartel de bienvenida es que **se apaga sola**:
 * el estado sale de la API (`components/onboarding/pasos.ts` documenta de dónde
 * exactamente), de modo que en cuanto los tres pasos están hechos la banda deja
 * de renderizarse, y un usuario veterano no la ve nunca. Mientras se comprueba
 * tampoco aparece: entrar tarde es mejor que abrir la pantalla afirmando una
 * carencia que puede resultar falsa (ADR-014).
 *
 * El botón «Ocultar» es la salida explícita. Al desmontar la sección el foco se
 * quedaría huérfano, así que se avisa al contenedor con `onDescartar` para que
 * lo recoja — el foco no puede caerse al `body` sin más.
 *
 * **Dónde va.** Debajo de «Tu día», para no desplazar la tesis de la pantalla…
 * salvo en una cuenta recién creada. Ahí lo primero que se veía era «sin
 * cambios», cuatro ceros y una agenda vacía, y lo único accionable quedaba
 * debajo. Así que con los tres pasos **confirmados** pendientes la banda sube
 * arriba del todo, y en cuanto hay uno hecho vuelve a su sitio
 * (`posicionDe`). Con alguno sin comprobar se queda abajo: subirla sería
 * afirmar una cuenta vacía que puede no serlo, la misma regla que la tiene
 * oculta mientras carga.
 *
 * **Un solo aviso de inicio** (2026-12-30). Arriba lleva dentro lo que antes
 * eran dos avisos más: qué es el ámbito y que no consta a qué se dedica la
 * empresa (`usePasoPideElPerfil`). A 1440 px no pasa de unos 215 px de alto,
 * para que los concursos empiecen en la primera pantalla.
 */

export type PosicionPrimerosPasos = "arriba" | "abajo";

/** Arriba solo con cero pasos hechos y ninguno por comprobar. */
export function posicionDe(progreso: Progreso): PosicionPrimerosPasos {
  return progreso.hechos === 0 && progreso.sinResolver === 0 ? "arriba" : "abajo";
}

/** Los pasos que se pueden enseñar y sus señales, o `null` si la banda no va. */
function usePasosVisibles() {
  const { descartado, pasos, senales } = usePasos();
  return descartado || !debeMostrarse(pasos) ? null : { pasos, senales };
}

function usePasos() {
  // El descarte se lee como store externo, no en un efecto: así el primer
  // render del cliente ya sabe si la banda está oculta y las tres queries no
  // llegan a lanzarse en quien no las necesita. En servidor no hay preferencia
  // que leer, pero da igual: allí las señales están todas «cargando» y la banda
  // no se pinta de todos modos, así que no hay desajuste de hidratación.
  const descartado = useSyncExternalStore(suscribirDescarte, estaDescartado, estaDescartadoEnServidor);
  const senales = useSenalesOnboarding(!descartado);
  const esPersonal = useOrganizacionPersonal();
  return { descartado, pasos: derivarPasos(senales, esPersonal), senales, esPersonal };
}

/**
 * ¿El paso de la organización ya pide lo que pide el aviso «No nos consta a qué
 * se dedica tu empresa»? Solo con la banda arriba, donde se ve antes que «Para
 * ti», y solo a quien gestiona la organización: a los demás ese paso no les deja
 * declararlo, y el aviso los lleva a su propio perfil.
 */
export function usePasoPideElPerfil(): boolean {
  const visibles = usePasosVisibles();
  const rol = useRolActivo();
  if (!visibles || (rol !== "owner" && rol !== "admin")) return false;
  return posicionDe(progresoDe(visibles.pasos)) === "arriba";
}

/** El estado va en texto, no solo en el icono. */
const ETIQUETA: Record<EstadoPaso, string> = {
  hecho: "hecho",
  pendiente: "pendiente",
  cargando: "comprobando",
  desconocido: "sin comprobar",
};

/** Lo que dice el paso de la organización cuando además falta a qué se dedica la empresa. */
const ganaDelPerfil = (esPersonal: boolean) =>
  `${esPersonal ? "en ella declaras " : ""}a qué se dedica, NIF, certificaciones y facturación: sin ellos, la puntuación no mide si el trabajo encaja y el checklist de cada pliego contesta «desconocido»`;

const PASO = "block h-full px-4 py-1.5 max-md:py-3";
const CTA = "text-primary font-medium whitespace-nowrap max-md:hidden";
const CTA_SOLIDA = buttonVariants({ size: "sm", className: "mt-1.5 mb-1 flex w-fit" });

interface ContenidoPasoProps {
  paso: PasoDerivado;
  /** Lo que falta del perfil, en vez de lo que dice el paso. */
  ganaSinPerfil: string | null;
  /** El primero pendiente: su llamada a la acción es el botón sólido de la banda. */
  primero: boolean;
}

function ContenidoPaso({ paso, ganaSinPerfil, primero }: ContenidoPasoProps) {
  const Icon = paso.icon;
  return (
    <>
      <span className="flex items-center gap-2">
        {paso.estado === "hecho" ? (
          <Check className="text-success h-3.5 w-3.5 flex-none" aria-hidden="true" />
        ) : (
          <Icon className="text-muted-foreground h-3.5 w-3.5 flex-none" aria-hidden="true" />
        )}
        <span className={cn("text-tf-body min-w-0 font-medium", paso.estado === "hecho" && "text-muted-foreground")}>
          {paso.titulo}
        </span>
        <span className="text-tf-micro text-muted-foreground flex-none max-md:ml-auto">{ETIQUETA[paso.estado]}</span>
      </span>
      {/* En móvil, el título y el botón del primero: tres filas cortas y debajo
          ya van los concursos. Lo que falta del perfil sí se dice, porque
          sustituye a un aviso. */}
      <span className="text-tf-meta text-muted-foreground block pl-5.5 first-letter:uppercase">
        <span className={cn("max-md:block", !ganaSinPerfil && "max-md:hidden")}>{ganaSinPerfil ?? paso.gana}. </span>
        {/* El paso entero es el enlace: la llamada a la acción no lleva otro
            dentro, aunque en el primero tenga pinta de botón. */}
        {paso.estado === "pendiente" && <span className={primero ? CTA_SOLIDA : CTA}>{paso.cta}</span>}
      </span>
    </>
  );
}

export function PrimerosPasos({
  onDescartar,
  posicion,
  sinPerfil = false,
}: {
  onDescartar?: () => void;
  /** No consta a qué se dedica la empresa y lo dice el paso de la organización. */
  sinPerfil?: boolean;
  /**
   * El hueco de la pantalla que ocupa esta instancia. La vista monta una en
   * cada hueco y solo se pinta la que coincide con `posicionDe`; las consultas
   * se comparten (misma clave). Sin `posicion` se pinta donde se monte.
   */
  posicion?: PosicionPrimerosPasos;
}) {
  const { descartado, pasos, senales, esPersonal } = usePasos();
  const organizacion = useActiveOrganizationId();
  const ambitoVisto = useSyncExternalStore(suscribirAmbitoIntro, ambitoIntroVista, ambitoIntroVistaEnServidor);

  if (descartado) return null;
  // Mientras se comprueba, la franja del marco espera: si salía y luego la
  // banda iba arriba, la pantalla bajaba y volvía a subir.
  if (posicion === "arriba" && pasos.some((paso) => paso.estado === "cargando")) {
    return <span hidden data-slot="ambito-en-pasos" />;
  }
  if (!debeMostrarse(pasos)) return null;

  const progreso = progresoDe(pasos);
  const sitio = posicionDe(progreso);
  if (posicion && sitio !== posicion) return null;
  // Al pie no se vería al entrar: ahí la explicación sigue en la franja del marco.
  const explicaAmbito = sitio === "arriba" && !ambitoVisto;
  const primero = pasos.find((paso) => paso.estado === "pendiente")?.id;

  function ocultar() {
    marcarDescartado();
    // Si la explicación del ámbito iba aquí dentro, se cierra con la banda: no
    // puede reaparecer como franja al pulsar «Ocultar».
    // shortcut: en una ventana estrecha o baja se da por vista sin haberse visto, separarlo si alguien la echa en falta
    if (explicaAmbito) marcarAmbitoIntroVista();
    // La otra mitad del embudo: los pasos hechos dicen quién se activa, y esto
    // dice quién se planta. La banda sólo se pinta con algo pendiente, así que
    // pulsar aquí es siempre un rechazo, no un «ya está»; `progreso` distingue
    // el rechazo de entrada (`"0"`) del abandono con casi todo hecho (`"2"`),
    // que señalan a problemas distintos. Va antes de `onDescartar` porque ese
    // callback desmonta la sección.
    registrarEvento("onboarding_ocultado", { progreso: progresoParaTelemetria(progreso) });
    onDescartar?.();
  }

  return (
    <section aria-labelledby="resumen-primeros-pasos" className={cn(SUPERFICIE_PANEL, "overflow-hidden")}>
      <div className="flex items-center gap-x-3 px-4 pt-1.5">
        <h2 id="resumen-primeros-pasos" className="text-tf-lede flex-none font-semibold">
          Primeros pasos
        </h2>
        <span className="text-tf-meta text-muted-foreground min-w-0">{etiquetaProgreso(progreso)}</span>
        {/* La franja del marco (`layout/ambito-intro.tsx`) se retira mientras
            este `data-slot` esté en la página, y sale en los mismos anchos. */}
        {explicaAmbito && (
          <p
            data-slot="ambito-en-pasos"
            className="text-tf-meta text-muted-foreground hidden min-w-0 flex-1 items-center gap-1.5 md:flex [@media(max-height:30rem)]:hidden"
          >
            <Info className="h-3.5 w-3.5 flex-none" aria-hidden="true" />
            <span>
              El ámbito filtra las pantallas que llevan su barra: añade filtros con «+ Añadir» y verás cuántas
              licitaciones encajan. Si compartes el enlace, compartes el ámbito.
            </span>
          </p>
        )}
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={ocultar}
          aria-label="Ocultar los primeros pasos"
          className="text-muted-foreground -mr-2.5 ml-auto flex-none"
        >
          Ocultar
        </Button>
      </div>

      <div className="flex flex-wrap items-start gap-x-4 gap-y-2 px-4 py-1.5">
        {senales.pursuit === false && <Descubrir key={organizacion} />}
        {/* El equipo no es un paso: quien trabaja solo no lo hará nunca y la banda
            no podría apagarse. Va como nota, y no cuenta en el progreso. */}
        <p className="text-tf-meta text-muted-foreground flex min-h-7 flex-wrap items-center gap-x-2 gap-y-1">
          Todo es de la organización, no de tu usuario.
          <EnlaceIr href="/equipo">Gestionar el equipo</EnlaceIr>
        </p>
      </div>

      {/* Los tres en una fila; el de la capacidad, más ancho, porque es el que
          más dice. Por debajo de `lg`, en lista. */}
      <ol className="border-divider-subtle divide-divider-subtle divide-y border-t lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1.7fr)] lg:divide-x lg:divide-y-0">
        {pasos.map((paso) => {
          const contenido = (
            <ContenidoPaso
              paso={paso}
              ganaSinPerfil={
                sinPerfil && paso.id === "capacidad" && paso.estado === "pendiente" ? ganaDelPerfil(esPersonal) : null
              }
              primero={paso.id === primero}
            />
          );
          return (
            <li key={paso.id}>
              {paso.estado === "pendiente" ? (
                <Link
                  href={paso.href}
                  className={cn(
                    PASO,
                    "hover:bg-primary-hover active:bg-primary-selected transition-colors focus-visible:-outline-offset-2 active:duration-0",
                  )}
                >
                  {contenido}
                </Link>
              ) : (
                <div className={PASO}>{contenido}</div>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
