/** CU-02 — la ficha flotante (`ficha-flotante.tsx`): `?ver=` pinta la ficha junto a la pantalla actual. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { withNuqsTestingAdapter, type UrlUpdateEvent } from "nuqs/adapters/testing";

const { push, consulta } = vi.hoisted(() => ({
  push: vi.fn(),
  consulta: { estado: { data: undefined as unknown, error: null as unknown } },
}));

vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/hooks/use-licitacion", () => ({
  useLicitacion: () => ({ ...consulta.estado, refetch: vi.fn() }),
}));
vi.mock("@/components/detail-inspector", () => ({
  DetailInspector: (props: { licitacion: { titulo: string }; onClose: () => void; onExpandir: () => void }) => (
    <div>
      <h2>{props.licitacion.titulo}</h2>
      <button onClick={props.onClose}>Cerrar ficha</button>
      <button onClick={props.onExpandir}>Abrir la ficha completa</button>
    </div>
  ),
}));

import { FichaFlotante } from "../ficha-flotante";

/** Los anchos de `use-media-query.ts`; jsdom no evalúa media queries. */
const TABLETA = ["(min-width: 48rem)"];
const ESCRITORIO = [...TABLETA, "(min-width: 80rem)"];

/** Monta con `?ver=EXP-1` y las media queries de `casan` (ninguna es el móvil). */
function montar(casan: string[] = []) {
  const original = window.matchMedia;
  vi.spyOn(window, "matchMedia").mockImplementation((query) => ({
    ...original(query),
    matches: casan.includes(query),
  }));
  const onUrlUpdate = vi.fn<(evento: UrlUpdateEvent) => void>();
  render(
    <>
      <button>Otra licitación</button>
      <input aria-label="Buscar" />
      <FichaFlotante />
    </>,
    { wrapper: withNuqsTestingAdapter({ searchParams: "?ver=EXP-1", onUrlUpdate }) },
  );
  return onUrlUpdate;
}

type Espia = ReturnType<typeof montar>;

async function esperarCierre(onUrlUpdate: Espia) {
  await vi.waitFor(() => expect(onUrlUpdate).toHaveBeenCalledOnce());
  expect(onUrlUpdate.mock.calls[0][0].searchParams.get("ver")).toBeNull();
}

/** nuqs escribe la URL en diferido: se le da tiempo antes de afirmar que no la tocó. */
async function esperarQueSigaAbierta(onUrlUpdate: Espia) {
  await new Promise((resolver) => setTimeout(resolver, 100));
  expect(onUrlUpdate).not.toHaveBeenCalled();
}

beforeEach(() => {
  consulta.estado = { data: { id_externo: "EXP-1", titulo: "Mantenimiento SAP" }, error: null };
});
afterEach(() => {
  vi.restoreAllMocks();
  push.mockReset();
});

describe("FichaFlotante", () => {
  it("en tableta pinta la ficha sin velo y pulsar fuera no la cierra", async () => {
    const onUrlUpdate = montar(TABLETA);

    expect(screen.getByRole("heading", { name: "Mantenimiento SAP" })).toBeInTheDocument();
    // Sin velo: lo que hay debajo sigue accesible y pulsable.
    expect(screen.getByRole("button", { name: "Otra licitación" })).toBeVisible();
    fireEvent.pointerDown(screen.getByRole("button", { name: "Otra licitación" }));
    expect(screen.getByRole("dialog", { name: "Ficha de la licitación" })).toBeInTheDocument();
    await esperarQueSigaAbierta(onUrlUpdate);
  });

  it("en el móvil es modal: lo de detrás, que el panel tapa, sale del recorrido del teclado", () => {
    montar();

    expect(screen.getByRole("dialog", { name: "Ficha de la licitación" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Otra licitación" })).not.toBeInTheDocument();
  });

  it("la X quita `ver` de la URL, y «Ficha completa» lleva a /detalle", async () => {
    const onUrlUpdate = montar();

    fireEvent.click(screen.getByRole("button", { name: "Abrir la ficha completa" }));
    expect(push).toHaveBeenCalledWith("/detalle?lic=EXP-1&ficha=completa");

    fireEvent.click(screen.getByRole("button", { name: "Cerrar ficha" }));
    await esperarCierre(onUrlUpdate);
  });

  it("si la ficha no carga, lo dice con su reintento", () => {
    consulta.estado = { data: undefined, error: new Error("boom") };
    montar();

    expect(screen.getByRole("alert")).toHaveTextContent("No se pudo abrir la ficha");
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeInTheDocument();
  });
});

describe("FichaFlotante anclada (≥ xl)", () => {
  it("es una columna del marco, no un panel encima, y Esc la cierra quitando `ver` de la URL", async () => {
    const onUrlUpdate = montar(ESCRITORIO);

    expect(screen.getByRole("heading", { name: "Mantenimiento SAP" })).toBeInTheDocument();
    // Ni `Sheet` ni `Dialog`: lo que hay debajo no queda tapado ni inerte.
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Otra licitación" })).toBeVisible();

    fireEvent.keyDown(window, { key: "Escape" });
    await esperarCierre(onUrlUpdate);
  });

  it("Esc dentro de un campo de texto no la cierra", async () => {
    const onUrlUpdate = montar(ESCRITORIO);
    fireEvent.keyDown(screen.getByRole("textbox", { name: "Buscar" }), { key: "Escape" });
    await esperarQueSigaAbierta(onUrlUpdate);
  });
});
