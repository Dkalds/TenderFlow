"""Envoltura común de las tools del MCP: identidad, rate limit, auditoría y errores.

Las tools de ``mcp_server/tools/`` son funciones síncronas y puras sobre ``db/``
y ``services/``; :func:`herramienta` les pone lo que exige el servidor:

1. **Identidad**: ``user_id`` sale del ``subject`` del access token que validó
   el middleware del SDK (``get_access_token``). Sin token no se ejecuta nada.
2. **Rate limit** por usuario (``services.rate_limiting``): 60 llamadas por
   minuto y, en 24 h, 1 000 con cada asistente conectado y 3 000 entre todos
   (:func:`_cuotas`). Lo aplica :func:`limitar_llamada`, que el servidor llama
   al entrar en ``call_tool`` para que cuente **cada intento**, también los que
   el SDK rechaza antes de llegar a la tool (argumentos fuera de esquema, tool
   inexistente). Quien se pasa lee qué cupo llenó y cuándo cabe otra llamada.
3. **Ejecución** en el threadpool (``anyio.to_thread``): las tools hacen E/S
   bloqueante (psycopg) y no pueden ocupar el bucle de eventos. Sus lecturas
   por el pool de la app llevan un techo de 15 s (``techo_de_sentencia``), el
   mismo que el rol del SQL libre; la salida se comprueba contra su
   ``outputSchema`` antes de auditar.
4. **Auditoría siempre**, también si la llamada falla o la corta el límite
   (las denegaciones por límite, una fila por usuario, ventana y minuto):
   ``mcp_audit_log``, la cadena propia del MCP, con ``action = "mcp.<tool>"`` y en ``detail`` los argumentos
   (cada texto hasta 20 000 caracteres, lo que admite el SQL, con la marca ``…[+N]``;
   ``sql`` y ``motivo`` van enteros si la llamada es válida y el resto del ``detail``
   cabe en 25 000),
   ``n_filas``, ``duracion_ms`` y ``error``. La escritura está blindada frente a la
   cancelación. Pasa por ``auditar_oauth``, la única llamada a
   ``registrar_mcp`` (ruling R12). En administración, si la fila no se puede
   escribir la respuesta no se entrega (:data:`ERROR_SIN_RASTRO`); en el perfil
   de cliente, que solo ve lo de su organización, se entrega y queda en el log.
5. **Log** ``mcp_tool`` con la tool, el usuario, la duración y si fue bien; ni
   argumentos ni filas (eso es de la auditoría).
6. **Errores para el LLM**: ``ErrorHerramienta`` y ``ErrorConsulta`` salen como
   ``ToolError`` con ``"{mensaje}\\nPista: {pista}"``; una ``ValidationError`` de
   los modelos de entrada, como lista compacta de campos; una consulta cortada
   por el techo, con su pista; cualquier otra cosa
   se registra con traza en el log y sale como un mensaje genérico, sin ella.
   Los de una tool con texto de terceros empiezan por ``contenido_no_confiable:
   true``: el de Postgres puede citar una celda.

En el **perfil de cliente** (:mod:`mcp_server.perfiles`) cambian tres cosas: la
tool corre bajo ``tenant_scope`` de la organización del token y con la credencial
atada a ella; las cuotas son otras (:func:`_cuotas`), por persona y
organización y además por organización; y la auditoría lleva la organización y no
guarda el texto libre que escribió el cliente (:data:`_ARGS_AUDITABLES_CLIENTE`),
porque ``mcp_audit_log`` se lee con el SQL libre de administración.

La salida va dos veces, como pide la especificación MCP: ``structuredContent``
(el dict) y un bloque de texto con el mismo JSON compacto, para los clientes que
solo leen ``content``.
"""

from __future__ import annotations

import functools
import inspect
import json
import math
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Annotated, NamedTuple, ParamSpec

import anyio
import anyio.to_thread
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent
from psycopg.errors import QueryCanceled
from pydantic import TypeAdapter, ValidationError

