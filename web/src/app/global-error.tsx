"use client";

import { useEffect } from "react";
import { TF_MARK_PATHS, TF_MARK_STROKE, TF_MARK_VIEWBOX } from "@/lib/marca";
import { reportError } from "@/lib/report-error";
import "./global-error.css";

/**
 * Último recinto de contención: un fallo en el layout raíz o en `Providers`
 * ocurre por encima de `(dashboard)/error.tsx`, así que hasta ahora caía en la
 * pantalla por defecto de Next — en inglés, sin marca y sin salida.
 *
 * `global-error` reemplaza el documento entero, incluidos `<html>` y `<body>`:
 * no puede apoyarse en los providers, en los componentes de UI ni en la hoja de
 * la aplicación (el fallo puede venir precisamente de ahí), así que va sin
 * dependencias y con su propia hoja mínima, `global-error.css`.
 *
 * Tres excepciones a esa regla, las tres razonadas:
 *
 * - `report-error`: aquí llegan los errores más graves de la aplicación —los
 *   que dejan la pantalla en blanco— y esta página los pintaba y los olvidaba.
 *   El módulo no tiene dependencias, no toca el DOM y está escrito para no
 *   lanzar nunca. El `digest` que se le enseña al usuario es el mismo que viaja
 *   en el reporte, de modo que un "Código: 1a2b3c" en un correo de soporte se
 *   cruza con la línea del log sin tener que preguntar nada más.
 * - `lib/marca.ts`: solo constantes, aquí el trazo del monograma. Los hex de
 *   la marca están escritos en `global-error.css`, y un test comprueba que
 *   coinciden con `MARCA_HEX`.
 * - La hoja en un fichero importado, no en un `<style>`: esta página la pinta
 *   el cliente, no puede leer el nonce, y una CSP sin `'unsafe-inline'`
 *   bloquearía el `<style>` (C2.8). La hoja respeta el tema del sistema: sin
 *   `next-themes` (es un provider) no hay forma de leer la preferencia
 *   guardada, así que manda la del sistema.
 */

export default function GlobalError({
  error,
  retry,
}: {
  error: Error & { digest?: string };
  /** Vuelve a pedir y a pintar lo que falló (Next 16.3; `reset` solo repinta). */
  retry: () => void;
}) {
  useEffect(() => {
    reportError("global-error", error, undefined, "global-error");
  }, [error]);

  return (
    <html lang="es">
      <head>
        <title>Error · TenderFlow</title>
      </head>
      <body className="ge-cuerpo">
        <main className="ge-main">
          <p className="ge-marca">
            <span className="ge-monograma" aria-hidden="true">
              <svg
                width={16}
                height={16}
                viewBox={TF_MARK_VIEWBOX}
                fill="none"
                stroke="currentColor"
                strokeWidth={TF_MARK_STROKE}
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                {TF_MARK_PATHS.map((d) => (
                  <path key={d} d={d} />
                ))}
              </svg>
            </span>
            TenderFlow
          </p>
          <h1 className="ge-titulo">La aplicación no ha podido arrancar</h1>
          <p className="ge-texto">
            El error ocurrió antes de que cargara la interfaz. Vuelve a intentarlo; si se repite, recarga la página o
            avisa al equipo con el código de abajo.
          </p>
          {error.digest && <p className="ge-codigo">Código: {error.digest}</p>}
          <button type="button" onClick={retry} className="ge-boton">
            Reintentar
          </button>
        </main>
      </body>
    </html>
  );
}
