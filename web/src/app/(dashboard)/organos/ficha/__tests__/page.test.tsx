/**
 * La ficha de un órgano, se siga o no: sus cifras, lo que cierra y vence en doce
 * meses, lo que apunta el equipo y cómo contrata. La API de estos tests contesta con
 * los fixtures de contrato.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { withNuqsTestingAdapter } from "nuqs/adapters/testing";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import FichaOrganoPage from "@/app/(dashboard)/organos/ficha/page";
import type { FichaOrgano } from "@/hooks/use-organos";
import { useOrganizationStore } from "@/lib/organization-store";
import { toast } from "@/lib/toast";
import { diaISOEnDias } from "@/lib/utils";
import { respuestaDeContrato } from "@/test/contrato";
import { irA, router } from "@/test/navegacion-superficial";
import { conProveedores } from "@/test/proveedores";
import { escrituras, pedidas, respuesta, servir } from "@/test/respuesta-api";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/lib/toast", () => ({ toast: Object.assign(vi.fn(), { error: vi.fn(), success: vi.fn() }) }));
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));

let ficha: FichaOrgano;
let seguida: boolean;
/** Con ella, quitar un órgano no contesta hasta que se resuelva. */
let baja: Promise<void> | null;
let estacionalidad: { mes_numero: number; count: number; media: number }[];
let etiquetasCaidas: boolean;
const DETALLE = {
  kpis: { total_licitaciones: 169, con_peso: 0, con_solvencia: 3, modificadas: 0, fin_proximo: 0 },
  mayores_adjudicatarios: [
    { nombre: "INDRA SOLUCIONES", empresa_id: 88, importe: 132_890_749 },
    { nombre: "COS MANTENIMIENTO", empresa_id: null, importe: 111_239_005 },
  ],
  top_scored: [],
  ranking_truncado: false,
};

function pintar(url: string, { rol = "owner", estado = 200 }: { rol?: string; estado?: number } = {}) {
  irA(url);
  const fetchMock = servir(
    async (pedida, metodo) => {
      const ruta = pedida.split("?")[0].replace("/api/v1", "");
      // Lo que tarda en contestar por otra organización: para siempre.
      if (ruta === "/organos/ficha" && pedida.includes("organization_id=22")) return new Promise(() => {});
      if (ruta === "/organos/ficha") return estado === 200 ? ficha : respuesta(estado, { detail: "No" });
      if (ruta.startsWith("/analytics/organos/")) return { ...DETALLE, estacionalidad };
      if (ruta === "/cuentas") return seguida ? [ficha.cuenta] : [];
      if (ruta === "/pursuits") return { items: [], total: 0 };
      if (ruta === "/pursuits/cartera") return [];
      if (ruta === "/etiquetas/por-objeto") return etiquetasCaidas ? respuesta(400, {}) : { por_objeto: {} };
      const quitado = /\/organos\/(\d+)$/.exec(ruta)?.[1];
      if (metodo === "DELETE" && quitado) {
        await baja;
        const cuenta = ficha.cuenta!;
        cuenta.organos = cuenta.organos!.filter(({ id }) => id !== Number(quitado));
        ficha.organos = ficha.organos.filter(({ cuenta_organo_id }) => cuenta_organo_id !== Number(quitado));
        return cuenta;
      }
      if (metodo === "DELETE") {
        seguida = false;
        return respuesta(204);
      }
      return respuesta(404, {});
    },
    [21, 22].map((id) => ({
      id,
      is_personal: false,
      name: `Equipo ${id}`,
      role: rol,
      created_at: "2026-09-01T10:00:00Z",
    })),
  );
  const Proveedores = conProveedores();
  const Nuqs = withNuqsTestingAdapter({ searchParams: url.split("?")[1] });
  const { container } = render(<FichaOrganoPage />, {
    wrapper: ({ children }) => (
      <Nuqs>
        <Proveedores>{children}</Proveedores>
      </Nuqs>
    ),
  });
  return { fetchMock, marcas: (tipo: string) => container.querySelectorAll(`[data-marca="${tipo}"]`) };
}

const deCuenta = "/organos/ficha?cuenta=7";
/** El titular sale antes que la ficha, con el nombre de la dirección: se espera a las dos. */
async function titulo(nombre: string) {
  await screen.findByRole("region", { name: "Tu equipo" });
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(nombre);
}
const lista = () => screen.getByRole("table", { name: /Lo que cierra y lo que vence/ });