from db.connection import techo_de_sentencia
from db.consulta_libre import MAX_CHARS_SQL, ErrorConsulta, JSONValue
from mcp_server.auth.proveedor import auditar_oauth
from mcp_server.perfiles import AccesoMcp, IdentidadCliente, Perfil, fijar_identidad
from mcp_server.tools import ErrorHerramienta
from mcp_server.tools.consulta import MAX_CHARS_MOTIVO, error_de_consulta
from observability.logging import get_logger
from observability.runtime_metrics import mcp_tool_calls_total, mcp_tool_duration_seconds
from services.rate_limiting import get_rate_limiter
from shared.tenant_context import limitar_a_organizacion, tenant_scope

log = get_logger(__name__)

P = ParamSpec("P")

_MINUTO_S = 60
_DIA_S = 86_400


class Cuota(NamedTuple):
    """Un cupo de llamadas en una ventana deslizante."""

    clave: str
    maximo: int
    segundos: int
    #: Sigue al número en el mensaje: «1.000 <ambito>».
    ambito: str


#: Argumentos de cliente que se auditan tal cual. Lo que no está aquí es texto libre
#: (o una tool nueva): se guarda solo cuánto ocupaba.
_ARGS_AUDITABLES_CLIENTE = frozenset(
    {
        "id_externo",
        "oportunidad_id",
        "empresa_id",
        "estado",
        "ccaa",
        "tecnologia",
        "importe_min",
        "importe_max",
        "desde",
        "hasta",
        "admite_ofertas",
        "cierre_desde",
        "cierre_hasta",
        "cpv",
        "orden",
        "plazo",
        "solo_mias",
        "dias",
        "meses",
        "limite",
        "desplazamiento",
        # No es un argumento: el nombre de una tool que no existe, que pone el servidor.
        "tool",
    }
)
_MAX_FILTRO_AUDITADO = 300
ERROR_INTERNO = "Error interno; revisa los logs del servidor"
#: Un cliente no tiene logs que revisar.
ERROR_INTERNO_CLIENTE = "Outvey no pudo responder. Inténtalo de nuevo en unos minutos."
#: La consulta se hizo, pero su fila de auditoría no se pudo escribir.
ERROR_SIN_RASTRO = (
    "No se pudo registrar esta consulta en la auditoría y por eso no se entrega el resultado.\n"
    "Pista: reintenta en un minuto; si sigue, comprueba la cadena con "
    "scripts/verify_audit_chain.py --cadena mcp"
)
#: `statement_timeout` de las lecturas de las tools de dominio: el mismo que tiene el rol del SQL libre.
TECHO_SENTENCIA_MS = 15_000
ERROR_TIEMPO = (
    "La consulta tardó más de 15 s y se cortó.\n"
    "Pista: acota con filtros (fechas, estado, tecnología) o con el id_externo"
)
#: Tope de cada texto auditado (argumento o error): el del SQL que admite el esquema.
MAX_CHARS_AUDITADO = MAX_CHARS_SQL
#: Qué se consultó y por qué: quedan fuera de :data:`MAX_CHARS_DETALLE` y solo se recortan
#: a lo más largo que admite su esquema, así que lo que se ejecutó está siempre entero.
_ARGS_ENTEROS: Mapping[str, int] = {"sql": MAX_CHARS_AUDITADO, "motivo": MAX_CHARS_MOTIVO}
#: Tope del ``detail`` ya serializado, sin contar :data:`_ARGS_ENTEROS`. Con ellos, y con
#: todo su texto escapado en el JSON, no pasa de unos 147 000.
MAX_CHARS_DETALLE = 25_000
#: Clave que encabeza la salida de las tools que pueden traer texto de terceros.
MARCA_NO_CONFIABLE = "contenido_no_confiable"
#: Segundos durante los que no se vuelve a auditar la denegación por límite de
#: un mismo usuario en una misma ventana (cada una sigue en el log, a ``debug``).
SILENCIO_DENEGACIONES_S = 60

#: Reloj de las marcas de denegación (inyectable en los tests).
_reloj = time.monotonic
#: ``(user_id, cuota)`` → hasta cuándo no se vuelve a auditar su denegación.
_denegaciones_auditadas: dict[tuple[int, str], float] = {}


