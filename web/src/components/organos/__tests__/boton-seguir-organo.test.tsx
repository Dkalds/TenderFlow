/**
 * Seguir y dejar de seguir un órgano, siempre con vuelta atrás. La API de estos
 * tests guarda las cuentas: lo que se comprueba tras «Deshacer» es lo que quedaría
 * guardado, no qué función se llamó.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useCuentasResumen, type Cuenta } from "@/hooks/use-cuentas";
import { useOrganizationStore } from "@/lib/organization-store";
import { toast } from "@/lib/toast";
import { conProveedores } from "@/test/proveedores";
import { escrituras, pedidas, respuesta, servir } from "@/test/respuesta-api";
import { BotonSeguirOrgano } from "../boton-seguir-organo";

vi.mock("@/lib/toast", () => ({ toast: Object.assign(vi.fn(), { error: vi.fn(), success: vi.fn() }) }));
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));

const plegar = (nombre: string) => nombre.toLowerCase();
const cuenta = (id: number, nombre: string, organos: string[], nota: string | null = null): Cuenta => ({
  id,
  organization_id: 21,
  nombre,
  nota,
  organo_nombre: organos[0],
  organo_norm: plegar(organos[0]),
  organos: organos.map((organo, i) => ({ id: id * 10 + i, organo_nombre: organo, organo_norm: plegar(organo) })),
  created_at: "2026-09-20T00:00:00Z",
});

let cuentas: Cuenta[];
let etiquetas: Record<string, { id: number; nombre: string; color: string }[]>;
/** Con ella, las escrituras contestan esto. */
let caida: Promise<Response> | null;
/** Con ella, lo que la pantalla relee tras un cambio espera a que se resuelva. */
let relectura: Promise<void> | null;
let sinEtiquetar: boolean;
/** Con ella, el alta se guarda, pero su respuesta no llega. */
let seCorta: boolean;

/** La API de cuentas y etiquetas, con memoria. */
function api(role: "owner" | "viewer" = "owner") {
  let escrito = false;
  return servir(
    async (url, metodo, init) => {
      const ruta = url.split("?")[0].replace("/api/v1", "");
      const cuerpo = init?.body ? JSON.parse(String(init.body)) : {};
      if (metodo !== "GET" && caida) return caida;
      if (ruta === "/cuentas" && metodo === "GET") {
        const releePantalla = escrito;
        escrito = false;
        if (releePantalla) await relectura;
        return cuentas;
      }
      if (ruta === "/cuentas/resumen") {
        if (cuentas.length > 0) await relectura;
        return { filas: [] };
      }
      escrito = true;
      if (ruta === "/etiquetas/aplicar" && sinEtiquetar) return respuesta(503, { detail: "No" });
      if (ruta === "/cuentas") {
        const suya = cuentas.find((c) => c.organos?.some((o) => o.organo_nombre === cuerpo.organo));
        if (suya) return suya;
        const organos: string[] = cuerpo.organos ?? [cuerpo.organo];
        const nueva = cuenta(90 + cuentas.length, cuerpo.nombre ?? organos[0], organos, cuerpo.nota ?? null);
        cuentas = [...cuentas, nueva];
        return seCorta ? respuesta(502, { detail: "No" }) : nueva;
      }
      if (ruta === "/etiquetas/por-objeto") return { por_objeto: etiquetas };
      if (ruta === "/etiquetas/aplicar") {
        (etiquetas[cuerpo.objeto_id] ??= []).push({ id: cuerpo.etiqueta_id, nombre: "", color: "" });
        return {};
      }
      const [, , id, , organoId] = ruta.split("/");
      const suya = cuentas.find((c) => c.id === Number(id));
      if (!suya) return respuesta(404, { detail: "No es tuya" });
      if (metodo === "DELETE" && !organoId) {
        cuentas = cuentas.filter((c) => c !== suya);
        return respuesta(204);
      }
      const quedan = (suya.organos ?? []).filter((o) => o.id !== Number(organoId));
      const nombres = [...quedan.map((o) => o.organo_nombre), ...(cuerpo.organos ?? [])];
      const cambiada = cuenta(suya.id, suya.nombre, nombres, suya.nota);
      cuentas = cuentas.map((c) => (c === suya ? cambiada : c));
      return cambiada;
    },
    [21, 22].map((id) => ({
      id,
      is_personal: false,
      name: `Equipo ${id}`,
      role,
      created_at: "2026-09-01T10:00:00Z",
    })),
  );
}

const pintar = (organo: string, alcance: "organo" | "cliente" = "organo") =>
  render(<BotonSeguirOrgano organo={organo} organoNorm={plegar(organo)} alcance={alcance} />, {
    wrapper: conProveedores(),
  });
