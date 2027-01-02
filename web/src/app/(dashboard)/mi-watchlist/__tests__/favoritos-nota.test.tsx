/**
 * La pestaña Favoritos: qué ha cambiado en lo que se sigue y la nota personal de
 * cada uno (CU-03), lo que la fila enseña y qué manda al guardar. El PUT y su optimismo están en
 * `hooks/__tests__/use-watchlist-items.test.ts`.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent, within } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";

const { abrir, enJuego, quitar, seguir, toast, mutate, marcarVisto, registrarEvento, consulta, novedades, rol } =
  vi.hoisted(() => ({
    rol: { puedeEscribir: true },
    abrir: vi.fn(),
    enJuego: { data: undefined as Map<string, number> | undefined, isLoading: false },
    quitar: vi.fn(),
    seguir: vi.fn(),
    toast: vi.fn(),
    mutate: vi.fn(),
    marcarVisto: vi.fn((_: undefined, { onSuccess }: { onSuccess: () => void }) => onSuccess()),
    registrarEvento: vi.fn(),
    consulta: {
      data: undefined as unknown,
      error: null as unknown,
      isLoading: false,
      refetch: vi.fn(),
    },
    novedades: { data: undefined as unknown },
  }));

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/hooks/use-watchlist-items", () => ({
  MAX_NOTA_FAVORITO: 2000,
  useWatchlistItems: () => consulta,
  useAddWatchlistItem: () => ({ mutate: seguir }),
  useRemoveWatchlistItem: () => ({ mutateAsync: quitar }),
  useSetWatchlistNota: () => ({ mutate, isPending: false }),
}));
vi.mock("@/lib/toast", () => ({ toast }));
vi.mock("@/hooks/use-pursuits", () => ({ useLicitacionesConPursuit: () => enJuego }));
vi.mock("../_hooks/use-acciones-resultado", () => ({
  useAccionesResultado: () => ({ puede: rol.puedeEscribir, abrir, abriendo: false }),
}));
vi.mock("@/lib/analytics", () => ({ registrarEvento }));
vi.mock("../_hooks/use-desde-ultima-visita", () => ({
  useDesdeUltimaVisita: () => novedades,
  useMarcarVisto: () => ({ mutate: marcarVisto, isPending: false }),
}));
vi.mock("@/hooks/use-etiquetas", () => ({ useEtiquetasDe: () => ({ data: {} }) }));
vi.mock("@/components/etiquetas/etiquetas-objeto", () => ({
  EtiquetasEditor: () => <button type="button">Etiquetar</button>,
}));
vi.mock("@/hooks/use-organization", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organization")>()),
  usePuedeEscribir: () => rol.puedeEscribir,
}));
vi.mock("@/components/pliego/comparacion-bandeja", () => ({ CompararBoton: () => null }));

import { FavoritosPanel } from "../_components/favoritos-panel";

const favorito = (over: Record<string, unknown> = {}) => ({
  id: 1,
  id_externo: "EXP-1",
  created_at: "2026-09-01T00:00:00Z",
  organization_id: 3,
  visibility: "private",
  nota: null,
  titulo: "Implantación SAP",
  importe: 1000,
  estado: "PUB",
  fecha_publicacion: "2026-09-01",
  admite_empresas: false,
  ...over,
});

/** Un favorito que se llama como su expediente y vence dentro de `dias`. */
const queVence = (titulo: string, dias: number, estado = "PUB") =>
  favorito({
    id_externo: titulo,
    titulo,
    estado,
    fecha_limite: new Date(Date.now() + dias * 86_400_000).toISOString(),
  });

function pintar(...favoritos: ReturnType<typeof favorito>[]) {
  consulta.data = favoritos;
  render(<FavoritosPanel />, { wrapper: conProveedores() });
}
const lista = () => within(screen.getByRole("region", { name: "Favoritos" }));
const titulos = () =>
  lista()
    .getAllByRole("link")
    .map((enlace) => enlace.textContent);
const pulsar = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const redactar = (value: string) => fireEvent.change(screen.getByRole("textbox"), { target: { value } });

beforeEach(() => {
  rol.puedeEscribir = true;
  consulta.error = null;
  novedades.data = undefined;
  Object.assign(enJuego, { data: undefined, isLoading: false });
});