def _recortar(texto: str, maximo: int) -> str:
    """``texto`` hasta ``maximo`` caracteres, con la marca ``…[+N]`` de lo que se quitó."""
    if len(texto) <= maximo:
        return texto
    return f"{texto[:maximo]}…[+{len(texto) - maximo}]"


def _acotar(valor: object) -> object:
    """Recorta cada texto de un argumento (también dentro de listas y objetos)."""
    if isinstance(valor, str):
        return _recortar(valor, MAX_CHARS_AUDITADO)
    if isinstance(valor, Mapping):
        return {_recortar(str(k), 200): _acotar(v) for k, v in valor.items()}
    if isinstance(valor, list | tuple):
        return [_acotar(v) for v in valor]
    return valor


def resumir_validacion(exc: ValidationError) -> str:
    """``campo: motivo; …`` sin valores, tipos internos ni enlaces a la documentación."""
    partes: list[str] = []
    for err in exc.errors(include_url=False, include_input=False, include_context=False):
        campo = ".".join(str(p) for p in err["loc"]) or "entrada"
        partes.append(f"{campo}: {err['msg'].removeprefix('Value error, ')}")
    return "Argumentos no válidos: " + "; ".join(partes)


def _texto_herramienta(exc: ErrorHerramienta) -> str:
    return exc.mensaje if exc.pista is None else f"{exc.mensaje}\nPista: {exc.pista}"


def _usuario() -> int:
    """``users.id`` del access token de la petición."""
    acceso = get_access_token()
    if acceso is None or not acceso.subject:
        # En producción el middleware de auth del SDK no deja llegar aquí sin token.
        raise ErrorHerramienta(
            "Petición sin autenticar.", "conecta el servidor con OAuth (login de Google)"
        )
    try:
        return int(acceso.subject)
    except ValueError:
        raise ErrorHerramienta(
            "Token sin usuario válido.", "vuelve a conectar el servidor"
        ) from None


def _usuario_o_none() -> int | None:
    try:
        return _usuario()
    except ErrorHerramienta:
        return None


def perfil_del_token() -> Perfil | None:
    """El perfil del token de la petición; ``None`` sin token (nadie lo tiene)."""
    acceso = get_access_token()
    if acceso is None:
        return None
    return acceso.concesion.perfil if isinstance(acceso, AccesoMcp) else "admin"


def _identidad_cliente() -> IdentidadCliente | None:
    """Persona y organización si el token es de cliente; ``None`` si no lo es."""
    acceso = get_access_token()
    if not isinstance(acceso, AccesoMcp) or acceso.concesion.organization_id is None:
        return None
    return IdentidadCliente(_usuario(), acceso.concesion.organization_id)


def _cuotas(user_id: int) -> list[Cuota]:
    """Los cupos que gasta cada llamada de este token, en orden: el compartido va el último.

    Así, quien agota el suyo no gasta el de los demás.
    """
    cliente = _identidad_cliente()
    if cliente is None:
        acceso = get_access_token()
        asistente = acceso.client_id if acceso is not None else ""
        return [
            Cuota(f"mcp:min:{user_id}", 60, _MINUTO_S, "por minuto"),
            Cuota(f"mcp:dia:{user_id}:{asistente}", 1_000, _DIA_S, "cada 24 h con este asistente"),
            # Volver a conectar puede dar otro `client_id`: sin este tope, también otro cupo.
            Cuota(f"mcp:dia:{user_id}", 3_000, _DIA_S, "cada 24 h entre todos tus asistentes"),
        ]
    org = cliente.organization_id
    return [
        Cuota(f"mcp:cliente:min:{org}:{user_id}", 30, _MINUTO_S, "por minuto"),
        Cuota(f"mcp:cliente:dia:{org}:{user_id}", 300, _DIA_S, "cada 24 h"),
        Cuota(f"mcp:organizacion:dia:{org}", 1_000, _DIA_S, "cada 24 h para toda tu organización"),
    ]


