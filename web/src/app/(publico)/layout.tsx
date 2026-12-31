import type { Metadata } from "next";
import { ThemeProvider } from "next-themes";
import { MarcoPublico } from "./_components/marco-publico";

/**
 * Layout de la superficie pública prerenderizada. Lo público que se renderiza en
 * cada petición cuelga de `(publico-dinamico)`, que sí tiene nonce que dar.
 *
 * Su única responsabilidad de SEO es **revertir el `noindex` heredado**:
 * `app/layout.tsx` marca toda la aplicación como no indexable porque
 * Outvey nació siendo un dashboard privado entero, y ese sigue siendo el
 * default correcto. Lo que se indexa es la excepción, y la excepción se declara
 * aquí, en el grupo de rutas que de verdad es público.
 *
 * No monta `ConsoleFrame` ni la paleta de comandos ni el asistente: son piezas
 * cliente que exigen sesión. Todo el **contenido** que cuelga de este layout se
 * renderiza en servidor, que es lo que un rastreador puede leer; las dos islas
 * cliente que hay —`ThemeProvider` y el ancla con evento del CTA— no aportan
 * texto que dependa de la hidratación.
 *
 * Los providers de la aplicación (react-query, sesión, tooltips, nuqs) no se
 * montan aquí: viven en los grupos que los usan, porque en esta superficie sólo
 * servían para engordar el bundle de una página de marketing y disparar un
 * `GET /auth/me` por visita anónima. Lo que sí monta son dos islas mínimas.
 * `EnlaceSolicitarAcceso` es la del CTA del header, y existe por lo mismo que
 * en la landing: sin su evento, el botón más persistente del sitio sería un
 * punto ciego en la medición; su ancla y su `href` llegan renderizados desde el
 * servidor, así que sin JavaScript el enlace funciona igual. El tema sí hace
 * falta: el variant `dark` del proyecto es class-driven
 * (`@custom-variant dark` en `globals.css`), así que sin la clase `.dark` un
 * visitante con el sistema en oscuro vería la landing en claro. Va **sin**
 * `nonce` a propósito — estas rutas se prerenderizan y su CSP no lo lleva
 * (ver `src/proxy.ts`). Y por lo mismo sin `disableTransitionOnChange`: con
 * él, next-themes inyecta al montar un `<style>` que corta las transiciones, y
 * sin nonce una CSP sin `'unsafe-inline'` lo bloquearía en cada visita (C2.8).
 * Aquí no hay selector de tema; solo se nota si el visitante cambia el del
 * sistema con la página abierta, y entonces los colores transicionan.
 */
export const metadata: Metadata = {
  robots: { index: true, follow: true },
};

export default function PublicoLayout({ children }: { children: React.ReactNode }) {
  return (
    <ThemeProvider attribute="class" defaultTheme="system">
      <MarcoPublico>{children}</MarcoPublico>
    </ThemeProvider>
  );
}
