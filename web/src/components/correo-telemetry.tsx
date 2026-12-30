"use client";

import * as React from "react";
import { primeraVez, registrarEvento, type EnlaceDeCorreo } from "@/lib/analytics";
import { useSession } from "@/lib/auth";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";

/** `<tipo>.<hora UTC de envío>-<serie>.<enlace>`, como la escribe `marca_de_correo` (`services/email_digest.py`). */
const MARCA =
  /^((resumen|aviso)\.\d{10}-(?:\d{1,2}|immediate|daily|weekly))\.(ficha|interesa|descartar|radar|reglas|segmento|ajustes)$/;

/**
 * Cuenta la llegada desde un correo y quita la marca de la URL.
 *
 * Cuenta la página con sesión y no el enlace: los antivirus de correo visitan
 * cada URL del mensaje, pero no entran.
 */
export function CorreoTelemetry() {
  const { isAuthenticated } = useSession();

  React.useEffect(() => {
    if (!isAuthenticated) return;
    // En un microtask: el parche de `replaceState` de Next lo instala un efecto
    // de un ancestro, que corre después que este.
    queueMicrotask(() => {
      const query = queryActual();
      const partes = MARCA.exec(query.get("correo") ?? "");
      if (!partes) return;
      query.delete("correo");
      reemplazarQuery(query);

      const tipo = partes[2] as "resumen" | "aviso";
      const enlace = partes[3] as EnlaceDeCorreo;
      registrarEvento("espacio_abierto", {
        espacio: "correo",
        origen: "correo",
        ...(tipo === "resumen" ? { resumen_enlace: enlace } : { aviso_enlace: enlace }),
        ...(primeraVez(`correo:${partes[1]}`) === "si" && { correo_nuevo: tipo }),
      });
    });
  }, [isAuthenticated]);

  return null;
}