def _pista_de_cuota(cuota: Cuota, espera: float | None) -> str:
    """Qué cupo se llenó y cuándo cabe otra llamada."""
    limite = f"el límite es de {cuota.maximo:,} ".replace(",", ".") + cuota.ambito
    if espera is None:
        return f"{limite}. Espera un minuto y reintenta."
    segundos = math.ceil(espera)
    if segundos <= 0:
        return f"{limite}. La siguiente ya cabe: reintenta."
    if segundos < 60:
        cuanto = f"{segundos} s"
    else:
        horas, minutos = divmod(math.ceil(segundos / 60), 60)
        cuanto = " ".join(f"{n} {u}" for n, u in ((horas, "h"), (minutos, "min")) if n)
    return f"{limite}. La siguiente cabe dentro de {cuanto}."


async def _limitar(user_id: int) -> tuple[str, ErrorHerramienta] | None:
    """El primer cupo que se supera y su error, o ``None`` si la llamada cabe."""
    limiter = get_rate_limiter()
    for cuota in _cuotas(user_id):
        # `check` y `espera` hacen E/S (Redis o Postgres): al threadpool, como el resto.
        permitido = await anyio.to_thread.run_sync(
            functools.partial(
                limiter.check,
                cuota.clave,
                max_calls=cuota.maximo,
                window_seconds=cuota.segundos,
            )
        )
        if not permitido:
            espera = await anyio.to_thread.run_sync(
                functools.partial(
                    limiter.espera,
                    cuota.clave,
                    max_calls=cuota.maximo,
                    window_seconds=cuota.segundos,
                )
            )
            return cuota.clave, ErrorHerramienta(
                "Límite de uso alcanzado", _pista_de_cuota(cuota, espera)
            )
    return None


def _auditar_denegacion(user_id: int, cuota: str) -> bool:
    """¿Se audita esta denegación? Una por usuario y cuota cada :data:`SILENCIO_DENEGACIONES_S`.

    Marca en memoria del proceso: un cliente que reintenta en bucle contra el
    límite escribiría una fila de ``mcp_audit_log`` por intento.
    """
    ahora = _reloj()
    for marca, hasta in list(_denegaciones_auditadas.items()):
        if hasta <= ahora:
            del _denegaciones_auditadas[marca]
    if (user_id, cuota) in _denegaciones_auditadas:
        return False
    _denegaciones_auditadas[(user_id, cuota)] = ahora + SILENCIO_DENEGACIONES_S
    return True


async def limitar_llamada(nombre: str, argumentos: Mapping[str, object]) -> None:
    """Rate limit de **cada intento** de llamada, antes de cualquier otro trabajo.

    La llama el servidor al entrar en ``call_tool``, antes de que el SDK busque
    la tool o compruebe los argumentos: una llamada rechazada por el esquema o a
    una tool que no existe también cuenta (y escribe en la auditoría). Si se
    supera el límite sale como ``ToolError``; la denegación se audita una vez
    por usuario, ventana y minuto (:func:`_auditar_denegacion`) y cada una va al
    log. Sin usuario no hace nada: la tool (:func:`herramienta`) lo rechaza y
    lo audita.
    """
    user_id = _usuario_o_none()
    if user_id is None:
        return
    denegada = await _limitar(user_id)
    if denegada is None:
        return
    cuota, exc = denegada
    error = _texto_herramienta(exc)
    mcp_tool_calls_total.labels(tool=nombre, outcome="rate_limited").inc()
    if _auditar_denegacion(user_id, cuota):
        await _auditar(nombre, user_id, argumentos, None, 0, error)
    else:
        log.debug("mcp_tool_limite", tool=nombre, user_id=user_id, cuota=cuota)
    raise ToolError(error)


def _contar_filas(resultado: Mapping[str, JSONValue]) -> int | None:
    """Filas devueltas, según la forma de cada tool; ``None`` si no aplica."""
    n = resultado.get("n_filas")
    if isinstance(n, int) and not isinstance(n, bool):
        return n
    for clave in ("resultados", "fragmentos", "similares"):
        lista = resultado.get(clave)
        if isinstance(lista, list):
            return len(lista)
    return None


