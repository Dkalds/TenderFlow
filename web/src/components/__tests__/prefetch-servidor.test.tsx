/** Lo que trae el Server Component llena la caché, y el hook del cliente no vuelve a pedirlo. */
import { expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, dehydrate, useQuery } from "@tanstack/react-query";
import { conProveedores } from "@/test/proveedores";

const prefetchEnServidor = vi.hoisted(() => vi.fn());
vi.mock("@/lib/server-prefetch", () => ({ prefetchEnServidor }));

import { PrefetchServidor } from "@/components/prefetch-servidor";

const queryKey = ["analytics", "overview"];
const queryFn = vi.fn().mockResolvedValue({ total: 7 });

function Consumidor() {
  const { data } = useQuery({ queryKey, queryFn, staleTime: 60_000 });
  return <p>{data ? `total ${data.total}` : "cargando"}</p>;
}

async function pintar(servidor: QueryClient) {
  prefetchEnServidor.mockResolvedValue(dehydrate(servidor));
  const consultas = [{ queryKey, path: "/api/v1/analytics/overview" }];
  render(await PrefetchServidor({ consultas, children: <Consumidor /> }), { wrapper: conProveedores() });
  expect(prefetchEnServidor).toHaveBeenCalledWith(consultas);
}

it("hidrata lo prefetcheado y el hook del cliente no vuelve a pedirlo", async () => {
  const servidor = new QueryClient();
  servidor.setQueryData(queryKey, { total: 42 });
  await pintar(servidor);
  expect(screen.getByText("total 42")).toBeInTheDocument();
  expect(queryFn).not.toHaveBeenCalled();
});

it("sin nada hidratado, la pantalla pide su dato como antes", async () => {
  await pintar(new QueryClient());
  expect(await screen.findByText("total 7")).toBeInTheDocument();
  expect(queryFn).toHaveBeenCalledTimes(1);
});
