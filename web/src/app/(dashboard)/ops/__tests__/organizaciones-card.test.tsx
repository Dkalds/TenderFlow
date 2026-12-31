import { describe, expect, it, vi } from "vitest";
import { fireEvent, screen, within } from "@testing-library/react";
import { respuestaDeContrato } from "@/test/contrato";
import { colgada, fallo, montarOps, pedidas } from "./montar-ops";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { OrganizacionesCard } from "../_components/clientes/organizaciones-card";
import ClientesView from "../_components/clientes-view";

// Zeta Consultoría (de equipo, con señales) y Alfa Sistemas (personal, sin ninguna).
const PANEL = respuestaDeContrato("/api/v1/admin/organizaciones");

const montar = (panel: unknown = PANEL, onAbrirFicha: (userId: number) => void = () => {}) =>
  montarOps(<OrganizacionesCard onAbrirFicha={onAbrirFicha} />, () => panel);

const boton = (nombre: string) => screen.findByRole("button", { name: nombre });
const enOrden = () => screen.getAllByRole("button", { expanded: false }).map((b) => b.textContent);
const cifra = (rotulo: string) => screen.getByText(rotulo).closest("[data-slot=stat-cell]")!;

describe("OrganizacionesCard", () => {
  it("la tira resume cuántas hay, cuántas se han parado y cómo va el piloto", async () => {
    montar();
    await boton("Zeta Consultoría");

    expect(cifra("Paradas")).toHaveTextContent("114 días o más sin que entre nadie");
    expect(cifra("Piloto, esta semana")).toHaveTextContent("2 de 5Racha: 1 de 4 semanas seguidas");
    expect(screen.getByText("0, 1, 1, 3, 4, 4, 5, 2")).toBeInTheDocument();
  });

  it("las notas dicen qué cuenta el piloto, qué no llega a contar y qué es un aviso", async () => {
    montar();
    await boton("Zeta Consultoría");

    const piloto = screen.getByText(/El piloto cumple cuando/);
    expect(piloto).toHaveTextContent("Cuenta abrir una oportunidad, moverla o trabajar en ella.");
    expect(piloto).toHaveTextContent("no queda registrado: la cifra puede quedarse corta");
    expect(piloto).not.toHaveTextContent("descartar");
    expect(screen.getByText(/en la organización de un cliente no cuenta/)).toBeInTheDocument();
    expect(screen.getByText(/ya tenía por otra de sus organizaciones cuenta solo en esa/)).toBeInTheDocument();
  });

  it("cada fila dice en qué paso está y sus señales, en el orden que manda la API", async () => {
    montar();
    const fila = within((await boton("Zeta Consultoría")).closest("tr")!);

    expect(enOrden()).toEqual(["Zeta Consultoría", "Alfa Sistemas"]);
    expect(fila.getByText("En uso")).toBeInTheDocument();
    expect(fila.getByText("retiró 16 de 22 oportunidades")).toBeInTheDocument();
    expect(within((await boton("Alfa Sistemas")).closest("tr")!).getByText("Sin tecnologías")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("columnheader", { name: "Organización" }));
    expect(enOrden()).toEqual(["Alfa Sistemas", "Zeta Consultoría"]);
  });

  it("busca por organización o por persona, sin mirar tildes", async () => {
    montar();
    await boton("Zeta Consultoría");
    const buscar = (texto: string) => fireEvent.change(screen.getByRole("searchbox"), { target: { value: texto } });

    buscar("consultoria");
    expect(enOrden()).toEqual(["Zeta Consultoría"]);
    buscar("marta");
    expect(enOrden()).toEqual(["Alfa Sistemas"]);
    buscar("nadie así");
    expect(screen.getByText("Ninguna organización coincide con la búsqueda.")).toBeInTheDocument();
  });

  it("al desplegar una fila salen sus miembros y por qué retiró, y pulsar un nombre pide su ficha", async () => {
    const onAbrirFicha = vi.fn();
    montar(PANEL, onAbrirFicha);
    const zeta = await boton("Zeta Consultoría");
    expect(screen.queryByText("Por qué las retiró")).not.toBeInTheDocument();

    fireEvent.click(zeta);
    expect(zeta).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("No encaja").nextSibling).toHaveTextContent("14");
    expect(screen.getByText("Sin codificar").nextSibling).toHaveTextContent("2");
    expect(screen.getByText("1 invitación pendiente")).toBeInTheDocument();
    expect(screen.getByText("Avisos en la campana en 30 días").nextSibling).toHaveTextContent("12");
    // Sin acceso guardado no se afirma que nunca entrara.
    expect(screen.getByText("luis@zeta.es").closest("li")).toHaveTextContent("Miembro · Sin registro");

    fireEvent.click(screen.getByRole("button", { name: "luis@zeta.es" }));
    expect(onAbrirFicha).toHaveBeenCalledWith(3);

    fireEvent.click(zeta);
    expect(screen.queryByText("Por qué las retiró")).not.toBeInTheDocument();
  });

  it("en la vista, pulsar un nombre abre la ficha de esa persona", async () => {
    const fetchMock = montarOps(
      <ClientesView />,
      (url) => (url.startsWith("/api/v1/admin/users/") ? respuestaDeContrato("/api/v1/admin/users/{user_id}") : PANEL),
      true,
    );
    fireEvent.click(await boton("Zeta Consultoría"));
    fireEvent.click(screen.getByRole("button", { name: "luis@zeta.es" }));

    expect(await screen.findByRole("dialog", { name: "Ana" })).toBeInTheDocument();
    expect(pedidas(fetchMock)).toContain("/api/v1/admin/users/3");
  });

  it("dice qué no está en la lista: el tope, las omitidas y quien no ha abierto la consola", async () => {
    montar({ ...PANEL, truncado: true });

    expect(await screen.findByText(/Se listan 200 organizaciones como mucho/)).toBeInTheDocument();
    expect(screen.getByText(/1 organización no sale en la lista/)).toBeInTheDocument();
    expect(screen.getByText("nuevo@beta.es")).toBeInTheDocument();
  });

  it("sin organizaciones lo dice", async () => {
    montar({ ...PANEL, organizaciones: [] });
    expect(await screen.findByText("Aún no hay ninguna organización con cuentas activas.")).toBeInTheDocument();
  });

  it("mientras carga no enseña ninguna cifra", () => {
    montar(colgada());
    expect(cifra("Paradas")).not.toHaveTextContent(/\d/);
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("si falla lo dice, sin tabla vacía, y reintenta", async () => {
    const fetchMock = montar(fallo());
    fireEvent.click(await boton("Reintentar"));

    expect(screen.queryByText("Paradas")).not.toBeInTheDocument();
    await vi.waitFor(() => expect(pedidas(fetchMock).length).toBeGreaterThan(1));
  });
});
