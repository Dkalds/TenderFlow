import { beforeEach, describe, expect, it, vi } from "vitest";
import { obtenerCobertura } from "@/app/(publico)/cobertura/_lib/cobertura-api";
import {
  ErrorApiPublica,
  MIN_ANUNCIOS_INDICE_ORGANOS,
  SITEMAP_POR_FICHERO,
  contarPublicables,
  entradasSitemap,
  hubsOrganoAnunciables,
  listarLicitaciones,
  obtenerHubs,
  obtenerLicitacion,
  obtenerResumenPublico,
} from "../publico-api";

const pedidos = vi.fn();

const ok = (cuerpo: unknown) => ({ ok: true, status: 200, json: async () => cuerpo });
const responde = (cuerpo: unknown) => pedidos.mockResolvedValue(ok(cuerpo));
const sinRed = () => pedidos.mockRejectedValue(new Error("ECONNREFUSED"));
const urlPedida = () => new URL(pedidos.mock.calls[0][0] as string);

/** Agota la espera del reintento, que si no serían 300 ms de reloj real por cada llamada fallida. */
async function trasLaEspera<T>(peticion: Promise<T>): Promise<T> {
  // El rechazo llega mientras avanza el reloj: sin esto contaría como no manejado.
  peticion.catch(() => {});
  await vi.advanceTimersByTimeAsync(300);
  return peticion;
}

beforeEach(() => {
  vi.useFakeTimers();
  pedidos.mockReset();
  vi.stubGlobal("fetch", pedidos);
  vi.stubEnv("API_BASE_URL", "http://backend:8080");
  vi.stubEnv("NEXT_PHASE", undefined);
});

describe("origen y política de caché", () => {
  it.each([
    ["va al backend directamente, porque los rewrites no aplican al fetch del servidor", "http://backend:8080"],
    ["cae en localhost:8080 si no hay API_BASE_URL", undefined],
  ])("%s, con revalidación horaria y JSON", async (_caso, origen) => {
    vi.stubEnv("API_BASE_URL", origen);
    responde({ ccaa: [], cpv: [] });

    await obtenerHubs();

    expect(pedidos).toHaveBeenCalledWith(`${origen ?? "http://localhost:8080"}/api/v1/publico/hubs`, {
      next: { revalidate: 3600 },
      redirect: "error",
      headers: { Accept: "application/json" },
    });
  });

  it.each([
    ["las páginas públicas", obtenerHubs, { ccaa: [], cpv: [] }],
    ["la cobertura", obtenerCobertura, { fuentes: [] }],
  ])("%s se acreditan ante la API como peticiones de la web", async (_n, pedir, cuerpo) => {
    vi.stubEnv("API_ORIGIN_SECRET", "s".repeat(64));
    responde(cuerpo);

    await pedir();

    expect(pedidos).toHaveBeenCalledExactlyOnceWith(
      expect.any(String),
      expect.objectContaining({
        redirect: "error",
        headers: { Accept: "application/json", "x-tf-origin-secret": "s".repeat(64) },
      }),
    );
  });
});

/**
 * «No existe» y «no pude saberlo» son valores distintos: con ISR, el segundo
 * leído como el primero reemplaza en caché una página buena por un 404 indexable.
 */
describe("ausencia confirmada frente a fallo transitorio", () => {
  it.each([404, 410, 400])("un %d es ausencia, y no se reintenta", async (status) => {
    pedidos.mockResolvedValue({ ok: false, status });

    await expect(obtenerLicitacion("R1")).resolves.toBeNull();
    expect(pedidos).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["un error de transporte", () => Promise.reject(new Error("ECONNREFUSED")), null],
    ["un 500", async () => ({ ok: false, status: 500 }), 500],
    ["un 503 (Render despertando)", async () => ({ ok: false, status: 503 }), 503],
    // Es 4xx, pero dice «ahora no», no «no existe».
    ["un 429", async () => ({ ok: false, status: 429 }), 429],
    [
      "un 200 con cuerpo ilegible (la página de error de un proxy)",
      async () => ({ ok: true, status: 200, json: () => Promise.reject(new SyntaxError("Unexpected token '<'")) }),
      200,
    ],
  ])("%s lanza con su estado tras dos intentos exactos", async (_caso, respuesta, estado) => {
    pedidos.mockImplementation(respuesta);

    const error = await trasLaEspera(obtenerLicitacion("R1")).catch((e: unknown) => e);

    expect(error).toBeInstanceOf(ErrorApiPublica);
    expect((error as ErrorApiPublica).estado).toBe(estado);
    expect(pedidos).toHaveBeenCalledTimes(2);
  });

  it.each([
    ["listarLicitaciones", () => listarLicitaciones({})],
    ["obtenerHubs", obtenerHubs],
    ["obtenerResumenPublico", obtenerResumenPublico],
    ["contarPublicables", contarPublicables],
    ["entradasSitemap", () => entradasSitemap(0, 10)],
  ])("%s tampoco devuelve su reserva ante un fallo", async (_nombre, pedir) => {
    sinRed();
    await expect(trasLaEspera<unknown>(pedir())).rejects.toBeInstanceOf(ErrorApiPublica);
  });

  it.each([
    ["un listado", () => listarLicitaciones({ ccaa: "ceuta" }), { items: [], total: 0 }, { items: [], total: 0 }],
    ["un corpus sin hubs", obtenerHubs, { ccaa: [], cpv: [] }, { ccaa: [], cpv: [] }],
    ["un corpus de cero expedientes", contarPublicables, { total: 0 }, 0],
    ["un tramo de sitemap", () => entradasSitemap(0, 10), [], []],
  ])("%s vacío se distingue de un fallo: no lanza", async (_caso, pedir, cuerpo, esperado) => {
    responde(cuerpo);
    await expect(pedir()).resolves.toEqual(esperado);
  });

  it("un fallo aislado se recupera en el segundo intento, tras 300 ms", async () => {
    const hubs = { ccaa: [{ slug: "galicia", total: 10 }], cpv: [{ codigo: "72", total: 5 }] };
    pedidos.mockRejectedValueOnce(new Error("socket hang up")).mockResolvedValue(ok(hubs));

    const peticion = obtenerHubs();
    await vi.advanceTimersByTimeAsync(299);
    expect(pedidos).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(1);
    await expect(peticion).resolves.toEqual(hubs);
    expect(pedidos).toHaveBeenCalledTimes(2);
  });
});

