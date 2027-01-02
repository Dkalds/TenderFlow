"use client";

import dynamic from "next/dynamic";

/** La lista, en su propio trozo: el menú y el buscador de la consola responden sin esperar a sus 150 KB. */
export const DetalleView = dynamic(() => import("./en-plazo-view").then((modulo) => modulo.EnPlazoView));
