import { describe, it, expect, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { DocumentosBlock } from "@/components/documentos-block";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";

vi.mock("@/lib/api-client", () => ({ fetchWithAuth: vi.fn(() => new Promise(() => {})) }));

const FICHA = "https://contrataciondelestado.es/wps/poc?idEvl=abc";

/** Sin `items`, la consulta se queda cargando. */
function pintar(items?: unknown[], fichaUrl?: string) {
  const client = crearQueryClientDePrueba();
  if (items) client.setQueryData(["documentos", "L-1"], { items });
  render(<DocumentosBlock licitacionId="L-1" fichaUrl={fichaUrl} />, { wrapper: conProveedores(client) });
}

const PCAP = {
  id: 1,
  tipo: "legal",
  uri: "https://example.org/pcap.pdf",
  filename: "PCAP.pdf",
  content_type: "application/pdf",
  size_bytes: 204800,
  status: "extracted",
  created_at: "2026-01-01T00:00:00Z",
};
const PPT = {
  id: 2,
  tipo: "technical",
  uri: "https://example.org/ppt.pdf",
  filename: null,
  content_type: null,
  size_bytes: null,
  status: "pending",
  created_at: "2026-01-02T00:00:00Z",
};

describe("DocumentosBlock", () => {
  it("says so when there are no documents and no ficha link, without promising one", () => {
    pintar([]);
    expect(screen.getByText("No hemos indexado pliegos de este expediente.")).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it.each([
    ["no documents", []],
    ["documents", [PCAP, PPT]],
  ])("offers the PLACSP ficha with %s", (_caso, items) => {
    pintar(items, FICHA);
    expect(screen.getByRole("link", { name: /ficha de PLACSP/ })).toHaveAttribute("href", FICHA);
  });

  it.each([
    ["https://contractaciopublica.cat/ca/detall-publicacio/x/1", /ficha de la PSCP/],
    ["https://ted.europa.eu/es/notice/678766-2026/pdf", /anuncio en TED/],
    ["https://www.contratosdegalicia.gal/licitacion?id=1", /plataforma del comprador/],
  ])("names the platform the ficha link actually goes to (%s)", (url, nombre) => {
    pintar([], url);
    expect(screen.getByRole("link", { name: nombre })).toHaveAttribute("href", url);
    expect(screen.queryByText(/PLACSP/)).not.toBeInTheDocument();
  });

  it("labels the TED notice as such, not as an additional document", () => {
    const uri = "https://ted.europa.eu/es/notice/678766-2026/pdf";
    pintar([{ ...PCAP, tipo: "additional", uri, filename: "Anuncio TED 678766-2026.pdf" }]);
    expect(screen.getByText(/Anuncio publicado en TED/)).toBeInTheDocument();
    expect(screen.queryByText(/Documento adicional/)).not.toBeInTheDocument();
  });

  it("keeps the link on failed documents but flags it as possibly expired", () => {
    // `status: "error"` también cubre ficheros que se descargaron bien y nuestro
    // extractor no supo leer (.docx, .zip): el navegador los abre sin problema.
    pintar([{ ...PCAP, status: "error" }]);
    expect(screen.getByRole("link", { name: /PCAP\.pdf/ })).toHaveAttribute("href", PCAP.uri);
    expect(screen.getByText(/puede haber caducado/)).toBeInTheDocument();
  });

  it("says so, without links, when PLACSP has announced the documents but not published them", () => {
    // PLACSP contesta 500 a esos enlaces hasta publicar el pliego: no han caducado.
    pintar(
      [
        { ...PCAP, status: "error", sin_publicar: true },
        { ...PPT, filename: "PPT.pdf", sin_publicar: true },
      ],
      FICHA,
    );

    expect(screen.getByText(/todavía no ha publicado el pliego/)).toBeInTheDocument();
    expect(screen.getByText("PCAP.pdf")).toBeInTheDocument();
    expect(screen.getByText("PPT.pdf")).toBeInTheDocument();
    expect(screen.queryByText(/puede haber caducado/)).not.toBeInTheDocument();
    // Queda solo la ficha del expediente, sin prometer «todos»: allí tampoco están todavía.
    expect(screen.getByRole("link")).toHaveAccessibleName(/^Ver en la ficha de PLACSP/);
  });

  it("never turns a non-http(s) document URI into a link", () => {
    pintar([
      { ...PCAP, id: 20, filename: "Malo.pdf", uri: "javascript:alert(1)" },
      { ...PPT, id: 21, filename: "Datos.pdf", uri: "data:text/html;base64,AAAA" },
      { ...PCAP, id: 22, filename: "Bueno.pdf" },
    ]);

    expect(screen.getByText("Malo.pdf")).toBeInTheDocument();
    expect(screen.getByText("Datos.pdf")).toBeInTheDocument();
    const enlace = screen.getByRole("link");
    expect(enlace).toHaveAccessibleName(/Bueno\.pdf/);
    expect(enlace).toHaveAttribute("href", PCAP.uri);
  });

  it("renders documents with links to the original source, and no warnings when nothing is missing", () => {
    pintar([PCAP, PPT]);
    expect(screen.getByText("Documentos")).toBeInTheDocument();

    const enlace = screen.getByRole("link", { name: /PCAP\.pdf/ });
    expect(enlace).toHaveAttribute("href", PCAP.uri);
    expect(enlace).toHaveAttribute("target", "_blank");
    expect(enlace).toHaveAttribute("rel", "noopener noreferrer");
    // Sin nombre de fichero cae al rótulo del tipo.
    expect(screen.getByRole("link", { name: /Pliego técnico/ })).toHaveAttribute("href", PPT.uri);

    expect(screen.queryByText(/todavía no ha publicado/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Sin identificar/)).not.toBeInTheDocument();
  });

  it("mientras carga no niega que haya pliegos", () => {
    pintar(undefined, FICHA);
    expect(screen.getByText("Documentos")).toBeInTheDocument();
    expect(screen.queryByText(/No hemos indexado/)).not.toBeInTheDocument();
  });

  it("dice qué pliego no está identificado entre los documentos", () => {
    pintar([PCAP]);
    expect(screen.getByText("Sin identificar entre los documentos: Pliego técnico (PPT).")).toBeInTheDocument();
  });

  it("escribe el tamaño con el formateador común, en castellano", () => {
    pintar([PCAP, { ...PCAP, id: 5, filename: "Anexo.pdf", size_bytes: 1572864 }]);
    expect(screen.getByText(/· 200 KB$/)).toBeInTheDocument();
    expect(screen.getByText(/· 1,5 MB$/)).toBeInTheDocument();
  });

  it("marks as «Nuevo» only the document added after the first batch (F5.1)", () => {
    vi.useFakeTimers({ now: new Date("2026-09-19T12:00:00Z") });
    pintar([
      { ...PCAP, created_at: "2026-08-01T10:00:00Z" },
      { ...PPT, created_at: "2026-09-17T10:00:00Z" },
    ]);
    expect(screen.getAllByText("Nuevo")).toHaveLength(1);
  });

  it("folds the versions the platform withdrew away, also when no current document is left", () => {
    const retirado = { ...PCAP, id: 3, filename: "PCAP versión inicial.pdf", retirado_at: "2026-11-20T08:00:00Z" };
    pintar([PCAP, retirado]);
    const plegado = screen.getByText("1 versión retirada").closest("details");
    expect(plegado).not.toHaveAttribute("open");
    expect(plegado).toHaveTextContent("PCAP versión inicial.pdf");
    expect(plegado).toHaveTextContent("retirado el 20 nov 2026");
    expect(plegado).toHaveTextContent("ya no lo publica");
    expect(plegado).not.toHaveTextContent("PCAP.pdf");

    cleanup();
    pintar([retirado]);
    expect(screen.getByText("1 versión retirada")).toBeInTheDocument();
  });
});
