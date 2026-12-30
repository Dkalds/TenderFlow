import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { TecnologiasBlock } from "@/components/tecnologias-block";
import { fetchWithAuth } from "@/lib/api-client";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";

vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  fetchWithAuth: vi.fn(() => new Promise(() => {})),
}));

/** Sin `items`, la consulta se queda cargando (o falla, si el doble lo dice). */
function pintar(items?: unknown[], props?: { conTitulo: boolean }) {
  const client = crearQueryClientDePrueba();
  if (items) client.setQueryData(["tecnologias", "L1"], { id_externo: "L1", items });
  return render(<TecnologiasBlock licitacionId="L1" {...props} />, { wrapper: conProveedores(client) });
}

const VACIA = {
  ml_probabilidad: null,
  ml_threshold_aplicado: null,
  pliego_keywords_score: null,
  pliego_keywords_terms: null,
  pliego_llm_score: null,
  pliego_llm_evidence: null,
};
const DETECTADAS = [
  { ...VACIA, tecnologia: "SAP", en_titulo: true, ml_probabilidad: 0.92, ml_threshold_aplicado: 0.5 },
  {
    ...VACIA,
    tecnologia: "META4",
    en_titulo: false,
    pliego_keywords_score: 0.75,
    pliego_keywords_terms: ["meta4", "recursos humanos"],
  },
];

describe("TecnologiasBlock", () => {
  it("sin tecnologías lo dice, en vez de desaparecer", () => {
    pintar([]);
    expect(screen.getByText("Tecnologías")).toBeInTheDocument();
    expect(screen.getByText("Sin tecnología detectada")).toBeInTheDocument();
  });

  it("mientras carga pinta el esqueleto, no el vacío", () => {
    const { container } = pintar();
    expect(container.querySelector('[data-slot="skeleton"]')).not.toBeNull();
    expect(screen.queryByText("Sin tecnología detectada")).not.toBeInTheDocument();
  });

  it("si la consulta falla lo dice con «Reintentar», no como «sin tecnología»", async () => {
    vi.mocked(fetchWithAuth).mockRejectedValueOnce(new Error("Error del servidor"));
    pintar();
    expect(await screen.findByText("No se pudo cargar la señal tecnológica")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /reintentar/i })).toBeInTheDocument();
    expect(screen.queryByText("Sin tecnología detectada")).not.toBeInTheDocument();
  });

  it("sin título propio cuando el contenedor ya rotula la sección", () => {
    pintar(DETECTADAS, { conTitulo: false });
    expect(screen.queryByText("Tecnologías")).not.toBeInTheDocument();
    expect(screen.getByText("SAP")).toBeInTheDocument();
  });

  it("pinta cada tecnología con sus orígenes y despliega la evidencia solo si la hay", () => {
    pintar(DETECTADAS);
    expect(screen.getByText("Tecnologías")).toBeInTheDocument();
    // SAP, en título y ML; Meta4, solo en pliego.
    for (const origen of ["título", "ML", "pliego"]) expect(screen.getAllByText(origen)).toHaveLength(1);

    expect(screen.getByRole("button", { name: /SAP/ })).toBeDisabled();
    expect(screen.queryByText(/meta4, recursos humanos/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Meta4/ }));
    expect(screen.getByText(/meta4, recursos humanos/)).toBeInTheDocument();
  });
});
