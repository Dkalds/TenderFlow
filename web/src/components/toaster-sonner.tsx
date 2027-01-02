"use client";

import { Toaster as SonnerToaster, type ToasterProps } from "sonner";
// La hoja de Sonner como fichero de la app (`'self'`), no solo el `<style>` que
// inyecta al importarse: ese no lleva nonce, y sin `'unsafe-inline'` en
// `style-src` el navegador lo bloquea y el toaster pierde su `position: fixed`
// (C2.8). Con la hoja, el toast sale idéntico píxel a píxel; el `<style>`
// inyectado sigue ahí, redundante.
import "sonner/dist/styles.css";
import { useTheme } from "next-themes";
import { CircleAlert, CircleCheck, Info, TriangleAlert } from "lucide-react";

/**
 * Iconos de contorno del mismo juego que `Aviso` y `PanelError`, con el color
 * del tipo. Sustituyen a los discos rellenos de Sonner.
 */
const ICONOS: ToasterProps["icons"] = {
  success: <CircleCheck className="text-success h-4 w-4" aria-hidden="true" />,
  error: <CircleAlert className="text-destructive h-4 w-4" aria-hidden="true" />,
  warning: <TriangleAlert className="text-warning h-4 w-4" aria-hidden="true" />,
  info: <Info className="text-info h-4 w-4" aria-hidden="true" />,
};

/**
 * Márgenes de abajo: en móvil, encima de la barra de navegación (ver la nota de `Toaster`).
 * El izquierdo es para los avisos con `position: "bottom-left"` (los del Radar): salen junto
 * al menú lateral, no encima; en rem, porque él crece con la letra del navegador.
 */
const ABAJO = {
  offset: { bottom: "calc(24px + var(--alto-barra-inferior))", left: "calc(5.75rem + 24px)" },
  mobileOffset: { bottom: "calc(16px + var(--alto-barra-inferior))" },
} as const;

/**
 * `<Toaster />` de Sonner con el tema y la superficie de la app.
 *
 * Tema: Sonner usa `theme="light"` si no se le dice otra cosa, pero el de la
 * app lo resuelve next-themes (`defaultTheme="system"`): sin esto, los toasts
 * salían como una tarjeta clara sobre la UI oscura. `resolvedTheme` y no
 * `theme`, que con el valor por defecto es literalmente "system".
 *
 * Sin `richColors`: las cajas pastel roja, verde y ámbar son la demo de Sonner,
 * no el idioma de la app. El toast es la tarjeta de la app, y el tipo lo dicen
 * la forma y el color del icono, como en `Aviso`.
 *
 * La piel (fondo, borde y texto desde los tokens, sombra, radio, fuente,
 * descripción en gris y foco) vive en `globals.css`, no en
 * `toastOptions.classNames`: la hoja que Sonner inyecta va sin capa y gana a
 * cualquier utilidad de Tailwind, que viven en `@layer utilities`.
 *
 * Los márgenes de abajo suman `--alto-barra-inferior` (`globals.css`): en móvil
 * el toast sale encima de la barra de navegación, no encima de sus destinos.
 */
export function Toaster() {
  const { resolvedTheme } = useTheme();
  return (
    <SonnerToaster
      theme={resolvedTheme === "light" ? "light" : "dark"}
      position="bottom-right"
      icons={ICONOS}
      toastOptions={{ closeButtonAriaLabel: "Cerrar el aviso" }}
      {...ABAJO}
    />
  );
}
