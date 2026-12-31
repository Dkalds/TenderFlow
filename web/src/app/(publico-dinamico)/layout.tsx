import { headers } from "next/headers";
import { ThemeProvider } from "next-themes";
import { MarcoPublico } from "@/app/(publico)/_components/marco-publico";

/**
 * Layout de lo público que se renderiza en cada petición: el mismo marco y el
 * mismo tema que `(publico)`, con el nonce de la CSP estricta (`src/proxy.ts`).
 *
 * Es un grupo aparte porque leer `headers()` en el layout de `(publico)` sacaría
 * del prerender a toda la superficie indexable, y sin el nonce el navegador
 * bloquea el script que pone el tema. Nada de aquí se indexa: hereda el `noindex`
 * de `app/layout.tsx`.
 */
export default async function PublicoDinamicoLayout({ children }: { children: React.ReactNode }) {
  const nonce = (await headers()).get("x-nonce") ?? undefined;
  return (
    <ThemeProvider attribute="class" defaultTheme="system" nonce={nonce}>
      <MarcoPublico>{children}</MarcoPublico>
    </ThemeProvider>
  );
}
