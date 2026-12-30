/**
 * La red de partículas del marco de la puerta, sin React: recibe un canvas y su
 * contexto 2D y devuelve con qué arrancarla, pararla y soltarla. Quién decide
 * si se mueve —la pausa, `prefers-reduced-motion`— es `fondo-particulas.tsx`.
 *
 * Puntos del color de la marca que derivan, orbitan o siguen una corriente,
 * unidos por líneas finas cuando se acercan. Nacen repartidos y se apartan si
 * se juntan demasiado: sin eso acaban en grumos y dejan huecos. Una onda de
 * radar sale del logo al empezar, y otra cada 6,5 s, y enciende los puntos y los
 * enlaces que alcanza. No se dibuja: se ve en lo que ilumina.
 *
 * El paso se mide en tiempo (misma velocidad a 60 que a 120 Hz), cambiar el
 * tamaño reparte las partículas en vez de crearlas otra vez, y con la pestaña
 * oculta el bucle se detiene.
 */

type Patron = "deriva" | "orbita" | "corriente";

interface Particula {
  x: number;
  y: number;
  /** Centro de la órbita, que también deriva. */
  anclaX: number;
  anclaY: number;
  vx: number;
  vy: number;
  r: number;
  alfa: number;
  fase: number;
  brio: number;
  radio: number;
  patron: Patron;
  /** Cuánto la ilumina la onda ahora mismo, de 0 a 1. */
  brillo: number;
}

export interface Red {
  /** Arranca o detiene el bucle. Detenida, conserva el último fotograma. */
  mover(enMarcha: boolean): void;
  destruir(): void;
}

const PATRONES: readonly Patron[] = ["deriva", "orbita", "corriente"];
/** Una partícula por cada tantos px², entre un mínimo y un máximo. */
const AREA_POR_PARTICULA = 6_500;
const MIN_PARTICULAS = 16;
const MAX_PARTICULAS = 160;
/** Distancia, en px, por debajo de la cual dos partículas se unen. */
const ALCANCE_ENLACE = 150;
const OPACIDAD_ENLACE = 0.3;
/** Sitios al azar que se prueban al nacer; se queda el más despejado. */
const INTENTOS_AL_NACER = 8;
/** Px que una partícula sale del lienzo antes de entrar por el borde contrario. */
const MARGEN = 10;
/** Px, desde ahí hacia dentro, en los que sus enlaces pasan de apagados a enteros. */
const FUNDIDO_BORDE = 40;
/**
 * Distancia, en px, por debajo de la cual dos partículas se apartan. Algo más que
 * la distancia media entre ellas (unos 80 hasta llegar a `MAX_PARTICULAS`): así
 * también llenan los huecos.
 */
const SEPARACION = 100;
/** Px por fotograma que se aparta cada una cuando casi se tocan. */
const EMPUJE = 0.8;
/** Fotogramas de una onda a la siguiente, igual en el móvil que en escritorio. */
const PERIODO_ONDA = 6.5 * 60;
/** Px que tarda una partícula en encenderse al llegar la onda, y en apagarse. */
const FRENTE_ONDA = 50;
const ESTELA_ONDA = 260;
/** Los pasos están calibrados a 60 fotogramas por segundo. */
const FOTOGRAMA_MS = 1000 / 60;
/** Tope del salto de tiempo: tras un parón, la red no da un brinco. */
const SALTO_MAX_MS = 50;

const azar = (min: number, max: number) => min + Math.random() * (max - min);

/** De varios sitios al azar, el que tiene más lejos a su vecina más próxima. */
function sitioDespejado(ancho: number, alto: number, otras: readonly Particula[]) {
  let mejor = { x: 0, y: 0 };
  let holgura = -1;
  for (let i = 0; i < INTENTOS_AL_NACER; i++) {
    const x = Math.random() * ancho;
    const y = Math.random() * alto;
    const cerca = Math.min(...otras.map((p) => Math.hypot(p.x - x, p.y - y)));
    if (cerca > holgura) {
      mejor = { x, y };
      holgura = cerca;
    }
  }
  return mejor;
}

function nacer(ancho: number, alto: number, otras: readonly Particula[]): Particula {
  const { x, y } = sitioDespejado(ancho, alto, otras);
  const fase = azar(0, Math.PI * 2);
  const radio = azar(16, 70);
  return {
    x,
    y,
    anclaX: x - Math.cos(fase) * radio,
    anclaY: y - Math.sin(fase) * radio,
    vx: azar(-0.35, 0.35),
    vy: azar(-0.35, 0.35),
    r: azar(0.9, 2.4),
    alfa: azar(0.3, 0.7),
    fase,
    brio: azar(0.4, 1),
    radio,
    patron: PATRONES[Math.floor(Math.random() * PATRONES.length)],
    brillo: 0,
  };
}

