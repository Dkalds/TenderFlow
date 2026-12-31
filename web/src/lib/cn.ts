import { type ClassValue, clsx } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

/**
 * `twMerge` con los tamaños propios de `globals.css`: la escala tipográfica
 * (`--text-tf-*`) y el de los campos de formulario (`--text-campo`).
 *
 * Sin configurar, tailwind-merge solo reconoce como tamaño los de Tailwind
 * (`text-xs`, `text-sm`…) y toma cualquier otro `text-*` por un color. Veía
 * `cn("text-tf-body", "text-muted-foreground")` como dos colores en conflicto y
 * se quedaba con el último: el tamaño desaparecía y el texto heredaba el del
 * padre. Le pasaba a todo sitio donde el tamaño compartía `cn()` con un color:
 * el path de fases, las cifras de la ficha y de la tarjeta del tablero, las
 * listas de /empresas. Declarados como tamaños, conviven con el color y se
 * resuelven contra `text-sm` y compañía como cualquier otro tamaño: gana el
 * último. Es lo que deja que el tamaño que un llamador pasa a `Input` o
 * `Textarea` sustituya a su `text-campo`.
 *
 * Un tamaño nuevo en la hoja tiene que entrar también aquí; el test de `cn`
 * lee `globals.css` y falla si falta alguno.
 *
 * Módulo aparte de `utils` para que importar un formateador no traiga
 * tailwind-merge; `PURE` deja al empaquetador descartar la llamada.
 */
const twMerge = /* #__PURE__ */ extendTailwindMerge({
  extend: {
    theme: {
      text: [
        "tf-micro",
        "tf-meta",
        "tf-body",
        "tf-lede",
        "tf-title",
        // eslint-disable-next-line no-restricted-syntax -- es la talla `--text-tf-display`, no la clase retirada `tf-display`
        "tf-display",
        "tf-hero",
        "tf-titular",
        "tf-cifra",
        "tf-portada",
        "tf-dia",
        "tf-dia-corto",
        "campo",
      ],
    },
  },
});

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