const boton = () => screen.getByRole("button");
const listo = () => waitFor(() => expect(boton()).toBeEnabled());
const marcado = (si: boolean) =>
  waitFor(() => {
    expect(boton()).toBeEnabled();
    expect(boton()).toHaveAttribute("aria-pressed", String(si));
  });
/** Pulsa «Deshacer» en el último aviso, que tiene que ser ese. */
async function deshacer(mensaje: string) {
  await waitFor(() => expect(toast).toHaveBeenLastCalledWith(mensaje, expect.anything()));
  const { action } = vi.mocked(toast).mock.lastCall![1] as { action: { label: string; onClick: () => void } };
  expect(action.label).toBe("Deshacer");
  await act(async () => action.onClick());
}
/** Pulsa «Reintentar» en el último aviso de error. */
async function reintentar() {
  const { action } = vi.mocked(toast.error).mock.lastCall![1] as { action: { label: string; onClick: () => void } };
  expect(action.label).toBe("Reintentar");
  await act(async () => action.onClick());
}
const seguidos = () => cuentas.map((c) => [c.nombre, (c.organos ?? []).map((o) => o.organo_nombre)]);

beforeEach(() => {
  cuentas = [];
  etiquetas = {};
  caida = null;
  relectura = null;
  sinEtiquetar = false;
  seCorta = false;
  useOrganizationStore.setState({ activeOrganizationId: 21 });
});
afterEach(() => {
  cleanup();
  useOrganizationStore.setState({ activeOrganizationId: null });
});

describe("seguir", () => {
  it("se marca en el clic, y «Deshacer» lo quita", async () => {
    api();
    pintar("Renfe");
    await listo();
    expect(boton()).toHaveAccessibleName("Seguir a Renfe");

    fireEvent.click(boton());
    await waitFor(() => expect(boton()).toHaveTextContent("Siguiendo"));
    await marcado(true);
    expect(seguidos()).toEqual([["Renfe", ["Renfe"]]]);

    await deshacer("Sigues a Renfe.");
    await marcado(false);
    expect(seguidos()).toEqual([]);
  });

  it("si el servidor dice que no, vuelve a «Seguir» y no avisa de que lo sigues", async () => {
    api();
    pintar("Renfe");
    await listo();
    const { promise, resolve } = Promise.withResolvers<Response>();
    caida = promise;

    fireEvent.click(boton());
    await waitFor(() => expect(boton()).toHaveTextContent("Siguiendo"));
    resolve(respuesta(409, { detail: "Tu plan no admite más." }));
    await marcado(false);
    expect(toast).not.toHaveBeenCalled();
  });
});

describe("dejar de seguir", () => {
  it("en una fila, de un cliente con tres quita solo ese, y «Deshacer» lo devuelve a su cliente", async () => {
    cuentas = [cuenta(7, "Adif", ["Adif", "Adif Alta Velocidad", "Adif Compras"])];
    api();
    pintar("Adif Compras");
    await marcado(true);

    fireEvent.click(boton());
    await waitFor(() => expect(seguidos()).toEqual([["Adif", ["Adif", "Adif Alta Velocidad"]]]));
    await marcado(false);

    await deshacer("Ya no sigues a Adif Compras.");
    await marcado(true);
    expect(seguidos()).toEqual([["Adif", ["Adif", "Adif Alta Velocidad", "Adif Compras"]]]);
  });

  it("al cliente entero, lo rehace con su nombre, su nota, sus órganos y sus etiquetas", async () => {
    cuentas = [cuenta(7, "Grupo Adif", ["Adif", "Adif Compras"], "Renuevan en mayo")];
    etiquetas = { "7": [{ id: 3, nombre: "Transporte", color: "#2563eb" }] };
    api();
    pintar("Adif", "cliente");
    await marcado(true);

    fireEvent.click(boton());
    await waitFor(() => expect(cuentas).toEqual([]));
    await marcado(false);

    await deshacer("Ya no sigues a Grupo Adif.");
    await marcado(true);
    expect(seguidos()).toEqual([["Grupo Adif", ["Adif", "Adif Compras"]]]);
    expect(cuentas[0].nota).toBe("Renuevan en mayo");
    await waitFor(() => expect(etiquetas[String(cuentas[0].id)]?.map((e) => e.id)).toEqual([3]));
  });

  it("en una fila, el único órgano de un cliente se lleva al cliente, y vuelve con su nota", async () => {
    cuentas = [cuenta(7, "Los de Renfe", ["Renfe"], "Hablar con Compras")];
    api();
    pintar("Renfe");
    await marcado(true);

    fireEvent.click(boton());
    await waitFor(() => expect(cuentas).toEqual([]));
    // El aviso nombra lo que se ha ido, que es más que el órgano de la fila.
    await deshacer("Ya no sigues a Los de Renfe.");
    await marcado(true);
    expect(cuentas[0]).toMatchObject({ nombre: "Los de Renfe", nota: "Hablar con Compras" });
  });
});

