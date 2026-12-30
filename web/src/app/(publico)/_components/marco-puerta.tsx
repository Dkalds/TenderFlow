import Link from "next/link";
import { TenderFlowLogo } from "@/components/layout/tenderflow-logo";
import { Costa } from "./costa";

/**
 * La pantalla partida de la puerta: a la izquierda el marco pino con la marca y
 * el mapa, a la derecha lo que se viene a hacer (`Puerta`). En móvil el marco se
 * queda en una banda con el logo y la frase.
 *
 * La montan los layouts de `/login`, `/restablecer-contrasena` y
 * `/verificar-correo` y el 404 raíz, no `Puerta`: aquellas páginas son cliente,
 * y desde ellas los contornos del mapa acabarían en su JavaScript, que tiene
 * techo en `bundle-budget.json`. No pide nada a la API, así que se puede entrar
 * aunque la parte pública no conteste.
 */
export function MarcoPuerta({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col lg:grid lg:grid-cols-[minmax(0,6fr)_minmax(0,5fr)]">
      <header className="dark bg-rail text-rail-foreground relative isolate flex flex-col overflow-hidden px-6 py-6 lg:px-14 lg:py-10">
        <Link
          href="/"
          aria-label="TenderFlow — inicio"
          className="focus-visible:ring-ring w-fit rounded-sm focus-visible:ring-2 focus-visible:outline-none"
        >
          <TenderFlowLogo boxSize={30} sobreMarco />
        </Link>
        <p className="font-display mt-5 max-w-[18ch] text-xl leading-[1.1] font-semibold tracking-[-0.025em] text-balance max-lg:max-w-none lg:mt-16 lg:text-4xl xl:text-5xl">
          El radar de licitaciones TI del sector público español.
        </p>
        <Costa tierra className="-z-10 mt-auto hidden translate-x-[8%] translate-y-[6%] lg:block" />
      </header>
      {children}
    </div>
  );
}
