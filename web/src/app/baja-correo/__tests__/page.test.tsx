/**
 * El enlace de baja de un correo (`/baja-correo?…`, adonde redirige la API). Abrirlo
 * no da de baja: lo hace el botón.
 */
import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

import BajaCorreoPage from "@/app/baja-correo/page";
import { conProveedores } from "@/test/proveedores";
import { apiResponde } from "@/test/respuesta-api";

const DIGEST = { k: "clave-de-ana", t: "kid.firma/1" };
const DE_UN_TIPO = { u: "7", tipo: "informe_semanal", t: "kid.firma/2" };

const abrir = async (consulta: Record<string, string | string[]>) =>
  render(await BajaCorreoPage({ searchParams: Promise.resolve(consulta) }), { wrapper: conProveedores() });

describe("/baja-correo", () => {
  it.each([
    [
      "el resumen de alertas",
      DIGEST,
      "Pausar mis alertas",
      "/api/v1/watchlist/rules/baja?k=clave-de-ana&t=kid.firma%2F1",
      "Tus alertas están en pausa",
      "/mi-watchlist",
    ],
    [
      "un tipo de correo",
      DE_UN_TIPO,
      "Dejar de recibirlo",
      "/api/v1/notifications/baja?u=7&tipo=informe_semanal&t=kid.firma%2F2",
      "Ya no recibirás ese correo",
      "/mi-perfil?vista=avisos&baja=1",
    ],
  ])("de %s pregunta primero, y la baja la hace el botón", async (_caso, consulta, boton, ruta, hecho, destino) => {
    const fetchMock = apiResponde(200, { status: "ok" });
    await abrir(consulta);
    expect(fetchMock).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: boton }));

    expect(await screen.findByText(hecho)).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledExactlyOnceWith(ruta, expect.objectContaining({ method: "POST" }));
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByRole("link", { name: /^Ir a/ })).toHaveAttribute("href", destino);
  });

  it("si la firma no vale dice que no ha cambiado nada y dónde hacerlo", async () => {
    apiResponde(403, { detail: "Enlace no válido." });
    await abrir(DIGEST);
    fireEvent.click(screen.getByRole("button", { name: "Pausar mis alertas" }));

    expect(await screen.findByText("El enlace no es válido")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ir a Mi Watchlist" })).toHaveAttribute("href", "/mi-watchlist");
  });

  it("un fallo de la API se puede reintentar", async () => {
    apiResponde(500, { detail: "x" });
    await abrir(DIGEST);
    fireEvent.click(screen.getByRole("button", { name: "Pausar mis alertas" }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pausar mis alertas" })).toBeEnabled();
  });

  it.each([{}, { k: "solo-la-clave" }, { u: "7", t: "x" }, { k: ["a", "b"], t: "x" }])(
    "con el enlace cortado (%o) no ofrece un botón que no haría nada",
    async (consulta) => {
      await abrir(consulta as Record<string, string | string[]>);
      expect(screen.getByText("Falta parte del enlace")).toBeInTheDocument();
      expect(screen.queryByRole("button")).toBeNull();
    },
  );
});