beforeEach(() => {
  useOrganizationStore.setState({ activeOrganizationId: 21 });
  seguida = true;
  baja = null;
  etiquetasCaidas = false;
  estacionalidad = [
    { mes_numero: 3, count: 26, media: 26 },
    { mes_numero: 12, count: 33, media: 33 },
    { mes_numero: 8, count: 6, media: 6 },
  ];
  ficha = respuestaDeContrato("/api/v1/organos/ficha");
  ficha.plazos[0].fecha = `${diaISOEnDias(7)}T14:00:00+01:00`;
  ficha.vencimientos.items![0].fecha_fin = diaISOEnDias(90);
});
afterEach(() => useOrganizationStore.setState({ activeOrganizationId: null }));

/** El mismo órgano sin que nadie lo siga: uno solo, sin cuenta ni oportunidades. */
function sinSeguir() {
  seguida = false;
  ficha.cuenta = null;
  ficha.organos = [{ ...ficha.organos[0], cuenta_organo_id: null }];
  ficha.nombre = ficha.organos[0].organo;
  ficha.oportunidades = { ...ficha.oportunidades, activas: 0, items: [] };
}

describe("las cifras", () => {
  it("de un solo órgano van en una tira", async () => {
    sinSeguir();
    pintar(`/organos/ficha?organo=${encodeURIComponent(ficha.nombre)}`);
    await titulo("Aena. Dirección de Contratación");
    expect(screen.queryByRole("table", { name: "Sus órganos" })).toBeNull();
    const cifras = within(screen.getByRole("region", { name: "Cifras" }));
    expect(cifras.getByText("169")).toBeInTheDocument();
    expect(cifras.getByText("93%")).toBeInTheDocument();
    // La lista busca por el nombre, que no es la misma cuenta: se ofrece como búsqueda, no detrás de la cifra.
    expect(cifras.queryByRole("link", { name: /Licitaciones/ })).toBeNull();
    // Sin acotar el cierre: un sistema dinámico sin fecha de fin está entre las abiertas y no lo cumple.
    expect(cifras.getByRole("link")).toHaveAttribute(
      "href",
      `/detalle?${new URLSearchParams({ q: "Aena. Dirección de Contratación" })}`,
    );
    expect(screen.getByRole("link", { name: "Buscar sus licitaciones" })).toHaveAttribute(
      "href",
      `/detalle?${new URLSearchParams({ q: "Aena. Dirección de Contratación", plazo: "todas" })}`,
    );
  });

  it("de varios van en una tabla, cada uno en su fila y sin sumarlos", async () => {
    pintar(deCuenta);
    await titulo("Aena");
    const tabla = within(screen.getByRole("table", { name: "Sus órganos" }));
    // La cabecera y los dos órganos: ni una fila de totales que la API no dio.
    expect(tabla.getAllByRole("row")).toHaveLength(3);
    expect(tabla.queryByText("286")).toBeNull();
  });

  it("si nada cuenta, dice por qué: no es que no publique", async () => {
    sinSeguir();
    Object.assign(ficha.organos[0], { licitaciones: 0, abiertas: 0, vencen: 0, importe: null });
    pintar(`/organos/ficha?organo=${encodeURIComponent(ficha.nombre)}`);
    await titulo(ficha.nombre);
    expect(screen.getByText(/las listas de contratos ya celebrados no entran/)).toBeInTheDocument();
    // Ni «ningún contrato adjudicado», que con esas listas sería mentira.
    expect(screen.queryByRole("region", { name: "Cómo contrata" })).toBeNull();
  });

  it("dice que las fechas de fin de los contratos son estimadas", async () => {
    pintar(deCuenta);
    await titulo("Aena");
    expect(screen.getByText(/La mayoría de las fechas de fin se estiman/)).toBeInTheDocument();
  });
});

