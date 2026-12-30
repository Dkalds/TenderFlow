import Link from "next/link";
import { Button } from "@/components/ui/button";

/**
 * 404 dentro de la consola: un `notFound()` de una pantalla del dashboard (una
 * oportunidad o una cuenta que ya no existe) o una dirección mal escrita con
 * sesión abierta. El marco sigue en pie, así que basta con decir qué pasó y
 * ofrecer una salida.
 *
 * `h2` y no `h1`: `DashboardShell` ya pinta el `h1` de la página. Sin tarjeta ni
 * icono de interrogación: era el bloque de 404 por defecto de las plantillas,
 * con «Página no encontrada» dentro de una `Card` centrada.
 */
export default function DashboardNotFound() {
  return (
    <section className="w-full max-w-2xl px-4 py-14 md:px-6">
      <h2 className="font-display text-tf-hero leading-tight font-semibold text-balance">Esta pantalla no existe</h2>
      <p className="text-tf-lede text-muted-foreground mt-3 max-w-[52ch]">
        Puede que el enlace sea antiguo, que lo que abría se haya borrado o que la dirección esté mal escrita.
      </p>
      <Button asChild className="mt-6">
        <Link href="/resumen">Ir a Resumen</Link>
      </Button>
    </section>
  );
}