describe("mientras lo tenías a la vista, el equipo cambió algo", () => {
  it("quitar un órgano no se lleva los que otra persona añadió a su cliente", async () => {
    cuentas = [cuenta(7, "Adif", ["Adif"])];
    api();
    pintar("Adif");
    await marcado(true);
    cuentas = [cuenta(7, "Adif", ["Adif", "Adif Compras"], "Renuevan en mayo")];

    fireEvent.click(boton());
    await waitFor(() => expect(seguidos()).toEqual([["Adif", ["Adif Compras"]]]));
    expect(cuentas[0].nota).toBe("Renuevan en mayo");
    await marcado(false);
  });

  it("dejar al cliente y deshacerlo devuelve también lo que otra persona apuntó", async () => {
    cuentas = [cuenta(7, "Adif", ["Adif"])];
    api();
    pintar("Adif", "cliente");
    await marcado(true);
    cuentas = [cuenta(7, "Adif", ["Adif", "Adif Compras"], "Renuevan en mayo")];

    fireEvent.click(boton());
    await waitFor(() => expect(cuentas).toEqual([]));
    await deshacer("Ya no sigues a Adif.");
    await marcado(true);
    expect(seguidos()).toEqual([["Adif", ["Adif", "Adif Compras"]]]);
    expect(cuentas[0].nota).toBe("Renuevan en mayo");
  });

  // «Deshacer» rehace la cuenta con otro id: la de la pantalla ya no existe, pero se sigue igual.
  it.each(["organo", "cliente"] as const)(
    "dejar (%s) uno que otra persona dejó y recuperó lo deja",
    async (alcance) => {
      cuentas = [cuenta(7, "Adif", ["Adif"])];
      api();
      pintar("Adif", alcance);
      await marcado(true);
      cuentas = [cuenta(91, "Adif", ["Adif"], "Renuevan en mayo")];

      fireEvent.click(boton());
      await waitFor(() => expect(cuentas).toEqual([]));
      await deshacer("Ya no sigues a Adif.");
      await marcado(true);
      expect(cuentas).toMatchObject([{ nombre: "Adif", nota: "Renuevan en mayo" }]);
    },
  );

  it("devolver un órgano a un cliente que se rehízo entretanto lo devuelve al rehecho", async () => {
    cuentas = [cuenta(7, "Grupo Adif", ["Adif", "Adif Compras"])];
    api();
    pintar("Adif Compras");
    await marcado(true);
    fireEvent.click(boton());
    await waitFor(() => expect(toast).toHaveBeenCalled());
    cuentas = [cuenta(91, "Grupo Adif", ["Adif"])];

    await deshacer("Ya no sigues a Adif Compras.");
    await marcado(true);
    expect(seguidos()).toEqual([["Grupo Adif", ["Adif", "Adif Compras"]]]);
  });

  it("si otra persona ya lo seguía, no se ofrece deshacer lo suyo", async () => {
    api();
    pintar("Renfe");
    await listo();
    cuentas = [cuenta(7, "Renfe", ["Renfe"], "Hablar con Compras")];

    fireEvent.click(boton());
    await waitFor(() => expect(toast).toHaveBeenCalledWith("Sigues a Renfe.", undefined));
    await marcado(true);
    expect(cuentas).toHaveLength(1);
  });
});

