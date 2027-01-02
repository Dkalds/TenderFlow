/**
 * Mercado de punta a punta: una sola petición sirve a las tres pestañas y a todas las
 * tecnologías, un enlace antiguo abre la pestaña donde vive hoy lo que buscaba, y un
 * fallo no se parece a un mercado vacío.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import { mensajePorEstado } from "@/lib/api-client";
import { setJSON } from "@/lib/storage";
import { irA } from "@/test/navegacion-superficial";
import { conProveedores } from "@/test/proveedores";
import { apiDoble, type Contestacion } from "@/test/respuesta-api";
import { MERCADO } from "./datos";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/components/layout/menus-diferidos", () => ({ CampanaDiferida: () => null }));

import MercadoPage from "../page";

const RUTA = "GET /api/v1/analytics/mercado";

function abrir(url = "/mercado", contesta: Contestacion = [200, MERCADO]) {
  irA(url);
  const api = apiDoble({ [RUTA]: contesta });
  render(<MercadoPage />, { wrapper: conProveedores() });
  return api;
}
const titular = (texto: string | RegExp) => screen.findByRole("heading", { level: 2, name: texto });
const pestana = (nombre: string) => screen.getByRole("tab", { name: nombre });
const url = () => window.location.pathname + window.location.search;

beforeEach(() => localStorage.clear());

describe("las pestañas", () => {
  it.each([
    ["", "Panorama", /^6\.678 licitaciones de tecnología en un año\./],
    ["panorama", "Panorama", /^6\.678 licitaciones/],
    ["tecnologias", "Tecnologías", /^Microsoft sube un/],
    ["territorio", "Territorio", /^Madrid y Cataluña publican la mitad\./],
    // Enlaces de antes del rediseño.
    ["tiempo", "Panorama", /^6\.678 licitaciones/],
    ["calendario", "Panorama", /^6\.678 licitaciones/],
    ["cpv", "Tecnologías", /^Paquetes de software, en cabeza\./],
    ["clusters", "Tecnologías", /^Microsoft sube un/],
    ["proyectos", "Tecnologías", /^Microsoft sube un/],
    ["geografia", "Territorio", /^Madrid y Cataluña/],
    ["no-existe", "Panorama", /^6\.678 licitaciones/],
  ])("`?vista=%s` abre %s", async (vista, nombre, frase) => {
    abrir(vista ? `/mercado?vista=${vista}` : "/mercado");
    expect(await titular(frase)).toBeInTheDocument();
    expect(pestana(nombre)).toHaveAttribute("aria-selected", "true");
  });

  it("cambiar de pestaña no pide los datos otra vez", async () => {
    const api = abrir();
    await titular(/^6\.678/);
    fireEvent.click(pestana("Territorio"));
    await titular(/^Madrid y Cataluña/);
    expect(api.llamadas(RUTA)).toHaveLength(1);
  });
});

describe("la tecnología elegida", () => {
  it("se elige en el menú, manda en las tres pestañas, va en la URL y se puede quitar", async () => {
    const api = abrir();
    await titular(/^6\.678/);

    fireEvent.click(screen.getByRole("button", { name: "Toda la tecnología" }));
    const menu = await screen.findByRole("dialog", { name: "Qué tecnología miras" });
    fireEvent.click(within(menu).getByRole("button", { name: /^SAP/ }));
    expect(await titular(/^137 licitaciones de SAP en un año\. Un 29.% menos/)).toBeInTheDocument();
    expect(url()).toBe("/mercado?tecnologia=SAP");

    fireEvent.click(pestana("Tecnologías"));
    await titular(/^SAP baja un/);
    fireEvent.click(pestana("Territorio"));
    await titular(/^Cataluña y Madrid publican/);

    fireEvent.click(screen.getByRole("button", { name: "Quitar SAP y ver toda la tecnología" }));
    await titular(/^Madrid y Cataluña publican/);
    expect(url()).not.toContain("tecnologia=");
    expect(api.llamadas(RUTA)).toHaveLength(1);
  });

  it("al volver recuerda la última, sin escribirla en la URL: acotaría las demás pantallas", async () => {
    setJSON("mercado:tecnologia", "SAP");
    abrir();
    await titular(/^137 licitaciones de SAP/);
    expect(url()).toBe("/mercado");
  });

  it("la de la URL gana a la recordada, y una que no existe enseña todas", async () => {
    setJSON("mercado:tecnologia", "SAP");
    abrir("/mercado?tecnologia=NO_EXISTE");
    await titular(/^6\.678/);
  });
});

describe("los filtros que llegan de otra pantalla", () => {
  it("dice los que aquí no cuentan y, al quitarlos, deja la tecnología que se mira", async () => {
    abrir("/mercado?tecnologia=SAP&ccaa=Madrid&importe_min=100000");
    await titular(/^137 licitaciones de SAP/);
    expect(screen.getByText("2 filtros activos no aplican en esta pantalla.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Quitarlos" }));
    expect(url()).toBe("/mercado?tecnologia=SAP");
    expect(screen.queryByText(/en esta pantalla/)).not.toBeInTheDocument();
  });

  it("avisa de dos tecnologías a la vez, que aquí no se pueden mirar juntas", async () => {
    abrir("/mercado?tecnologia=SAP,ORACLE");
    await titular(/^6\.678/);
    expect(screen.getByText("1 filtro activo no aplica en esta pantalla.")).toBeInTheDocument();
  });

  it("quitarlas no salta a la tecnología que se eligió otro día", async () => {
    setJSON("mercado:tecnologia", "SAP");
    abrir("/mercado?tecnologia=SAP,ORACLE");
    await titular(/^6\.678/);
    fireEvent.click(screen.getByRole("button", { name: "Quitarlo" }));
    expect(url()).toBe("/mercado");
    await titular(/^6\.678/);
  });

  it("un enlace antiguo a una comunidad la abre elegida, y entonces sí cuenta", async () => {
    abrir("/mercado?vista=geografia&ccaa=Catalu%C3%B1a");
    await titular(/^Madrid y Cataluña/);
    const ficha = screen.getByRole("region", { name: "La comunidad elegida" });
    expect(within(ficha).getByRole("heading", { name: "Cataluña" })).toBeInTheDocument();
    expect(screen.queryByText(/en esta pantalla/)).not.toBeInTheDocument();
  });
});

describe("Panorama", () => {
  it("lleva a las que están en plazo con el mismo filtro que cuenta", async () => {
    abrir("/mercado?tecnologia=SAP");
    const enlace = await screen.findByRole("link", { name: "Ver las 7 en plazo" });
    const destino = new URL(enlace.getAttribute("href")!, "http://x");
    expect(destino.pathname).toBe("/detalle");
    expect(destino.searchParams.get("tecnologia")).toBe("SAP");
  });

  it("la curva se recorre con las flechas y dice el mes y el del año anterior", async () => {
    abrir("/mercado?tecnologia=SAP");
    const curva = await screen.findByRole("slider", { name: "Licitaciones de cada mes" });
    fireEvent.keyDown(curva, { key: "End" });
    expect(curva).toHaveAttribute("aria-valuetext", expect.stringMatching(/^diciembre: /));
    fireEvent.keyDown(curva, { key: "ArrowLeft" });
    expect(curva).toHaveAttribute("aria-valuetext", expect.stringMatching(/^noviembre: .* un año antes$/));
  });

  it("con menos de veinte no da medias: enseña las licitaciones que hay", async () => {
    abrir("/mercado?tecnologia=IBM");
    await titular(/^10 licitaciones de IBM/);
    expect(screen.queryByRole("slider")).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /^El presupuesto típico/ })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Mantenimiento de IBM Power/ })).toBeInTheDocument();
    expect(screen.getByText(/^Fuera del total/)).toBeInTheDocument();
  });

  it("sin contratos bastantes no reparte las ofertas en filas a cero", async () => {
    const sinContratos = (a: (typeof MERCADO.ambitos)[number]) =>
      a.codigo === "SAP" ? { ...a, contratos: 0, una_oferta_pct: null } : a;
    abrir("/mercado?tecnologia=SAP", [200, { ...MERCADO, ambitos: MERCADO.ambitos.map(sinContratos) }]);
    expect(await screen.findByText("Ninguno adjudicado en los dos últimos años.")).toBeInTheDocument();
    expect(screen.queryByText("Una sola")).not.toBeInTheDocument();
  });

  it("si muy pocas dicen su presupuesto, no da porcentajes ni un total de 0 €", async () => {
    const sinPresupuesto = (a: (typeof MERCADO.ambitos)[number]) =>
      a.codigo === "SAP"
        ? { ...a, presupuesto_tipico: null, tramos: a.tramos.map((t) => ({ ...t, licitaciones: 0, importe: 0 })) }
        : a;
    abrir("/mercado?tecnologia=SAP", [200, { ...MERCADO, ambitos: MERCADO.ambitos.map(sinPresupuesto) }]);
    expect(await screen.findByRole("heading", { name: "Muy pocas dicen su presupuesto" })).toBeInTheDocument();
    expect(screen.queryByText(/En total/)).not.toBeInTheDocument();
    expect(screen.queryByText(/de las que dicen/)).not.toBeInTheDocument();
  });

  it("una comunidad abre Territorio en ella", async () => {
    abrir();
    fireEvent.click(await screen.findByRole("button", { name: "Cataluña" }));
    await titular(/^Madrid y Cataluña publican/);
    const ficha = screen.getByRole("region", { name: "La comunidad elegida" });
    expect(within(ficha).getByRole("heading", { name: "Cataluña" })).toBeInTheDocument();
  });
});

describe("Tecnologías", () => {
  it("una fila abre el panorama de esa tecnología", async () => {
    abrir("/mercado?vista=tecnologias");
    const tabla = await screen.findByRole("table");
    fireEvent.click(within(tabla).getByRole("button", { name: "Oracle" }));
    await titular(/^227 licitaciones de Oracle/);
    expect(pestana("Panorama")).toHaveAttribute("aria-selected", "true");
  });

  it("ver otro grupo suelta la elegida, que no está en él", async () => {
    abrir("/mercado?vista=tecnologias&tecnologia=SAP");
    await titular(/^SAP baja/);
    fireEvent.click(screen.getByRole("button", { name: "Tipos de proyecto" }));
    await titular(/^Infraestructura y cloud, en cabeza\./);
    expect(url()).toBe("/mercado?vista=tecnologias");
  });

  it("los códigos CPV no se pueden elegir: no son una tecnología", async () => {
    abrir("/mercado?vista=cpv");
    const tabla = await screen.findByRole("table");
    const fila = within(tabla).getByRole("row", { name: /^48000000/ });
    expect(within(fila).queryByRole("button")).not.toBeInTheDocument();
  });

  it("al ordenar por el cambio, las que no se comparan quedan al final", async () => {
    abrir("/mercado?vista=tecnologias");
    const tabla = await screen.findByRole("table");
    fireEvent.click(within(tabla).getByRole("button", { name: /Cambio en un año/ }));
    const nombres = within(tabla)
      .getAllByRole("rowheader")
      .map((celda) => celda.textContent);
    expect(nombres).toEqual(["Microsoft Dynamics / Azure", "Oracle", "SAP"]);
  });
});

describe("Territorio", () => {
  it("el mapa cambia de cifra y la frase con él", async () => {
    abrir("/mercado?vista=territorio");
    await titular(/^Madrid y Cataluña/);
    fireEvent.click(screen.getByRole("button", { name: "Oferta única", pressed: false }));
    await titular(/^En Cataluña, el 57.% de los contratos recibe una sola oferta\./);
  });

  it("un cero que se sabe se pinta como cero, en el mapa y en la tabla", async () => {
    const sinOfertaUnica = (a: (typeof MERCADO.ambitos)[number]) =>
      a.grupo === "todo"
        ? { ...a, comunidades: a.comunidades?.map((c) => (c.ccaa === "Madrid" ? { ...c, una_oferta_pct: 0 } : c)) }
        : a;
    abrir("/mercado?vista=territorio", [200, { ...MERCADO, ambitos: MERCADO.ambitos.map(sinOfertaUnica) }]);
    const tabla = await screen.findByRole("table");
    expect(within(within(tabla).getByRole("row", { name: /^País Vasco/ })).getByText("0")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Oferta única", pressed: false }));
    expect(screen.getByText(/^Madrid: 0.%$/)).toBeInTheDocument();
  });

  it("elegir una comunidad en la tabla la pone al lado del mapa", async () => {
    abrir("/mercado?vista=territorio");
    const tabla = await screen.findByRole("table");
    fireEvent.click(within(tabla).getByRole("button", { name: "País Vasco" }));
    const ficha = screen.getByRole("region", { name: "La comunidad elegida" });
    expect(ficha).toHaveTextContent(/31 en la plataforma del Estado y 220 en la suya/);
  });
});

describe("mientras no hay datos", () => {
  it("lo dice al cargar", () => {
    abrir();
    expect(screen.getByRole("status", { name: "Cargando el mercado" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Toda la tecnología" })).toBeDisabled();
  });

  it("un fallo no se lee como un mercado vacío, y se puede reintentar", async () => {
    const api = abrir("/mercado", [500, {}]);
    expect(await titular("El mercado no se ha podido cargar.")).toBeInTheDocument();
    // La causa, con las palabras del resto de la consola: un 500 no es lo mismo que estar sin conexión.
    expect(screen.getByRole("alert")).toHaveTextContent(mensajePorEstado(500));
    api.respuestas[RUTA] = [200, MERCADO];
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
    await titular(/^6\.678/);
  });
});
