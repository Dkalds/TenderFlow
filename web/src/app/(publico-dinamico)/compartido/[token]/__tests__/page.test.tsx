import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiResponde } from "@/test/respuesta-api";

const entrantes = vi.hoisted(() => ({ actual: new Headers() }));
vi.mock("next/headers", () => ({ headers: async () => entrantes.actual }));

import DossierNoDisponible from "../not-found";
import DossierCompartidoPage from "../page";

const DOSSIER = {
  licitacion_id: "EXP-1/2026",
  titulo: "Mantenimiento SAP",
  expires_at: "2026-11-01T00:00:00Z",
  checklist_cumple: 1,
  checklist_no_cumple: 0,
  checklist_desconocido: 0,
};

const abrir = () => DossierCompartidoPage({ params: Promise.resolve({ token: "abc" }) });

describe("petición del dossier a la API", () => {
  beforeEach(() => {
    vi.stubEnv("API_BASE_URL", "https://api.example.test");
    entrantes.actual = new Headers({
      cookie: "session=abc",
      "x-real-ip": "81.33.120.45",
      "x-forwarded-for": "6.6.6.6",
    });
  });

  it("cuenta por la IP de quien abre el enlace, y no lleva su sesión", async () => {
    vi.stubEnv("API_ORIGIN_SECRET", "s".repeat(64));
    const fetchMock = apiResponde(200, DOSSIER);

    await abrir();

    expect(fetchMock).toHaveBeenCalledExactlyOnceWith("https://api.example.test/api/v1/pursuits/compartido/abc", {
      cache: "no-store",
      redirect: "error",
      headers: { Accept: "application/json", "x-tf-origin-secret": "s".repeat(64), "x-real-ip": "81.33.120.45" },
    });
  });

  it("sin la variable no manda ni el secreto ni la IP", async () => {
    vi.stubEnv("API_ORIGIN_SECRET", "");
    const fetchMock = apiResponde(200, DOSSIER);

    await abrir();

    expect(fetchMock.mock.calls[0][1]?.headers).toEqual({ Accept: "application/json" });
  });
});

it("un enlace caducado dice qué hacer, sin hablar de anuncios ni de códigos CPV", () => {
  render(<DossierNoDisponible />);
  expect(screen.getByRole("heading", { level: 1, name: "Este enlace ya no sirve" })).toBeInTheDocument();
  expect(screen.getByText(/Pide uno nuevo a quien te lo envió/)).toBeInTheDocument();
  expect(screen.getAllByRole("link").map((enlace) => enlace.getAttribute("href"))).toEqual(["/"]);
});
