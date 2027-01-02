// Enseña los avisos push y abre su pantalla al pulsarlos. No guarda páginas ni datos:
// sin `fetch`, todo lo demás va a la red como siempre.

/** Solo rutas de aquí: un aviso no puede sacar a nadie de Outvey. */
function destino(ruta) {
  const aqui = self.location.origin;
  try {
    const url = new URL(ruta, aqui);
    if (url.origin === aqui) return url.href;
  } catch {
    // Cae en el Resumen.
  }
  return `${aqui}/resumen`;
}

self.addEventListener("push", (event) => {
  let aviso = {};
  try {
    aviso = event.data.json() ?? {};
  } catch {
    // Sin enseñar nada, el navegador retira el permiso: sale el genérico.
  }
  event.waitUntil(
    self.registration.showNotification(aviso.titulo || "Tienes avisos nuevos", {
      body: aviso.cuerpo || "",
      data: aviso.ruta,
      icon: "/icono-192.png",
      lang: "es",
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = destino(event.notification.data ?? "/resumen");
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((ventanas) => {
      const abierta = ventanas.find((ventana) => ventana.url === url);
      // Otra ventana y no la que esté abierta: puede tener algo a medio escribir.
      return abierta ? abierta.focus() : self.clients.openWindow(url);
    }),
  );
});