describe("La banda y los cambios", () => {
  const novedad = (licitacion_id: string | null, titulo: string, subtipo = "plazo_ampliado") => ({
    subtipo,
    titulo,
    detalle: "Antes cerraba el 12/01/2027.",
    licitacion_id,
    cuando: "2026-12-30T10:00:00Z",
  });

  it("hasta saber si algo ha cambiado no dice que no haya cambios", () => {
    pintar(queVence("A", 5), queVence("B", 9));
    expect(screen.getByRole("heading", { name: "Sigues 2." })).toBeInTheDocument();
    expect(screen.queryByText(/cambia(do|r|s)\b/)).toBeNull();
  });

  const desde = (items: ReturnType<typeof novedad>[], ventana_recortada = false) => ({
    desde: "2026-12-28T09:00:00Z",
    items,
    ventana_recortada,
  });
  const cambios = () => within(screen.getByRole("region", { name: "Cambios" }));

  it("sin cambios lo dice con su fecha, y no pinta un apartado vacío", () => {
    novedades.data = desde([]);
    pintar(queVence("A", 5));
    expect(screen.getByRole("heading", { name: /Sin cambios desde el 28 dic\./ })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Cambios" })).toBeNull();
    expect(registrarEvento).toHaveBeenCalledExactlyOnceWith("espacio_abierto", {
      espacio: "mi-watchlist",
      origen: "pantalla",
      banda: "desde_ultima_visita",
    });
  });

  it("enseña lo que cambió en lo que sigues y lo que movió el equipo, y se da por visto", () => {
    novedades.data = desde([
      novedad("A", "Plazo ampliado al 16/01/2027"),
      novedad("OTRA", "Mantenimiento SAP de la Diputación", "pursuit"),
      novedad(null, "Oportunidad sin expediente", "pursuit"),
    ]);
    pintar(queVence("A", 5), queVence("B", 9));

    expect(screen.getByRole("heading", { name: /3 cambios desde el 28 dic\./ })).toBeInTheDocument();
    pulsar("Ver los 3 cambios");
    expect(screen.getByRole("region", { name: "Cambios" })).toHaveFocus();
    const [plazo, equipo, suelta] = cambios().getAllByRole("listitem");
    expect(plazo).toHaveTextContent("Plazo ampliado al 16/01/2027");
    expect(within(plazo).getByRole("link", { name: "A" })).toBeInTheDocument();
    // Lo del equipo ya es una oportunidad: no se ofrece abrirla otra vez.
    expect(equipo).toHaveTextContent("Tu equipo");
    expect(within(equipo).getByRole("link", { name: "Mantenimiento SAP de la Diputación" })).toBeInTheDocument();
    expect(within(equipo).queryByRole("button")).toBeNull();
    expect(within(suelta).queryByRole("link")).toBeNull();
    expect(suelta).toHaveTextContent("Oportunidad sin expediente");

    pulsar("Marcar todo visto");
    expect(marcarVisto).toHaveBeenCalled();
    // El botón se va con el apartado: el foco pasa a la lista.
    expect(screen.getByRole("region", { name: "Favoritos" })).toHaveFocus();
  });

  it("dice si no se mira más atrás y pliega lo que no cabe", () => {
    // Los documentos que se suben juntos llegan con la misma hora: no son el mismo cambio.
    const consola = vi.spyOn(console, "error");
    novedades.data = desde(Array(8).fill(novedad("A", "Documento nuevo", "documento_nuevo")), true);
    pintar(queVence("A", 5));
    expect(consola).not.toHaveBeenCalled();
    expect(screen.getByText(/que es hasta donde se mira/)).toBeInTheDocument();
    expect(cambios().getAllByRole("listitem")).toHaveLength(6);
    pulsar("Ver los 8");
    expect(cambios().getAllByRole("listitem")).toHaveLength(8);
  });

  it("sin favoritos, lo que movió el equipo se sigue viendo", () => {
    novedades.data = desde([novedad("OTRA", "Mantenimiento SAP", "pursuit")]);
    pintar();
    expect(
      screen.getByRole("heading", { name: /Aún no sigues ninguna\. 1 cambio de tu equipo desde/ }),
    ).toBeInTheDocument();
    expect(cambios().getAllByRole("listitem")).toHaveLength(1);
  });

  it("en el faro solo va lo que sigue a tiempo", () => {
    pintar(queVence("Viva", 5), queVence("Vencida", -3), queVence("Anulada", 5, "ANUL"));
    const enElFaro = screen.getAllByRole("button", { hidden: true }).filter((boton) => boton.tabIndex === -1);
    expect(enElFaro.map((boton) => boton.textContent)).toEqual([expect.stringMatching(/^Viva/)]);
  });
});

describe("Lista de favoritos", () => {
  it("si la carga falla dice que no se pudieron cargar, no que no tienes favoritos", () => {
    consulta.data = undefined;
    consulta.error = new Error("503");
    render(<FavoritosPanel />, { wrapper: conProveedores() });

    expect(screen.getByText("No se pudieron cargar tus favoritos")).toBeInTheDocument();
    expect(screen.queryByText(/No tienes licitaciones marcadas/)).not.toBeInTheDocument();
  });

  it("si falla la lista, lo que ha cambiado se sigue viendo, y no dice que no sigas ninguna", () => {
    consulta.data = undefined;
    consulta.error = new Error("503");
    novedades.data = {
      desde: "2026-12-28T09:00:00Z",
      items: [{ subtipo: "adjudicado", titulo: "Adjudicado a Indra", licitacion_id: "A" }],
    };
    render(<FavoritosPanel />, { wrapper: conProveedores() });

    expect(screen.getByText("Adjudicado a Indra")).toBeInTheDocument();
    expect(screen.getByText("No se pudieron cargar tus favoritos")).toBeInTheDocument();
    expect(screen.queryByText(/Aún no sigues ninguna/)).toBeNull();
  });

  it("lo que vence antes va delante, lo vencido al final, y el estado se lee", () => {
    pintar(queVence("Vencida", -3, "ADJ"), queVence("Lejana", 30), queVence("Cercana", 2));

    expect(titulos()).toEqual(["Cercana", "Lejana", "Vencida"]);
    expect(screen.getByText("Adjudicada")).toBeInTheDocument();
    // A la vista y, en la loseta, para el lector de pantalla.
    expect(screen.getAllByText("Venció hace 3 días")).toHaveLength(2);
    expect(screen.getAllByText(/^Cierra en 2 días/)).toHaveLength(2);

    pulsar("Últimas guardadas");
    expect(titulos()).toEqual(["Vencida", "Lejana", "Cercana"]);
  });

  it("lo anulado con el plazo corriendo va al final y sin cuenta atrás", () => {
    pintar(queVence("Anulada en plazo", 2, "ANUL"), queVence("Lejana", 30));

    expect(titulos()).toEqual(["Lejana", "Anulada en plazo"]);
    expect(lista().queryByText(/en 2 días/)).not.toBeInTheDocument();
    expect(screen.queryByText("Sin fecha límite")).not.toBeInTheDocument();
  });

  it("con el rol de solo lectura se anota y se quita, pero no se etiqueta: las etiquetas son del equipo", () => {
    const etiquetar = () => lista().queryAllByRole("button", { name: "Etiquetar" });
    pintar(favorito());
    expect(etiquetar()).toHaveLength(1);
    cleanup();

    rol.puedeEscribir = false;
    pintar(favorito());
    expect(etiquetar()).toHaveLength(0);
    for (const nombre of ["Añadir una nota", /^Quitar de favoritos/])
      expect(lista().getByRole("button", { name: nombre })).toBeInTheDocument();
    expect(lista().queryByRole("button", { name: /^Abrir oportunidad/ })).toBeNull();
  });

  it("quitar se puede deshacer, aunque al quitar la última se vaya la lista", async () => {
    quitar.mockResolvedValue(undefined);
    pintar(favorito({ nota: "Lote 2" }));
    pulsar("Quitar de favoritos: Implantación SAP");
    expect(quitar).toHaveBeenCalledWith("EXP-1");
    cleanup();

    await vi.waitFor(() => expect(toast).toHaveBeenCalledTimes(1));
    const { description, action } = toast.mock.calls[0][1];
    expect([description, action.label]).toEqual(["Implantación SAP", "Deshacer"]);
    action.onClick();
    expect(seguir).toHaveBeenCalledWith("EXP-1");
  });

  it("si no se pudo quitar no dice que se quitó", async () => {
    quitar.mockRejectedValue(new Error("503"));
    pintar(favorito());
    pulsar("Quitar de favoritos: Implantación SAP");
    await vi.waitFor(() => expect(quitar.mock.settledResults[0]?.type).toBe("rejected"));
    expect(toast).not.toHaveBeenCalled();
  });

  it("dice quién convoca y se abre como oportunidad, salvo lo que ya no admite oferta o ya lo es", () => {
    enJuego.data = new Map([["Adjudicada en juego", 7]]);
    const viva = { ...queVence("Viva", 5), organo_contratacion: "Diputación de Cádiz" };
    pintar(
      viva,
      queVence("Vencida", -3),
      queVence("Cerró hace un minuto", -1 / 1440),
      favorito({ id_externo: "Evaluándose sin fecha", estado: "EV" }),
      favorito({ id_externo: "Ya no existe", titulo: null, estado: null }),
      queVence("Anulada", 5, "ANUL"),
      queVence("Adjudicada en juego", -9, "ADJ"),
    );

    expect(lista().getByText("Diputación de Cádiz")).toBeInTheDocument();
    expect(lista().getAllByRole("button", { name: /^Abrir oportunidad/ })).toHaveLength(1);
    pulsar("Abrir oportunidad: Viva");
    expect(abrir).toHaveBeenCalledWith(viva);
    expect(lista().getByRole("link", { name: "En juego: Adjudicada en juego" })).toHaveAttribute(
      "href",
      "/oportunidades/7",
    );
  });

  it("un sistema dinámico en el que aún se entra no está vencido ni cerrado, y se abre como oportunidad", () => {
    const sda = { ...queVence("SDA de nube", -60, "ADJ"), admite_empresas: true };
    pintar(queVence("Vencida", -3), sda, queVence("Cercana", 2), {
      ...queVence("SDA en primera fase", 9, "ADJ"),
      admite_empresas: true,
    });

    // Detrás de lo que cierra y delante de lo vencido; con la primera fase abierta, con su plazo.
    expect(titulos()).toEqual(["Cercana", "SDA en primera fase", "SDA de nube", "Vencida"]);
    const fila = within(lista().getByRole("link", { name: "SDA de nube" }).closest("li")!);
    expect(fila.getByText("Admite empresas")).toBeInTheDocument();
    expect(fila.queryByText(/^Venció/)).toBeNull();
    // Su estado es el que publicó la fuente.
    expect(fila.getByText("Adjudicada")).toBeInTheDocument();
    pulsar("Abrir oportunidad: SDA de nube");
    expect(abrir).toHaveBeenCalledWith(sda);
    const enElFaro = screen.getAllByRole("button", { hidden: true }).filter((boton) => boton.tabIndex === -1);
    expect(enElFaro).toHaveLength(3);
  });

  it("hasta saber cuáles están en juego no ofrece abrirlas otra vez", () => {
    enJuego.isLoading = true;
    pintar(queVence("Viva", 5));
    expect(lista().queryByRole("button", { name: /^Abrir oportunidad/ })).toBeNull();
  });
});

describe("Nota del favorito", () => {
  it("se escribe en la propia fila, con contador, y se guarda", () => {
    pintar(favorito());

    pulsar("Añadir una nota");
    const campo = screen.getByRole("textbox", { name: /Nota sobre Implantación SAP/ });
    expect(campo).toHaveFocus();
    expect(campo).toHaveAttribute("maxLength", "2000");
    redactar("Pedir aclaración del lote 2");
    expect(screen.getByText("27 / 2000")).toBeInTheDocument();
    pulsar("Guardar nota");

    expect(mutate).toHaveBeenCalledWith({ idExterno: "EXP-1", nota: "Pedir aclaración del lote 2" });
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("se lee bajo el título; cancelar no guarda nada y Escape también cierra", () => {
    pintar(favorito({ nota: "Original" }));
    expect(screen.getByText("Original")).toBeInTheDocument();

    pulsar("Editar la nota");
    redactar("Cambiada");
    pulsar("Cancelar");
    expect(screen.getByText("Original")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Editar la nota" })).toHaveFocus();

    pulsar("Editar la nota");
    // El editor vuelve a abrir con la nota vigente, no con el borrador cancelado.
    expect(screen.getByRole("textbox")).toHaveValue("Original");
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "Escape" });
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(mutate).not.toHaveBeenCalled();
  });

  it("vaciar una nota existente la borra", () => {
    pintar(favorito({ nota: "Sobra" }));

    pulsar("Editar la nota");
    redactar("");
    pulsar("Borrar nota");

    expect(mutate).toHaveBeenCalledWith({ idExterno: "EXP-1", nota: "" });
  });
});
