/** CU-02 — la ficha flotante (`ficha-flotante.tsx`): `?ver=` pinta la ficha junto a la pantalla actual. */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { withNuqsTestingAdapter, type UrlUpdateEvent } from "nuqs/adapters/testing";
import type { LicitacionDetail } from "@/lib/licitacion-detail";

const { push, consulta } = vi.hoisted(() => ({
  push: vi.fn(),
  consulta: {
    estado: { data: undefined as unknown, error: null as unknown },
    puntuacion: undefined as unknown,
    pedida: [] as unknown[],
    pathname: "/radar",
  },
}));

vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), usePathname: () => consulta.pathname }));
vi.mock("@/hooks/use-licitacion", () => ({
  useLicitacion: () => ({ ...consulta.estado, refetch: vi.fn() }),
  usePuntuacion: (...args: unknown[]) => {
    consulta.pedida = args;
    return { data: consulta.puntuacion };
  },
}));
vi.mock("@/components/detail-inspector", () => ({
  DetailInspector: (props: { licitacion: LicitacionDetail; onClose: () => void; onExpandir: () => void }) => (
    <div>
      <h2>{props.licitacion.titulo}</h2>
      <output>{JSON.stringify([props.licitacion.score, props.licitacion.risk_flags])}</output>
      {props.licitacion.score_signals && <p role="note">sin perfil</p>}
      <button onClick={props.onClose}>Cerrar ficha</button>
      <button onClick={props.onExpandir}>Abrir la ficha completa</button>
    </div>
  ),
}));

import { FichaFlotante } from "../ficha-flotante";

/** Los anchos de `use-media-query.ts`; jsdom no evalúa media queries. */
const TABLETA = ["(min-width: 48rem)"];
const ESCRITORIO = [...TABLETA, "(min-width: 80rem)"];

const PUNTUACION = {
  puntuada: { id_externo: "EXP-1", score: 77, risk_flags: ["anomaly_price"] },
  signals: { afinidad_origen: "ninguno", perfil: "ok" },
};

/** Monta con `?ver=EXP-1` y las media queries de `casan` (ninguna es el móvil). */
function montar(casan: string[] = [], searchParams = "?ver=EXP-1") {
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
    { wrapper: withNuqsTestingAdapter({ searchParams, onUrlUpdate }) },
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
  consulta.puntuacion = undefined;
  consulta.pathname = "/radar";
});
describe("FichaFlotante", () => {
  it("la ficha sale sin esperar al score", () => {
    montar();
    expect(screen.getByRole("status")).toHaveTextContent("[null,null]");
  });

  it("enseña el score con sus avisos cuando llega", () => {
    consulta.puntuacion = PUNTUACION;
    montar();
    expect(screen.getByRole("status")).toHaveTextContent('[77,["anomaly_price"]]');
  });

  it.each([
    ["/radar", "SAP"],
    ["/resumen", "SAP"],
    ["/cuentas", undefined],
  ])("en %s puntúa con la misma tecnología que su lista: %s", (pathname, tecnologia) => {
    consulta.pathname = pathname;
    montar([], "?ver=EXP-1&tecnologia=SAP,Oracle");
    expect(consulta.pedida).toEqual(["EXP-1", tecnologia]);
  });

  it.each([
    ["/radar", ESCRITORIO, 0], // La lista de al lado ya lo avisa.
    ["/radar", [], 1],
    ["/cuentas", ESCRITORIO, 1],
  ])("en %s con %j, el aviso de perfil sale %i veces", (pathname, casan, veces) => {
    consulta.pathname = pathname;
    consulta.puntuacion = PUNTUACION;
    montar(casan);
    expect(screen.queryAllByRole("note")).toHaveLength(veces);
  });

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

  it("la X quita `ver` de la URL, y «Ficha completa» lleva a /detalle con la pantalla a la que volver", async () => {
    const onUrlUpdate = montar();

    fireEvent.click(screen.getByRole("button", { name: "Abrir la ficha completa" }));
    expect(push).toHaveBeenCalledWith("/detalle?lic=EXP-1&ficha=completa&origen=%2Fradar");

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
