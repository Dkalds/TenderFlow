import { render } from "@testing-library/react";
import { expect, it, vi } from "vitest";

type Props = { beforeSend: (evento: { type: string; url: string }) => unknown };
const montados = vi.hoisted((): Record<string, Props> => ({}));
vi.mock("@vercel/analytics/next", () => ({ Analytics: (p: Props) => ((montados.visitas = p), null) }));
vi.mock("@vercel/speed-insights/next", () => ({ SpeedInsights: (p: Props) => ((montados.rendimiento = p), null) }));

import { MedicionVercel } from "@/components/medicion-vercel";

it.each(["visitas", "rendimiento"])("a Vercel no le llega lo escrito en el Investigador (%s)", (medidor) => {
  render(<MedicionVercel />);
  const evento = { type: "pageview", url: "https://outvey.example/investigador?consulta=SAP+en+defensa#x" };
  expect(montados[medidor].beforeSend(evento)).toEqual({
    type: "pageview",
    url: "https://outvey.example/investigador",
  });
  // De qué enlace público se llega a /login sí se mide.
  const campana = { type: "pageview", url: "https://outvey.example/login?utm_content=ficha&redirect=%2Fradar" };
  expect(montados[medidor].beforeSend(campana)).toEqual({
    type: "pageview",
    url: "https://outvey.example/login?utm_content=ficha",
  });
});

it.each(["visitas", "rendimiento"])(
  "del dossier compartido a Vercel le llega la pantalla, no el enlace (%s)",
  (medidor) => {
    render(<MedicionVercel />);
    expect(
      montados[medidor].beforeSend({ type: "pageview", url: "https://outvey.example/compartido/SECRETO" }),
    ).toEqual({ type: "pageview", url: "https://outvey.example/compartido/[token]" });
  },
);