describe("los próximos doce meses", () => {
  it("el filtro cambia la línea y la lista a la vez", async () => {
    const { marcas } = pintar(deCuenta);
    await titulo("Aena");
    expect([marcas("plazo").length, marcas("vencimiento").length]).toEqual([1, 1]);
    expect(within(lista()).getAllByRole("row")).toHaveLength(3);

    fireEvent.click(screen.getByRole("button", { name: /^Vencimientos/ }));

    expect([marcas("plazo").length, marcas("vencimiento").length]).toEqual([0, 1]);
    expect(within(lista()).queryByText(/operación de ciberseguridad/)).toBeNull();
    expect(within(lista()).getByText(/Mantenimiento del sistema SAP/)).toBeInTheDocument();
  });

  it("pulsar una marca enseña qué es y qué se puede hacer", async () => {
    const { marcas } = pintar(deCuenta);
    await titulo("Aena");
    const detalle = within(screen.getByRole("group", { name: "Elegido en la línea" }));
    expect(detalle.getByText(/^Cierra el /)).toBeInTheDocument();
    expect(detalle.getByRole("link", { name: /Ver la licitación/ })).toHaveAttribute("href", "/detalle?lic=DIN-2026-1");

    fireEvent.click(marcas("vencimiento")[0]);

    expect(detalle.getByText(/^Vence el .*estimado/)).toBeInTheDocument();
    expect(detalle.getByText(/Consultora Ejemplo SA/)).toBeInTheDocument();
    expect(await detalle.findByRole("button", { name: /Crear oportunidad/ })).toBeInTheDocument();
  });

  it("con teclado se recorren todas, de una en una", async () => {
    pintar(deCuenta);
    await titulo("Aena");
    const detalle = within(screen.getByRole("group", { name: "Elegido en la línea" }));
    expect(detalle.getByRole("button", { name: "Anterior" })).toBeDisabled();
    fireEvent.click(detalle.getByRole("button", { name: "Siguiente" }));
    expect(detalle.getByText(/^Vence el /)).toBeInTheDocument();
    expect(detalle.getByRole("button", { name: "Siguiente" })).toBeDisabled();
  });

  it("662 vencimientos no se salen de la línea, y el total se dice", async () => {
    const base = ficha.vencimientos.items![0];
    ficha.vencimientos.total = 662;
    ficha.vencimientos.items = Array.from({ length: 662 }, (_, i) => ({
      ...base,
      licitacion_id: `V-${i}`,
      fecha_fin: diaISOEnDias((i * 7) % 200),
    }));
    const { marcas } = pintar(deCuenta);
    await titulo("Aena");
    expect(marcas("vencimiento").length).toBeLessThanOrEqual(53);
    expect(screen.getByRole("button", { name: /Vencimientos 662/ })).toBeInTheDocument();
    expect(screen.getByText("1 plazo abierto y 662 contratos que vencen")).toBeInTheDocument();
    // La lista no pinta 663 filas de golpe.
    expect(within(lista()).getAllByRole("row").length).toBeLessThan(20);
  });

  it("sin plazos ni vencimientos lo dice, y no dibuja una línea vacía", async () => {
    ficha.plazos = [];
    ficha.vencimientos = { ...ficha.vencimientos, total: 0, items: [] };
    pintar(deCuenta);
    await titulo("Aena");
    expect(screen.getByText(/Nada cierra ni vence en los próximos doce meses/)).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: /Lo que cierra y lo que vence/ })).toBeNull();
  });
});

