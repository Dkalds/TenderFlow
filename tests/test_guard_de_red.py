"""El guard de red de ``tests/conftest.py``: un test ``unit`` no sale de la máquina.

Salir **falla**, no simula «sin red»: ``shared/release_assets.py`` se traga
cualquier ``Exception``, así que un ``OSError`` dejaría en verde al test que
descarga un modelo de GitHub sin querer.
"""

from __future__ import annotations

import contextlib
import re
import socket
from collections.abc import Iterator

import pytest

# Capturado al importar el módulo, antes de que ningún fixture parchee nada.
_GETADDRINFO_REAL = socket.getaddrinfo

Corte = pytest.fail.Exception

# TEST-NET-3 (RFC 5737): reservada para documentación, no la enruta nadie.
_IP_EXTERNA = "203.0.113.7"


@contextlib.contextmanager
def _corte_esperado(salidas: list[str], destino: str) -> Iterator[None]:
    """El bloque tiene que cortarse intentando llegar a ``destino``.

    Vacía ``salidas`` al salir: si no, el guard dejaría el test en rojo al terminar.
    """
    with pytest.raises(Corte, match=re.escape(destino)):
        yield
    assert len(salidas) == 1
    salidas.clear()


@pytest.mark.parametrize("metodo", ["connect", "connect_ex"])
def test_conectar_a_una_ip_externa_hace_fallar_el_test(
    _sin_red_en_tests_unitarios: list[str], metodo: str
) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        with _corte_esperado(_sin_red_en_tests_unitarios, _IP_EXTERNA):
            getattr(sock, metodo)((_IP_EXTERNA, 443))


def test_resolver_un_host_externo_atraviesa_el_except_exception_del_codigo(
    _sin_red_en_tests_unitarios: list[str],
) -> None:
    with (
        _corte_esperado(_sin_red_en_tests_unitarios, "example.com"),
        contextlib.suppress(Exception),
    ):
        socket.getaddrinfo("example.com", 443)


def test_el_loopback_sigue_abierto() -> None:
    """Un servidor de pega en la propia máquina no es «la red»."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as servidor:
        servidor.bind(("127.0.0.1", 0))
        servidor.listen(1)
        with socket.create_connection(servidor.getsockname(), timeout=2) as cliente:
            assert cliente.getpeername() == servidor.getsockname()


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "::1", "192.168.1.1", None])
def test_resolver_sin_salir_de_la_maquina_no_se_corta(host: str | None) -> None:
    """``getaddrinfo`` no consulta a ningún DNS con loopback ni con un literal de
    IP, tampoco privado: ``shared/ssrf.py`` pasa las IP por ahí."""
    assert socket.getaddrinfo(host, 80, type=socket.SOCK_STREAM)


@pytest.mark.xfail(
    strict=True, raises=Corte, reason="un corte tragado tiene que dejar el test en rojo"
)
def test_un_corte_que_el_codigo_se_traga_deja_el_test_en_rojo() -> None:
    """``except BaseException``, un hilo, un ``gather(return_exceptions=True)``…

    El cuerpo acaba sin error y el fallo llega al terminar: un XPASS estricto
    diría que ese mecanismo ha dejado de funcionar.
    """
    with contextlib.suppress(BaseException):
        socket.getaddrinfo("example.com", 443)


def test_integration_no_lleva_el_guard() -> None:
    """Solo se vigila a los ``unit``; este, por su nombre, queda ``integration``."""
    assert socket.getaddrinfo is _GETADDRINFO_REAL