/** Lo que sale por un borde entra por el contrario, con `margen` px de holgura. */
function envolver(valor: number, limite: number, margen: number): number {
  if (valor < -margen) return limite + margen;
  if (valor > limite + margen) return -margen;
  return valor;
}

/** La diferencia entre dos posiciones en un eje que se cierra sobre sí mismo. */
const porElCaminoCorto = (diferencia: number, vuelta: number) => diferencia - Math.round(diferencia / vuelta) * vuelta;

/** Campo de direcciones barato y suave: da trayectorias orgánicas. */
function rumbo(x: number, y: number, tiempo: number): number {
  return (Math.sin(x * 0.0021 + tiempo) + Math.cos(y * 0.0019 - tiempo * 0.8)) * Math.PI;
}

/** `marca` es el logo, de donde salen las ondas; sin él, salen de la esquina. */
export function crearRed(lienzo: HTMLCanvasElement, ctx: CanvasRenderingContext2D, marca: Element | null): Red {
  const particulas: Particula[] = [];
  // El marco es `.dark` en los dos temas: el color no cambia mientras se ve.
  const color = getComputedStyle(lienzo).color;
  const onda = { x: 0, y: 0, radio: Infinity };
  let ancho = 0;
  let alto = 0;
  let enMarcha = false;
  let raf = 0;
  let t = 0;
  /** Hora del fotograma anterior; `null` en el primero tras arrancar. */
  let anterior: number | null = null;

  function medir() {
    const anchoNuevo = lienzo.clientWidth;
    const altoNuevo = lienzo.clientHeight;
    if (anchoNuevo === 0 || altoNuevo === 0) return;
    if (anchoNuevo === ancho && altoNuevo === alto) return;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    lienzo.width = Math.floor(anchoNuevo * dpr);
    lienzo.height = Math.floor(altoNuevo * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    if (ancho > 0 && alto > 0) {
      const fx = anchoNuevo / ancho;
      const fy = altoNuevo / alto;
      for (const p of particulas) {
        p.x *= fx;
        p.y *= fy;
        p.anclaX *= fx;
        p.anclaY *= fy;
      }
    }
    ancho = anchoNuevo;
    alto = altoNuevo;

    const cuantas = Math.min(MAX_PARTICULAS, Math.max(MIN_PARTICULAS, Math.round((ancho * alto) / AREA_POR_PARTICULA)));
    while (particulas.length < cuantas) particulas.push(nacer(ancho, alto, particulas));
    particulas.length = cuantas;
  }

  function avanzar(p: Particula, dt: number) {
    switch (p.patron) {
      case "orbita": {
        p.anclaX = envolver(p.anclaX + p.vx * 0.25 * dt, ancho, p.radio + MARGEN);
        p.anclaY = envolver(p.anclaY + p.vy * 0.25 * dt, alto, p.radio + MARGEN);
        p.fase += 0.003 * p.brio * dt;
        p.x = p.anclaX + Math.cos(p.fase) * p.radio;
        p.y = p.anclaY + Math.sin(p.fase) * p.radio;
        break;
      }
      case "corriente": {
        const a = rumbo(p.x, p.y, t * 0.2);
        p.x = envolver(p.x + Math.cos(a) * p.brio * 0.5 * dt, ancho, MARGEN);
        p.y = envolver(p.y + Math.sin(a) * p.brio * 0.5 * dt, alto, MARGEN);
        break;
      }
      default: {
        p.x = envolver(p.x + p.vx * p.brio * dt, ancho, MARGEN);
        p.y = envolver(p.y + p.vy * p.brio * dt, alto, MARGEN);
      }
    }
  }

  /** Aparta a las que están demasiado juntas, más cuanto más cerca. */
  function separar(dt: number) {
    for (let i = 0; i < particulas.length; i++) {
      const a = particulas[i];
      for (let j = i + 1; j < particulas.length; j++) {
        const b = particulas[j];
        // Por el camino corto, que puede cruzar un borde: si no, a las del borde
        // solo las empujan hacia fuera y rebotan de un lado al otro.
        const dx = porElCaminoCorto(a.x - b.x, ancho + 2 * MARGEN);
        const dy = porElCaminoCorto(a.y - b.y, alto + 2 * MARGEN);
        const d2 = dx * dx + dy * dy;
        if (d2 === 0 || d2 >= SEPARACION * SEPARACION) continue;
        const d = Math.sqrt(d2);
        const paso = (EMPUJE * dt * (1 - d / SEPARACION)) / d;
        desplazar(a, dx * paso, dy * paso);
        desplazar(b, -dx * paso, -dy * paso);
      }
    }
  }

  function desplazar(p: Particula, dx: number, dy: number) {
    p.x += dx;
    p.y += dy;
    p.anclaX += dx;
    p.anclaY += dy;
  }

  /** Lleva la onda un paso más allá y dice cuánto enciende a cada partícula. */
  function propagar(dt: number) {
    const alcance = Math.hypot(ancho, alto);
    onda.radio += ((FRENTE_ONDA + alcance + ESTELA_ONDA) / PERIODO_ONDA) * dt;
    // Hasta que se apaga la última estela no sale otra.
    if (onda.radio > alcance + ESTELA_ONDA) {
      const caja = lienzo.getBoundingClientRect();
      const logo = marca?.getBoundingClientRect();
      onda.x = logo ? logo.x + logo.width / 2 - caja.x : 0;
      onda.y = logo ? logo.y + logo.height / 2 - caja.y : 0;
      onda.radio = -FRENTE_ONDA;
    }
    for (const p of particulas) {
      const distancia = Math.hypot(p.x - onda.x, p.y - onda.y);
      const desdeQuePaso = onda.radio - distancia;
      const cerca = desdeQuePaso < 0 ? 1 + desdeQuePaso / FRENTE_ONDA : 1 - desdeQuePaso / ESTELA_ONDA;
      p.brillo = Math.max(0, cerca) * Math.max(0, 1 - (0.35 * distancia) / alcance);
    }
  }

  /** De 0 a 1: apagada donde se cambia de borde, para que sus enlaces no aparezcan de golpe. */
  function presencia({ x, y }: Particula): number {
    const hastaElCambio = MARGEN + Math.min(x, y, ancho - x, alto - y);
    return Math.min(1, Math.max(0, hastaElCambio / FUNDIDO_BORDE));
  }

  function pintar() {
    ctx.clearRect(0, 0, ancho, alto);
    ctx.fillStyle = color;
    ctx.strokeStyle = color;
    ctx.lineWidth = 1;

    const alcance2 = ALCANCE_ENLACE * ALCANCE_ENLACE;
    for (let i = 0; i < particulas.length; i++) {
      const a = particulas[i];
      for (let j = i + 1; j < particulas.length; j++) {
        const b = particulas[j];
        const dx = a.x - b.x;
        const dy = a.y - b.y;
        const d2 = dx * dx + dy * dy;
        if (d2 >= alcance2) continue;
        const borde = Math.min(presencia(a), presencia(b));
        ctx.globalAlpha = borde * (1 - d2 / alcance2) * (OPACIDAD_ENLACE + 0.5 * Math.min(a.brillo, b.brillo));
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        ctx.stroke();
      }
    }

    for (const p of particulas) {
      const radio = p.r + p.brillo * 1.6;
      if (p.brillo > 0) disco(p, radio + p.brillo * 7, p.brillo * 0.18);
      disco(p, radio, p.alfa + (1 - p.alfa) * p.brillo);
    }
    ctx.globalAlpha = 1;
  }

  function disco({ x, y }: Particula, radio: number, alfa: number) {
    ctx.globalAlpha = alfa;
    ctx.beginPath();
    ctx.arc(x, y, radio, 0, Math.PI * 2);
    ctx.fill();
  }

  function fotograma(ahora: number) {
    const dt = anterior === null ? 1 : Math.min(ahora - anterior, SALTO_MAX_MS) / FOTOGRAMA_MS;
    anterior = ahora;
    t += 0.005 * dt;
    for (const p of particulas) avanzar(p, dt);
    separar(dt);
    propagar(dt);
    pintar();
    raf = requestAnimationFrame(fotograma);
  }

  /** Pone el bucle de acuerdo con lo pedido y con que la pestaña se vea. */
  function ajustarBucle() {
    cancelAnimationFrame(raf);
    raf = 0;
    anterior = null;
    if (enMarcha && !document.hidden) raf = requestAnimationFrame(fotograma);
  }

  // Cambiar el tamaño borra el lienzo, y el observador corre después del
  // fotograma: sin repintar aquí, también con el bucle en marcha, sale en blanco.
  const alCambiarTamano = new ResizeObserver(() => {
    medir();
    pintar();
  });
  alCambiarTamano.observe(lienzo);
  document.addEventListener("visibilitychange", ajustarBucle);

  medir();
  pintar();

  return {
    mover(valor) {
      enMarcha = valor;
      ajustarBucle();
    },
    destruir() {
      cancelAnimationFrame(raf);
      alCambiarTamano.disconnect();
      document.removeEventListener("visibilitychange", ajustarBucle);
    },
  };
}