/** El job `frontend` de CI compila sin `API_BASE_URL` a propósito: ahí no hay copia previa que proteger. */
describe("degradación solo en el build deliberadamente sin backend", () => {
  it("sin API_BASE_URL y en fase de build, devuelve la reserva y avisa", async () => {
    vi.stubEnv("API_BASE_URL", undefined);
    vi.stubEnv("NEXT_PHASE", "phase-production-build");
    const aviso = vi.spyOn(console, "warn").mockImplementation(() => {});
    sinRed();

    await expect(trasLaEspera(obtenerHubs())).resolves.toEqual({ ccaa: [], cpv: [], organo: [] });
    await expect(trasLaEspera(contarPublicables())).resolves.toBe(0);
    expect(aviso).toHaveBeenCalled();
  });

  it.each([
    ["con API_BASE_URL configurada, el build falla", "http://backend:8080", "phase-production-build"],
    ["fuera del build, la falta de API_BASE_URL no exime de lanzar", undefined, undefined],
  ])("%s en vez de publicar a ciegas", async (_caso, origen, fase) => {
    vi.stubEnv("API_BASE_URL", origen);
    vi.stubEnv("NEXT_PHASE", fase);
    sinRed();

    await expect(trasLaEspera(contarPublicables())).rejects.toBeInstanceOf(ErrorApiPublica);
  });
});

describe("obtenerLicitacion", () => {
  it("pide el anuncio por su referencia, tal como la da la API", async () => {
    responde({ ref: "UEEtUy8yMDI2_-", titulo: "Obras" });

    await expect(obtenerLicitacion("UEEtUy8yMDI2_-")).resolves.toEqual({ ref: "UEEtUy8yMDI2_-", titulo: "Obras" });
    expect(urlPedida().href).toBe("http://backend:8080/api/v1/publico/licitaciones/UEEtUy8yMDI2_-");
  });

  it.each([
    ["con una barra", "a/b"],
    ["con un carácter escapado", "a%2Fb"],
    ["con un punto", "wp-login.php"],
    ["vacía", ""],
    ["de una longitud que ningún identificador produce", "abcde"],
    ["más larga que el tope de la API", "a".repeat(514)],
  ])("una referencia imposible (%s) no existe, y no se le pregunta a la API", async (_caso, ref) => {
    responde({ ref, titulo: "Obras" });

    await expect(obtenerLicitacion(ref)).resolves.toBeNull();
    expect(pedidos).not.toHaveBeenCalled();
  });
});

describe("listarLicitaciones", () => {
  it.each([
    ["aplica la paginación por defecto", {}, "limit=50&offset=0"],
    [
      "pasa los filtros y la paginación explícita",
      { ccaa: "galicia", cpv: "72", organo: "ayuntamiento-de-madrid", limit: 10, offset: 20 },
      "ccaa=galicia&cpv=72&organo=ayuntamiento-de-madrid&limit=10&offset=20",
    ],
    ["omite los filtros vacíos en vez de mandarlos en blanco", { ccaa: "", cpv: undefined }, "limit=50&offset=0"],
  ])("%s", async (_caso, params, query) => {
    // El total es el real, no el de la página: lo necesita la paginación del hub.
    responde({ items: [{ ref: "R1" }], total: 4321 });

    await expect(listarLicitaciones(params)).resolves.toEqual({ items: [{ ref: "R1" }], total: 4321 });
    expect(urlPedida().search).toBe(`?${query}`);
  });
});

describe("sitemap", () => {
  it("parte en tramos de 10.000, por debajo de los 50.000 que admite Google", () => {
    expect(SITEMAP_POR_FICHERO).toBe(10_000);
  });

  it("contarPublicables lee el total del resumen", async () => {
    responde({ total: 12345 });

    await expect(contarPublicables()).resolves.toBe(12345);
    expect(urlPedida().pathname).toBe("/api/v1/publico/sitemap/resumen");
  });

  it("entradasSitemap pide el tramo pedido", async () => {
    responde([{ ref: "R1" }]);

    await expect(entradasSitemap(20_000, 10_000)).resolves.toEqual([{ ref: "R1" }]);
    expect(urlPedida().href).toBe("http://backend:8080/api/v1/publico/sitemap/entradas?offset=20000&limit=10000");
  });
});

describe("hubsOrganoAnunciables", () => {
  it("al sitemap y al índice sólo van los órganos con más de diez anuncios", () => {
    const anunciables = hubsOrganoAnunciables({
      ccaa: [],
      cpv: [],
      organo: [
        { slug: "grande", nombre: "Grande", total: 11 },
        { slug: "justo-diez", nombre: "Justo diez", total: MIN_ANUNCIOS_INDICE_ORGANOS },
      ],
    });

    expect(anunciables.map((h) => h.slug)).toEqual(["grande"]);
  });

  it("un backend sin la lista de órganos (campo aditivo) no rompe nada", () => {
    expect(hubsOrganoAnunciables({ ccaa: [], cpv: [] })).toEqual([]);
  });
});