describe("deshacer", () => {
  it("se puede pulsar antes de que la pantalla se relea", async () => {
    api();
    const ConCifras = () => <span hidden>{useCuentasResumen().data?.filas?.length}</span>;
    render(
      <>
        <ConCifras />
        <BotonSeguirOrgano organo="Renfe" organoNorm="renfe" alcance="organo" />
      </>,
      { wrapper: conProveedores() },
    );
    await listo();
    const { promise, resolve } = Promise.withResolvers<void>();
    relectura = promise;

    fireEvent.click(boton());
    await deshacer("Sigues a Renfe.");
    await waitFor(() => expect(cuentas).toEqual([]));
    resolve();
    await marcado(false);
  });

  it("vuelve a la organización del cambio, aunque ahora mires otra", async () => {
    const fetchMock = api();
    pintar("Renfe");
    await listo();
    fireEvent.click(boton());
    await waitFor(() => expect(toast).toHaveBeenCalled());
    act(() => useOrganizationStore.setState({ activeOrganizationId: 22 }));

    await deshacer("Sigues a Renfe.");
    await waitFor(() => expect(cuentas).toEqual([]));
    const borrado = escrituras(fetchMock).find(([metodo]) => metodo === "DELETE");
    expect(borrado?.[1]).toContain("organization_id=21");
  });

  it("si falla, se puede reintentar: nada se pierde con el aviso", async () => {
    cuentas = [cuenta(7, "Grupo Adif", ["Adif", "Adif Compras"], "Renuevan en mayo")];
    etiquetas = { "7": [{ id: 3, nombre: "Transporte", color: "#2563eb" }] };
    api();
    pintar("Adif", "cliente");
    await marcado(true);
    fireEvent.click(boton());
    await waitFor(() => expect(toast).toHaveBeenCalled());

    caida = Promise.resolve(respuesta(503, { detail: "No" }));
    await deshacer("Ya no sigues a Grupo Adif.");
    await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(1));
    caida = null;
    await reintentar();
    await marcado(true);
    expect(cuentas).toMatchObject([{ nombre: "Grupo Adif", nota: "Renuevan en mayo" }]);
    expect(etiquetas[String(cuentas[0].id)]?.map(({ id }) => id)).toEqual([3]);
  });

  it("si lo que falla es una etiqueta, reintentar no crea al cliente otra vez", async () => {
    cuentas = [cuenta(7, "Adif", ["Adif"])];
    etiquetas = { "7": [{ id: 3, nombre: "Transporte", color: "#2563eb" }] };
    api();
    pintar("Adif", "cliente");
    await marcado(true);
    fireEvent.click(boton());
    await waitFor(() => expect(toast).toHaveBeenCalled());

    sinEtiquetar = true;
    await deshacer("Ya no sigues a Adif.");
    await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(1));
    await marcado(true);
    sinEtiquetar = false;
    await reintentar();
    await waitFor(() => expect(etiquetas[String(cuentas[0].id)]?.map(({ id }) => id)).toEqual([3]));
    expect(cuentas).toHaveLength(1);
  });
});

it("si el cliente se rehízo pero la respuesta no llegó, reintentar le devuelve sus etiquetas", async () => {
  cuentas = [cuenta(7, "Grupo Adif", ["Adif", "Adif Compras"])];
  etiquetas = { "7": [{ id: 3, nombre: "Transporte", color: "#2563eb" }] };
  api();
  pintar("Adif", "cliente");
  await marcado(true);
  fireEvent.click(boton());
  await waitFor(() => expect(toast).toHaveBeenCalled());

  seCorta = true;
  await deshacer("Ya no sigues a Grupo Adif.");
  await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(1));
  await marcado(true);
  await reintentar();
  await waitFor(() => expect(etiquetas[String(cuentas[0].id)]?.map(({ id }) => id)).toEqual([3]));
  expect(cuentas).toHaveLength(1);
});

describe("quien solo puede leer", () => {
  it("ve que se sigue, sin botón, y nada si no se sigue", async () => {
    cuentas = [cuenta(7, "Renfe", ["Renfe"])];
    api("viewer");
    const { container } = pintar("Renfe");
    expect(await screen.findByText("Siguiendo")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
    cleanup();

    const otro = pintar("Aena").container;
    await waitFor(() => expect(pedidas(vi.mocked(fetch), "GET /api/v1/cuentas")).toHaveLength(2));
    expect(otro).toBeEmptyDOMElement();
    expect(container).toBeEmptyDOMElement();
    expect(escrituras(vi.mocked(fetch))).toEqual([]);
  });
});

it("cien filas leen lo que se sigue una sola vez", async () => {
  cuentas = [cuenta(7, "Órgano 5", ["Órgano 5"])];
  const fetchMock = api();
  const nombres = Array.from({ length: 100 }, (_, i) => `Órgano ${i}`);
  render(
    <>
      {nombres.map((nombre) => (
        <BotonSeguirOrgano key={nombre} organo={nombre} organoNorm={plegar(nombre)} alcance="organo" />
      ))}
    </>,
    { wrapper: conProveedores() },
  );
  expect(await screen.findByRole("button", { name: "Siguiendo a Órgano 5" })).toBeInTheDocument();
  expect(screen.getAllByRole("button", { name: /^Seguir a/ })).toHaveLength(99);
  expect(pedidas(fetchMock, "/cuentas")).toHaveLength(1);
});
