"use client";

import { Analytics } from "@vercel/analytics/next";
import { SpeedInsights } from "@vercel/speed-insights/next";

/**
 * En la query viajan la pregunta del Investigador, los filtros y los enlaces de un solo uso.
 * Solo pasan los `utm_`, que dicen desde qué enlace público se llega a /login.
 */
function soloLaRuta<T extends { url: string }>(evento: T): T {
  const url = new URL(evento.url);
  const utm = [...url.searchParams].filter(([clave]) => clave.startsWith("utm_"));
  url.search = new URLSearchParams(utm).toString();
  url.hash = "";
  return { ...evento, url: url.href };
}

/** Visitas y rendimiento en Vercel. De cliente: a un componente de servidor no se le pasa `beforeSend`. */
export function MedicionVercel() {
  return (
    <>
      <SpeedInsights beforeSend={soloLaRuta} />
      <Analytics beforeSend={soloLaRuta} />
    </>
  );
}