def _respuesta(resultado: Mapping[str, JSONValue]) -> CallToolResult:
    texto = json.dumps(resultado, ensure_ascii=False, separators=(",", ":"))
    return CallToolResult(
        content=[TextContent(type="text", text=texto)], structured_content=dict(resultado)
    )


def _preparar_respuesta(
    resultado: Mapping[str, JSONValue],
    validador: TypeAdapter[object] | None,
    *,
    texto_de_terceros: bool,
) -> tuple[CallToolResult, int | None]:
    """Valida contra ``outputSchema`` y serializa ambas representaciones MCP fuera del loop."""
    if validador is not None:
        _validar_salida(validador, resultado)
    n_filas = _contar_filas(resultado)
    if texto_de_terceros:
        resultado = {MARCA_NO_CONFIABLE: True, **resultado}
    return _respuesta(resultado), n_filas


def _construir_detalle_auditoria(
    argumentos: Mapping[str, object],
    n_filas: int | None,
    duracion_ms: int,
    error: str | None,
) -> dict[str, object]:
    """Serializa y acota ``argumentos`` y el ``detail`` de auditoría (CPU/JSON en hilo)."""
    enteros = {
        k: _recortar(v, _ARGS_ENTEROS[k])
        for k, v in argumentos.items()
        if k in _ARGS_ENTEROS and isinstance(v, str)
    }
    demas = {k: v for k, v in argumentos.items() if k not in enteros}
    # Ida y vuelta por JSON con `default=str`: un argumento que el SDK no validó
    # (llamada rechazada) puede no ser serializable tal cual. Cada texto se
    # recorta: el SDK admite cuerpos de hasta 4 MiB y lo rechazado por el
    # esquema (un `sql` de 30 000 caracteres) también se audita.
    args = _acotar(json.loads(json.dumps(demas, ensure_ascii=False, default=str)))
    detalle: dict[str, object] = {
        "args": args,
        "n_filas": n_filas,
        "duracion_ms": duracion_ms,
        "error": None if error is None else _recortar(error, 1_000),
    }
    if len(json.dumps(detalle, ensure_ascii=False)) > MAX_CHARS_DETALLE:
        # Muchos argumentos largos a la vez: los args pasan a ser su JSON recortado
        # (se reduce hasta caber, porque el escapado de comillas también ocupa).
        crudo = json.dumps(args, ensure_ascii=False)
        maximo = MAX_CHARS_DETALLE
        while True:
            detalle["args"] = args = _recortar(crudo, maximo)
            if maximo == 0 or len(json.dumps(detalle, ensure_ascii=False)) <= MAX_CHARS_DETALLE:
                break
            maximo //= 2
    if enteros:
        detalle["args"] = {**enteros, **(args if isinstance(args, dict) else {"otros": args})}
    return detalle


def _sin_texto_libre(argumentos: Mapping[str, object]) -> dict[str, object]:
    """Los argumentos de un cliente, con lo que no es un filtro conocido reducido a su tamaño."""
    limpios: dict[str, object] = {}
    for clave, valor in argumentos.items():
        # El tope: un `estado` de mil caracteres no es un filtro, y el esquema lo rechaza.
        if clave in _ARGS_AUDITABLES_CLIENTE and len(str(valor)) <= _MAX_FILTRO_AUDITADO:
            limpios[clave] = valor
        else:
            limpios[_recortar(clave, 60)] = f"[{len(str(valor))} caracteres]"
    return limpios


def _auditar_sync(
    nombre: str,
    user_id: int | None,
    argumentos: Mapping[str, object],
    n_filas: int | None,
    duracion_ms: int,
    error: str | None,
) -> bool:
    acceso = get_access_token()
    concesion: dict[str, object] = {}
    if isinstance(acceso, AccesoMcp) and acceso.concesion.perfil == "cliente":
        argumentos = _sin_texto_libre(argumentos)
        concesion = {**acceso.concesion.como_auditoria(), "client_id": acceso.client_id}
    detalle = _construir_detalle_auditoria(argumentos, n_filas, duracion_ms, error)
    return auditar_oauth(f"mcp.{nombre}", user_id, {**detalle, **concesion})