describe("tu equipo", () => {
  const equipo = () => within(screen.getByRole("region", { name: "Tu equipo" }));

  it("sin seguirlo explica qué gana el equipo, sin filas vacías", async () => {
    sinSeguir();
    pintar(`/organos/ficha?organo=${encodeURIComponent(ficha.nombre)}`);
    await titulo(ficha.nombre);
    expect(equipo().getByText(/recibe un aviso cuando publica una licitación/)).toBeInTheDocument();
    expect(equipo().queryByText("Nota")).toBeNull();
    expect(await screen.findByRole("button", { name: `Seguir a ${ficha.nombre}` })).toBeInTheDocument();
  });

  it("a quien solo lee no le propone seguirlo", async () => {
    sinSeguir();
    pintar(`/organos/ficha?organo=${encodeURIComponent(ficha.nombre)}`, { rol: "viewer" });
    await titulo(ficha.nombre);
    expect(await equipo().findByText(/Tu equipo no sigue a este órgano/)).toBeInTheDocument();
    expect(equipo().queryByText(/Si lo sigues/)).toBeNull();
  });

  it("siguiéndolo enseña oportunidades, nota y los órganos del cliente", async () => {
    pintar(deCuenta);
    await titulo("Aena");
    expect(equipo().getByRole("link", { name: /operación de ciberseguridad/ })).toHaveAttribute(
      "href",
      "/oportunidades/12",
    );
    expect(equipo().getByText("Lo grande sale por el Consejo de Administración.")).toBeInTheDocument();
    expect(equipo().getAllByRole("button", { name: /^Quitar / })).toHaveLength(2);
  });

  it("quien solo lee no ve acciones de escritura", async () => {
    pintar(deCuenta, { rol: "viewer" });
    await titulo("Aena");
    await screen.findByText("Siguiendo");
    expect(equipo().queryByRole("button")).toBeNull();
    expect(screen.queryByRole("button", { name: /Crear oportunidad|Siguiendo/ })).toBeNull();
  });

  it("si las etiquetas no se pudieron leer, no dice que no haya ninguna", async () => {
    etiquetasCaidas = true;
    const { fetchMock } = pintar(deCuenta, { rol: "viewer" });
    await titulo("Aena");
    // Que falló ya lo dice el aviso general de las consultas.
    await waitFor(() => expect(pedidas(fetchMock, "/etiquetas/por-objeto")).not.toHaveLength(0));
    expect(equipo().queryByText("Ninguna")).toBeNull();
  });

  it("al añadir otro órgano, el foco va al buscador, y al cancelar vuelve al botón", async () => {
    pintar(deCuenta);
    await titulo("Aena");
    fireEvent.click(await equipo().findByRole("button", { name: "Añadir otro órgano" }));
    expect(equipo().getByRole("combobox")).toHaveFocus();
    fireEvent.click(equipo().getByRole("button", { name: "Cancelar" }));
    expect(equipo().getByRole("button", { name: "Añadir otro órgano" })).toHaveFocus();
  });

  it("al dejar de seguir a un cliente, su dirección pasa a la del órgano: la ficha no se cae", async () => {
    const { fetchMock } = pintar(deCuenta);
    fireEvent.click(await screen.findByRole("button", { name: "Siguiendo a Aena" }));
    await waitFor(() =>
      expect(router.replace).toHaveBeenCalledWith(
        `/organos/ficha?organo=${encodeURIComponent("Aena. Dirección de Contratación")}`,
      ),
    );
    expect(escrituras(fetchMock).filter(([metodo]) => metodo === "DELETE")).toHaveLength(1);
  });

  it("quitar el primer órgano de un cliente no te saca de su ficha, y se puede deshacer", async () => {
    const { fetchMock } = pintar(deCuenta);
    await titulo("Aena");
    const { promise, resolve } = Promise.withResolvers<void>();
    baja = promise;
    fireEvent.click(await equipo().findByRole("button", { name: "Quitar Aena. Dirección de Contratación" }));

    // Mientras se guarda, la cabecera sigue hablando del cliente: no ofrece seguir lo que se quita.
    await waitFor(() => expect(pedidas(fetchMock, "DELETE")).toHaveLength(1));
    expect(screen.getByRole("button", { name: "Siguiendo a Aena" })).toBeInTheDocument();
    resolve();
    await waitFor(() => expect(equipo().queryByRole("button", { name: /^Quitar / })).toBeNull());
    expect(router.replace).not.toHaveBeenCalled();
    expect(toast).toHaveBeenCalledWith("Ya no sigues a Aena. Dirección de Contratación.", {
      action: expect.objectContaining({ label: "Deshacer" }),
    });
    expect(pedidas(fetchMock, "DELETE")).toEqual([expect.stringMatching(/\/cuentas\/7\/organos\/70\?/)]);
  });
});

it("al quitar un órgano, la cabecera sigue hablando del cliente aunque se entrara por el nombre", async () => {
  const { fetchMock } = pintar(`/organos/ficha?organo=${encodeURIComponent("Aena. Consejo de Administración")}`);
  await titulo("Aena");
  baja = new Promise(() => {});
  fireEvent.click(await screen.findByRole("button", { name: "Quitar Aena. Dirección de Contratación" }));
  await waitFor(() => expect(pedidas(fetchMock, "DELETE")).toHaveLength(1));
  expect(screen.getByRole("button", { name: "Siguiendo a Aena" })).toBeInTheDocument();
});

it("al cambiar de organización no queda a la vista lo que apuntó la anterior", async () => {
  pintar(`/organos/ficha?organo=${encodeURIComponent("Aena. Consejo de Administración")}`);
  await screen.findByText("Lo grande sale por el Consejo de Administración.");
  act(() => useOrganizationStore.setState({ activeOrganizationId: 22 }));
  await waitFor(() => expect(screen.queryByRole("region", { name: "Tu equipo" })).toBeNull());
});

describe("cuánto tarda en pagar", () => {
  it("dice de qué administración es la cifra, de cuándo y de dónde sale", async () => {
    pintar(deCuenta);
    await titulo("Aena");
    const pago = screen.getByRole("region", { name: "Cuánto tarda en pagar" });
    expect(pago).toHaveTextContent("32,5 días de media");
    expect(pago).toHaveTextContent("Ayuntamiento de Getafe, octubre de 2026, Ministerio de Hacienda");
    expect(pago).toHaveTextContent("media de toda la entidad, no de este órgano ni de un contrato");
    expect(within(pago).getByRole("link")).toHaveAttribute("href", ficha.pagos[0].fuente_url);
  });

  it("sin dato no hay panel, ni un cero", async () => {
    ficha.pagos = [];
    pintar(deCuenta);
    await titulo("Aena");
    expect(screen.queryByText(/en pagar|días de media/)).toBeNull();
  });
});

