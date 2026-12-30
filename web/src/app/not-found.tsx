import Link from "next/link";
import { Costa } from "@/app/(publico)/_components/costa";
import { MarcoPuerta } from "@/app/(publico)/_components/marco-puerta";
import { CTA_PRIMARIO, CTA_SECUNDARIO } from "@/app/(publico)/_components/piel-publica";
import { Puerta } from "@/app/(publico)/_components/puerta";
import { cn } from "@/lib/utils";

/**
 * 404 de última instancia: URLs que no caen en ningún grupo de rutas.
 *
 * Quién llega aquí. Una ruta desconocida **sin relación con nada público** la
 * corta antes el proxy, que la trata como privada y devuelve un 307 a `/login`
 * (ver `proxy.ts` y su test). Pero también aterrizan aquí las URLs sin ruta que
 * sí cuelgan de un prefijo público —una ficha con un segmento de más, un enlace
 * viejo de un buscador— y ésas las ve un visitante anónimo. Por eso los destinos
 * son la portada y los índices públicos y no `/resumen`, que para él es otro
 * muro de login.
 *
 * Va con la pantalla partida de la puerta. Las 404 de las rutas que sí existen
 * —un hub sin resultados, una ficha despublicada— las atiende
 * `app/(publico)/not-found.tsx`, que conserva la cabecera y el pie del sitio.
 */
export default function RootNotFound() {
  return (
    <MarcoPuerta fondo={<Costa tierra className="-z-10 mt-auto hidden translate-x-[8%] translate-y-[6%] lg:block" />}>
      <Puerta
        titulo="Esta página no existe"
        lede="Error 404. Puede que el enlace sea antiguo o que la dirección esté mal escrita."
      >
        <div className="flex flex-col gap-3">
          <Link href="/" className={CTA_PRIMARIO}>
            Ir a la portada
          </Link>
          <Link href="/licitaciones" className={cn(CTA_SECUNDARIO, "px-4")}>
            Licitaciones por comunidad autónoma
          </Link>
        </div>
      </Puerta>
    </MarcoPuerta>
  );
}