async def _auditar(
    nombre: str,
    user_id: int | None,
    argumentos: Mapping[str, object],
    n_filas: int | None,
    duracion_ms: int,
    error: str | None,
) -> bool:
    """Deja rastro de la llamada; ``False`` si no se pudo escribir."""
    # Blindado frente a la cancelación: si el cliente corta a mitad de la
    # llamada, el recorte JSON y la escritura de auditoría se ejecutan fuera del
    # event loop igualmente.
    with anyio.CancelScope(shield=True):
        auditada = await anyio.to_thread.run_sync(
            _auditar_sync, nombre, user_id, argumentos, n_filas, duracion_ms, error
        )
    log.info("mcp_tool", tool=nombre, user_id=user_id, duracion_ms=duracion_ms, ok=error is None)
    return auditada


class SalidaFueraDeEsquema(Exception):
    """Lo que devolvió una tool no casa con su ``outputSchema``: es un fallo del servidor."""


def _validar_salida(validador: TypeAdapter[object], resultado: Mapping[str, JSONValue]) -> None:
    # La misma comprobación que hará el SDK, pero antes de auditar: así el fallo queda registrado.
    try:
        validador.validate_python(resultado)
    except ValidationError as exc:
        campos = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
        raise SalidaFueraDeEsquema(", ".join(campos)) from exc


async def auditar_rechazo(nombre: str, argumentos: Mapping[str, object], error: str) -> None:
    """Audita una llamada que el SDK rechazó sin llegar a :func:`herramienta`.

    Argumentos que no casan con el esquema o una tool que no existe: el SDK lo
    decide antes de llamar a la tool, así que la llama el servidor.
    """
    mcp_tool_calls_total.labels(tool=nombre, outcome="rejected").inc()
    await _auditar(nombre, _usuario_o_none(), argumentos, None, 0, error)


def _comprobar_perfil(perfil: Perfil) -> IdentidadCliente | None:
    """El token tiene que ser del perfil de la tool; devuelve la identidad si es de cliente.

    El servidor ya lo comprueba al entrar (``_ServidorOutvey``): esto lo repite
    pegado a la ejecución, para que ningún camino llegue a la tool sin pasarlo.
    """
    if perfil_del_token() != perfil:
        raise ErrorHerramienta("Este token no da acceso a esta herramienta.")
    return _identidad_cliente()


def _en_organizacion(
    fn: Callable[P, Mapping[str, JSONValue]], cliente: IdentidadCliente
) -> Callable[P, Mapping[str, JSONValue]]:
    """``fn`` dentro de la organización del token. Corre en el hilo de la tool.

    El hilo recibe una copia del contexto (``anyio.to_thread``), así que lo que se
    fija aquí muere con la llamada.
    """

    def acotada(*args: P.args, **kwargs: P.kwargs) -> Mapping[str, JSONValue]:
        limitar_a_organizacion(cliente.organization_id)
        fijar_identidad(cliente)
        with tenant_scope(cliente.organization_id):
            return fn(*args, **kwargs)

    return acotada