describe("cómo contrata", () => {
  it("dice quién gana por importe y en qué meses publica", async () => {
    pintar(deCuenta);
    const panel = within(await screen.findByRole("region", { name: "Cómo contrata" }));
    expect(await panel.findByText("INDRA SOLUCIONES")).toBeInTheDocument();
    expect(panel.getByRole("link", { name: /INDRA SOLUCIONES/ })).toHaveAttribute("href", "/competencia/empresa/88");
    expect(panel.queryByRole("link", { name: /COS MANTENIMIENTO/ })).toBeNull();
    expect(panel.getByText("Sobre todo en marzo y diciembre")).toBeInTheDocument();
  });

  it.each([
    ["solo el que destaca, si los siguientes empatan", [9, 4, 4, 4], "Sobre todo en enero"],
    ["ninguno, si publica igual todo el año", [4, 4, 4, 4], null],
  ])("de los meses en que más publica dice %s", async (_caso, porMes, texto) => {
    estacionalidad = porMes.map((media, i) => ({ mes_numero: i + 1, count: media, media }));
    pintar(deCuenta);
    const panel = within(await screen.findByRole("region", { name: "Cómo contrata" }));
    await panel.findByText("Cuándo publica");
    expect(panel.queryByText(/^Sobre todo en/)?.textContent ?? null).toBe(texto);
  });

  it("cuenta el órgano entero: el ámbito que quede en la dirección no lo recorta", async () => {
    const { fetchMock } = pintar(`${deCuenta}&ccaa=Madrid&tecnologia=SAP`);
    const panel = within(await screen.findByRole("region", { name: "Cómo contrata" }));
    await panel.findByText("INDRA SOLUCIONES");
    const [detalle, ...otras] = pedidas(fetchMock, "/analytics/organos/");
    expect(otras).toEqual([]);
    // Con las mismas licitaciones que las cifras de arriba.
    expect(detalle).toMatch(/\?como_ficha=true$/);
  });

  it("con varios órganos pregunta por el elegido, no por la suma", async () => {
    const { fetchMock } = pintar(deCuenta);
    const panel = within(await screen.findByRole("region", { name: "Cómo contrata" }));
    const elegir = await panel.findByRole("combobox", { name: "Órgano" });
    expect(within(elegir).getByRole("option", { name: "Consejo de Administración" })).toBeInTheDocument();
    fireEvent.change(elegir, { target: { value: "Aena. Consejo de Administración" } });
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.map(([entrada]) => String(entrada instanceof Request ? entrada.url : entrada)),
      ).toEqual(
        expect.arrayContaining([expect.stringContaining(encodeURIComponent("Aena. Consejo de Administración"))]),
      ),
    );
  });
});

it("un enlace viejo de Mercado, con el nombre en `organo_q`, abre la ficha", async () => {
  sinSeguir();
  const { fetchMock } = pintar(`/organos/ficha?vista=organos&organo_q=${encodeURIComponent(ficha.nombre)}`);
  await titulo("Aena. Dirección de Contratación");
  expect(pedidas(fetchMock, "/organos/ficha")[0]).toContain("organo=Aena");
});

describe("cuando no hay ficha", () => {
  it("un nombre a medias ofrece buscarlo en todos los órganos", async () => {
    pintar("/organos/ficha?organo=renfe", { estado: 404 });
    expect(await screen.findByText("Ningún órgano se llama «renfe»")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Buscar «renfe» en todos los órganos/ })).toHaveAttribute(
      "href",
      "/organos?vista=todos&organo_q=renfe",
    );
  });

  it("una cuenta que ya no se sigue lo dice", async () => {
    pintar(deCuenta, { estado: 404 });
    expect(await screen.findByText("Tu equipo ya no sigue a este cliente")).toBeInTheDocument();
  });

  it("un fallo del servidor se puede reintentar, y no se confunde con «no existe»", async () => {
    pintar(deCuenta, { estado: 500 });
    expect(await screen.findByRole("button", { name: "Reintentar" })).toBeInTheDocument();
    expect(screen.queryByText(/ya no sigue/)).toBeNull();
  });
});