def herramienta(
    nombre: str,
    fn: Callable[P, Mapping[str, JSONValue]],
    salida: type[object] | None = None,
    *,
    texto_de_terceros: bool = False,
    perfil: Perfil = "admin",
) -> Callable[P, Awaitable[CallToolResult]]:
    """Envuelve la tool ``fn`` (síncrona) para registrarla en el servidor como ``nombre``.

    Conserva el nombre, el docstring (la descripción de la tool) y la firma de
    ``fn`` con sus anotaciones evaluadas: el SDK construye con ella el esquema
    JSON de la entrada y valida los argumentos antes de llamar. ``salida`` (un
    ``TypedDict``) es la forma de lo que devuelve: el SDK la publica como
    ``outputSchema``. ``texto_de_terceros`` marca la respuesta con
    ``contenido_no_confiable: true`` (:data:`MARCA_NO_CONFIABLE`, la primera
    clave o, en un error, la primera línea): lo que traen pliegos, anuncios o
    cualquier celda de la base lo escribe quien publica, y el LLM que lo lee no
    puede tomarlo por instrucciones.
    """
    firma = inspect.signature(fn, eval_str=True)
    validador: TypeAdapter[object] | None = None if salida is None else TypeAdapter(salida)
    # Solo en lo que sale: la auditoría guarda el error sin la marca.
    marca = f"{MARCA_NO_CONFIABLE}: true\n" if texto_de_terceros else ""

    @functools.wraps(fn)
    async def envuelta(*args: P.args, **kwargs: P.kwargs) -> CallToolResult:
        inicio = time.perf_counter()
        argumentos: dict[str, object] = dict(kwargs)
        user_id: int | None = None
        n_filas: int | None = None
        error: str | None = None
        outcome = "ok"
        respuesta: CallToolResult | None = None
        try:
            argumentos = dict(firma.bind(*args, **kwargs).arguments)
            user_id = _usuario()
            cliente = _comprobar_perfil(perfil)
            ejecutar = fn if cliente is None else _en_organizacion(fn, cliente)
            with techo_de_sentencia(TECHO_SENTENCIA_MS):
                resultado = await anyio.to_thread.run_sync(
                    functools.partial(ejecutar, *args, **kwargs)
                )
            respuesta, n_filas = await anyio.to_thread.run_sync(
                functools.partial(
                    _preparar_respuesta,
                    resultado,
                    validador,
                    texto_de_terceros=texto_de_terceros,
                )
            )
            return respuesta
        except ErrorHerramienta as exc:
            error = _texto_herramienta(exc)
            outcome = "tool_error"
            raise ToolError(marca + error) from None
        except ErrorConsulta as exc:
            error = _texto_herramienta(error_de_consulta(exc))
            outcome = "timeout" if exc.sqlstate == "57014" else "tool_error"
            raise ToolError(marca + error) from None
        except QueryCanceled:
            error = ERROR_TIEMPO
            outcome = "timeout"
            raise ToolError(marca + error) from None
        except ValidationError as exc:
            error = resumir_validacion(exc)
            outcome = "tool_error"
            raise ToolError(marca + error) from None
        except Exception as exc:
            log.exception("mcp_tool_error_interno", tool=nombre, user_id=user_id)
            error = f"interno: {type(exc).__name__}"
            outcome = "internal_error"
            generico = ERROR_INTERNO if perfil == "admin" else ERROR_INTERNO_CLIENTE
            raise ToolError(marca + generico) from None
        finally:
            duracion_s = time.perf_counter() - inicio
            duracion_ms = int(duracion_s * 1000)
            auditada = await _auditar(nombre, user_id, argumentos, n_filas, duracion_ms, error)
            # También con error: el de Postgres puede citar el valor de una celda.
            responde = respuesta is not None or error is not None
            sin_rastro = not auditada and responde and perfil == "admin"
            if sin_rastro:
                outcome = "audit_failed"
            mcp_tool_calls_total.labels(tool=nombre, outcome=outcome).inc()
            mcp_tool_duration_seconds.labels(tool=nombre).observe(duracion_s)
            if sin_rastro:
                # El acceso de administración ve los datos de todos los clientes: sin
                # rastro no hay respuesta (ADR-039). Sustituye al `return` de arriba.
                raise ToolError(marca + ERROR_SIN_RASTRO)

    # El SDK lee la firma con `inspect.signature(..., eval_str=True)`: se le da
    # la de `fn` ya evaluada (sus módulos usan `from __future__ import
    # annotations`) y con el tipo de retorno real de la envoltura.
    # `Annotated[CallToolResult, salida]` es la forma del SDK de publicar
    # `outputSchema` y validar contra él el `structuredContent`.
    retorno = CallToolResult if salida is None else Annotated[CallToolResult, salida]
    envuelta.__signature__ = firma.replace(  # type: ignore[attr-defined]  # atributo estándar de inspect
        return_annotation=retorno
    )
    return envuelta
