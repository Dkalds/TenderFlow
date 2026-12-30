"""Cuentas y seguridad: lo que el usuario no podía gobernar (C2).

Cuatro huecos que el plan complementario mide, y que estos tests fijan:

- `db/sessions.py::list_active_sessions` existía y **nadie la llamaba**: el
  usuario solo tenía «cerrar todas» (hecho 7).
- `api_key_tiers` existe desde `v28` con tres tiers sembrados y **ninguna ruta
  ni middleware leía la columna** (hecho 9).
- Los errores de JavaScript terminaban en un `log.warning` (hecho 12).
- Las preferencias de notificación **no las modelaba nada** (hecho 13).
"""

from __future__ import annotations

from pathlib import Path

import pytest


class TestSesiones:
    def test_el_id_publico_no_es_el_token_ni_el_hash(self) -> None:
        """Lo que sale a la API no puede abrir la sesión."""
        from db.sessions import SESSION_PUBLIC_ID_LEN, session_public_id

        hash_completo = "a" * 64
        publico = session_public_id(hash_completo)
        assert publico == "a" * SESSION_PUBLIC_ID_LEN
        assert len(publico) < len(hash_completo)

    def test_un_id_corto_no_revoca_nada(self) -> None:
        """Un prefijo de dos caracteres casaría con muchas sesiones."""
        from db.sessions import revoke_session_by_public_id

        assert revoke_session_by_public_id(1, "") is False
        assert revoke_session_by_public_id(1, "ab") is False

    def test_el_listado_no_expone_el_hash(self) -> None:
        from api.routes.me import SessionOut

        campos = set(SessionOut.model_fields)
        assert "token_hash" not in campos
        assert "token" not in campos
        assert "actual" in campos, "sin esto el usuario no sabe cuál es la suya"


class TestPresupuestoPorOrganizacion:
    """C2.9 — dos usuarios de la misma organización comparten cubo."""

    @staticmethod
    def _guard(**kwargs: object):
        from llm.budget import BudgetGuard

        base: dict[str, object] = {
            "daily_limit_usd": 100.0,
            "monthly_limit_usd": 1000.0,
            "daily_limit_usd_per_user": 50.0,
            "daily_limit_usd_per_org": 1.5,
            "mode": "enforce",
        }
        base.update(kwargs)
        return BudgetGuard(**base)  # type: ignore[arg-type]

    def test_dos_usuarios_de_la_misma_organizacion_comparten(self) -> None:
        from llm.budget import LLMBudgetExceeded

        g = self._guard()
        g.record(1.0, "usuario-a", "org-7")
        g.check("usuario-a", "org-7")  # 1.0 < 1.5: pasa

        g.record(1.0, "usuario-b", "org-7")
        with pytest.raises(LLMBudgetExceeded) as exc:
            g.check("usuario-b", "org-7")
        assert exc.value.scope == "org"

    def test_otra_organizacion_no_se_ve_afectada(self) -> None:
        g = self._guard()
        g.record(5.0, "usuario-a", "org-7")
        g.check("usuario-c", "org-9")

    def test_el_429_dice_que_cubo_se_agoto(self) -> None:
        """«Presupuesto agotado» sin ámbito hace creer que el servicio cayó."""
        from llm.budget import LLMBudgetExceeded

        assert "organización" in str(LLMBudgetExceeded("daily", 2.0, 1.0, scope="org"))
        assert "cuenta" in str(LLMBudgetExceeded("daily", 2.0, 1.0, scope="user"))
        assert "global" in str(LLMBudgetExceeded("daily", 2.0, 1.0, scope="global"))

    def test_el_cubo_se_alimenta_ademas_de_comprobarse(self) -> None:
        """Un tope que no acumula no corta nunca: el modo de fallo del ítem."""
        g = self._guard(daily_limit_usd_per_org=1000.0)
        g.record(3.0, None, "org-7")
        assert g.spent("daily", "org:org-7") == pytest.approx(3.0)

    def test_sin_organizacion_se_comporta_como_antes(self) -> None:
        g = self._guard()
        g.record(10.0, "usuario-a")
        g.check("usuario-a")


class TestErroresDeCliente:
    def test_la_huella_agrupa_el_mismo_error(self) -> None:
        """Mil ocurrencias son una fila, no mil: eso es lo que el log no daba."""
        from db.repositories.client_errors import fingerprint

        a = fingerprint(
            mensaje="Cannot read x of undefined at line 4211", ruta="/radar", origen="onerror"
        )
        b = fingerprint(
            mensaje="Cannot read x of undefined at line 9873", ruta="/radar", origen="onerror"
        )
        assert a == b, "los números que cambian entre ocurrencias no crean errores nuevos"

    def test_errores_distintos_no_colisionan(self) -> None:
        from db.repositories.client_errors import fingerprint

        a = fingerprint(mensaje="Cannot read x", ruta="/radar", origen="onerror")
        b = fingerprint(mensaje="Network request failed", ruta="/radar", origen="onerror")
        assert a != b

    def test_la_ruta_forma_parte_de_la_huella(self) -> None:
        """El mismo mensaje en dos pantallas son dos problemas distintos."""
        from db.repositories.client_errors import fingerprint

        a = fingerprint(mensaje="boom", ruta="/radar", origen="onerror")
        b = fingerprint(mensaje="boom", ruta="/detalle", origen="onerror")
        assert a != b

    def test_la_fila_no_lleva_identidad(self) -> None:
        from api.routes.security import ClientErrorRow

        campos = set(ClientErrorRow.model_fields)
        for prohibido in ("ip", "email", "user_id", "user_agent", "query"):
            assert prohibido not in campos, f"la tabla no puede guardar {prohibido}"

    def test_la_retencion_purga_por_la_ultima_ocurrencia(self) -> None:
        """Un error que sigue pasando no caduca por haber empezado hace un mes."""
        from scheduler.retention import COLUMNA_FECHA

        assert COLUMNA_FECHA["client_errors"] == "ultima_vez"


class TestPreferenciasDeNotificacion:
    def test_el_defecto_no_es_apagado(self) -> None:
        """Apagar por omisión hace que nadie se entere y nadie sepa por qué."""
        from db.repositories.notification_preferences import DEFECTOS

        assert DEFECTOS["in_app"] == "immediate"
        assert DEFECTOS["email"] == "daily"

    def test_el_webhook_dice_lo_que_hace(self) -> None:
        """Es el valor que pinta Ajustes, y el despachador entrega mientras no lo
        apaguen todos los destinatarios (`resolver_explicita`, ver
        `tests/test_unit_c6_*`): enseñar «no avisar» ahí era mentira."""
        from db.repositories.notification_preferences import frecuencia_por_defecto

        assert frecuencia_por_defecto("webhook") == "immediate"

    def test_ajustes_ofrece_todo_lo_que_llega_y_nada_mas(self) -> None:
        """Un control sin lector no hace nada; un aviso sin control no se puede callar."""
        from db.repositories.notification_preferences import (
            AVISOS,
            EMPRESAS_VIGILADAS,
            INFORME_SEMANAL,
        )
        from shared.events import CATALOGO

        # Sus frecuencias son de cada regla o entrada, en Mi Watchlist.
        por_regla = {"watchlist_rule.matched", "watchlist_rule.sin_revision", "watchlist_match"}
        personales = {
            spec.tipo: spec
            for spec in CATALOGO.values()
            if {"in_app", "digest"} & set(spec.canales) and spec.tipo not in por_regla
        }
        assert all(spec.clave_ajustes for spec in personales.values())
        claves = {spec.clave_ajustes: spec for spec in personales.values()}
        ofrecidos = {aviso.tipo: aviso for aviso in AVISOS}
        assert set(ofrecidos) == set(claves) | {EMPRESAS_VIGILADAS, INFORME_SEMANAL}

        for clave, spec in claves.items():
            canales = {canal.canal: canal for canal in ofrecidos[str(clave)].canales}
            assert ("in_app" in canales) == ("in_app" in spec.canales), clave
            assert ("email" in canales) == ("digest" in spec.canales), clave
            assert ("webhook" in canales) == spec.webhook_en_ajustes, clave
            for canal in canales.values():
                assert canal.defecto in canal.frecuencias, clave

    def test_un_canal_desconocido_no_notifica(self) -> None:
        from db.repositories.notification_preferences import frecuencia_por_defecto

        assert frecuencia_por_defecto("telepatia") == "off"

    def test_el_vocabulario_es_cerrado(self) -> None:
        from db.repositories.notification_preferences import CANALES, FRECUENCIAS, guardar_varias

        assert set(FRECUENCIAS) == {"immediate", "daily", "off"}
        assert set(CANALES) == {"email", "in_app", "webhook"}
        with pytest.raises(ValueError, match="frecuencia"):
            guardar_varias(1, [("pursuit.assigned", "email", "a-veces", None)])
        with pytest.raises(ValueError, match="canal"):
            guardar_varias(1, [("pursuit.assigned", "paloma", "off", None)])


class TestTiersDeApiKey:
    def test_el_bucket_no_expone_el_token(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Ni el token ni su hash entero salen a la clave de Redis; dos claves no la comparten."""
        from starlette.requests import HTTPConnection

        import api.middleware as mod
        from api.auth import hash_api_key

        monkeypatch.setattr(mod, "_tier_de_clave", lambda _hash: (True, None))
        cubos = set()
        for clave in ("clave-uno", "clave-dos"):
            cabeceras = [(b"x-api-key", clave.encode())]
            resuelto = mod._tier_bucket(HTTPConnection({"type": "http", "headers": cabeceras}))
            assert resuelto is not None
            cubo, _ = resuelto
            assert clave not in cubo
            assert hash_api_key(clave) not in cubo
            cubos.add(cubo)
        assert len(cubos) == 2

    def test_los_scopes_reservados_no_se_autoconceden(self) -> None:
        """Crear la clave la pide el usuario: sin esto, es escalada servida."""
        from fastapi import HTTPException

        from api.routes.me import _SCOPES_RESERVADOS, _validar_scopes

        assert {"admin", "*"} <= _SCOPES_RESERVADOS
        with pytest.raises(HTTPException) as exc:
            _validar_scopes("admin,data:read", {"is_admin": False})
        assert exc.value.status_code == 403
        assert _validar_scopes("data:read", {"is_admin": False}) == "data:read"

    def test_metrics_read_tampoco_se_autoconcede(self) -> None:
        """`metrics:read` abre las métricas de toda la plataforma: solo para admins."""
        from fastapi import HTTPException

        from api.routes.me import _validar_scopes
        from api.routes.metrics import SCOPE_METRICAS

        with pytest.raises(HTTPException) as exc:
            _validar_scopes(f"{SCOPE_METRICAS},data:read", {"is_admin": False})
        assert exc.value.status_code == 403
        assert _validar_scopes(SCOPE_METRICAS, {"is_admin": True}) == SCOPE_METRICAS

    def test_un_admin_si_puede(self) -> None:
        from api.routes.me import _validar_scopes

        assert _validar_scopes("admin", {"is_admin": True}) == "admin"


class TestReintentoDeWebhooks:
    """C2.4 — un despliegue del receptor no puede perder eventos."""

    def test_el_backoff_es_exponencial_desde_un_minuto(self) -> None:
        from datetime import timedelta

        from shared.webhook_retry import espera_para

        assert espera_para(1) == timedelta(0)
        assert espera_para(2) == timedelta(minutes=1)
        assert espera_para(3) == timedelta(minutes=2)
        assert espera_para(4) == timedelta(minutes=4)
        assert espera_para(5) == timedelta(minutes=8)
        assert espera_para(6) == timedelta(minutes=16)

    def test_agotados_los_intentos_no_hay_espera(self) -> None:
        """`None` y no cero: confundirlas haría un bucle."""
        from shared.webhook_retry import MAX_INTENTOS, espera_para

        assert espera_para(MAX_INTENTOS + 1) is None

    def test_el_techo_esta_puesto_antes_de_necesitarlo(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Subir MAX_INTENTOS no puede mandar un reintento a dos días vista."""
        from datetime import timedelta

        import shared.webhook_retry as mod

        assert mod.espera_para(20) is None  # el tope de intentos manda antes
        monkeypatch.setattr(mod, "MAX_INTENTOS", 30)
        assert mod.espera_para(20) == timedelta(hours=6)

    def test_tres_fallos_y_un_exito_dejan_la_entrega_entregada(self) -> None:
        """El criterio de aceptación del ítem, literal."""
        from shared.webhook_retry import decidir

        intentos = 0
        for _ in range(3):
            intentos += 1
            d = decidir(exito=False, intentos_hechos=intentos)
            assert d.estado == "pending"
            assert d.desactivar is False, "un fallo transitorio no desactiva el webhook"
            assert d.proximo_intento is not None

        intentos += 1
        final = decidir(exito=True, intentos_hechos=intentos)
        assert final.estado == "delivered"
        assert final.proximo_intento is None
        assert final.desactivar is False

    def test_solo_se_desactiva_tras_agotar_los_reintentos(self) -> None:
        from shared.webhook_retry import MAX_INTENTOS, decidir

        for intentos in range(1, MAX_INTENTOS):
            assert decidir(exito=False, intentos_hechos=intentos).desactivar is False
        agotado = decidir(exito=False, intentos_hechos=MAX_INTENTOS)
        assert agotado.estado == "failed"
        assert agotado.desactivar is True

    def test_la_reentrega_no_reinicia_el_contador(self, tmp_db) -> None:
        """Si lo reiniciara, el botón sería reintentar un endpoint muerto sin fin."""
        from db.database import connect
        from db.repositories.webhooks import WebhookRepository, crear_entrega, encolar_reintento

        webhook_id, _ = WebhookRepository().create(
            name="muerto", url="https://hooks.example.com/muerto", event_types=["*"]
        )
        entrega = crear_entrega(
            webhook_id=webhook_id,
            event_type="pursuit.updated",
            payload_json="{}",
            delivery_uid="uid-muerto",
            estado="failed",
            status_code=500,
            success=False,
            proximo_intento=None,
            error=None,
        )
        assert entrega is not None
        with connect() as c:
            c.execute("UPDATE webhook_deliveries SET intentos = 3 WHERE id = %s", (entrega,))

        ahora = "2026-09-06T00:00:00+00:00"
        assert encolar_reintento(entrega, webhook_id=webhook_id, ahora=ahora) == "encolada"

        with connect() as c:
            fila = c.execute(
                "SELECT estado, intentos FROM webhook_deliveries WHERE id = %s", (entrega,)
            ).fetchone()
        assert tuple(fila) == ("pending", 3)


class TestCspEstilosInline:
    """C2.8 — `style-src` sin `'unsafe-inline'`, y lo que lo mantiene así."""

    def test_el_ratchet_solo_baja(self) -> None:
        from scripts.check_inline_styles import MAX_ESTILOS_INLINE, contar

        total = sum(contar().values())
        assert total <= MAX_ESTILOS_INLINE, (
            f"{total - MAX_ESTILOS_INLINE} estilo/s inline nuevo/s: `style-src` no "
            "lleva `'unsafe-inline'`, y si se pinta en servidor no se aplica"
        )

    def test_cuenta_lo_que_llega_al_dom_y_no_lo_que_se_pinta_a_png(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Medido: `style={expr}` viola igual que `style={{…}}`; `next/og` no llega al DOM."""
        import scripts.check_inline_styles as mod

        web = tmp_path / "web" / "src"
        web.mkdir(parents=True)
        (web / "panel.tsx").write_text(
            "// a diferencia de next/og, esto sí llega al DOM\n"
            "<div style={{ width: 1 }} />\n<div style={estilo} />\n<style>{HOJA}</style>\n",
            encoding="utf-8",
        )
        (web / "opengraph-image.tsx").write_text(
            'import { ImageResponse } from "next/og";\n<div style={{ width: 1 }} />\n',
            encoding="utf-8",
        )
        monkeypatch.setattr(mod, "_REPO_ROOT", tmp_path)
        monkeypatch.setattr(mod, "_WEB_SRC", web)

        assert mod.contar() == {"web/src/panel.tsx": 2}

    def test_la_altura_de_panel_en_clase_no_se_separa_de_su_constante(self) -> None:
        """Tres `style={{ minHeight: ALTO }}` pasaron a `min-h-[Npx]`.

        Es la clase de estilo inline que se puede retirar sin romper nada: `ALTO`
        es una constante de módulo, no un valor calculado, y una clase Tailwind
        compila a hoja de estilos. Pero el literal de la clase y la constante son
        dos sitios, y este test los ata: la constante sigue viva porque
        `PanelLoading`/`PanelEmpty` la reciben como `height`.
        """
        import re
        from pathlib import Path

        web = Path(__file__).resolve().parent.parent / "web" / "src"
        casos = [
            # Los tres cortes de Publicaciones comparten la clase como
            # `ALTO_MINIMO`, declarada junto a su `ALTO`.
            (
                web / "app/(dashboard)/resumen/_components/publicaciones/publicaciones-data.ts",
                web / "app/(dashboard)/resumen/_components/publicaciones/publicaciones-data.ts",
            ),
        ]
        for fichero_clase, fichero_constante in casos:
            uso = fichero_clase.read_text(encoding="utf-8")
            fuente = fichero_constante.read_text(encoding="utf-8")
            declarada = re.search(r"const ALTO = (\d+)", fuente)
            assert declarada, f"ALTO no se declara en {fichero_constante.name}"
            clases = set(re.findall(r"min-h-\[(\d+)px\]", uso))
            assert clases == {declarada.group(1)}, (
                f"{fichero_clase.name} usa min-h-{clases} y su ALTO vale "
                f"{declarada.group(1)}: se han separado"
            )


class TestCicloDeVidaDeLaOrganizacion:
    """C2.2 — traspaso, salida y borrado (ADR-030 §D)."""

    def test_el_borrado_exige_sesion_reciente(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Se lleva trabajo de otras personas y no tiene deshacer: una sesión de hace
        dos días no basta. La API key la rechaza `test_unit_rutas_pursuits_contrato`."""
        from datetime import UTC, datetime, timedelta

        from fastapi.testclient import TestClient

        import api.routes.organizations as rutas
        from api.app import app
        from api.routes.dual_auth import require_any_auth

        borradas: list[object] = []
        monkeypatch.setattr(rutas, "borrar_organizacion", lambda **k: borradas.append(k))
        monkeypatch.setitem(
            app.dependency_overrides,
            require_any_auth,
            lambda: {
                "user_id": 5,
                "scopes": ["*"],
                "auth_method": "session",
                "authenticated_at": (datetime.now(UTC) - timedelta(days=2)).isoformat(),
                "mfa_required": False,
            },
        )

        respuesta = TestClient(app, raise_server_exceptions=False).post(
            "/api/v1/organizations/1/delete", json={"confirmacion": "BORRAR"}
        )

        assert respuesta.status_code == 403, respuesta.text
        assert borradas == []


class TestEntregaReintentable:
    """C2.4 — la parte que faltaba: que el reintento *ocurra*.

    `decidir()` sabía cuándo tocaba el siguiente intento y `pendientes_de_reintento`
    sabía leerlos, pero `trigger_event` no dejaba nada `pending` y ningún job
    miraba la cola: la capacidad estaba escrita y no tenía puerta. El primer
    intento vive hoy en `entregar_firmado`, el único camino de salida (lo usa el
    despachador del outbox).
    """

    @staticmethod
    def _webhook_falso(monkeypatch, status_code: int):
        """Aísla `entregar_firmado` de la red y de Postgres, y devuelve lo escrito."""
        import db.webhooks as wh

        escrito: dict[str, object] = {}
        enviado: list[dict[str, object]] = []

        monkeypatch.setattr(wh, "validate_outbound_url", lambda *_a, **_k: None)
        monkeypatch.setattr(wh, "_resolve_secret", lambda _wid, s: s)
        monkeypatch.setattr(wh, "_record_delivery", lambda *_a, **_k: None)
        monkeypatch.setattr(wh, "marcar_webhook_tras_intento", lambda *_a, **_k: None)
        monkeypatch.setattr(wh, "crear_entrega", lambda **kw: escrito.update(kw) or 1)

        def _fake_send(*, url, headers, body, allowed_hosts):
            enviado.append({"url": url, "headers": headers, "body": body})
            return status_code, None

        monkeypatch.setattr(wh, "_intentar_entrega", _fake_send)
        return escrito, enviado

    @staticmethod
    def _entregar() -> bool:
        import db.webhooks as wh

        return wh.entregar_firmado(
            webhook_id=7,
            url="https://hook.example.com/x",
            stored_secret="s3cret",  # pragma: allowlist secret
            event_type="watchlist_match",
            body=b'{"event":"watchlist_match","data":{"id":1}}',
            momento_iso="2026-09-06T00:00:00+00:00",
            allowed_hosts=frozenset(),
        )

    def test_una_entrega_fallida_queda_pendiente_con_fecha(self, monkeypatch) -> None:
        escrito, _ = self._webhook_falso(monkeypatch, 503)
        assert self._entregar() is False
        assert escrito["estado"] == "pending"
        assert escrito["proximo_intento"] is not None, (
            "sin fecha de reintento la fila es un registro histórico, no una cola"
        )

    def test_una_entrega_correcta_no_deja_cola(self, monkeypatch) -> None:
        escrito, _ = self._webhook_falso(monkeypatch, 200)
        assert self._entregar() is True
        assert escrito["estado"] == "delivered"
        assert escrito["proximo_intento"] is None

    def test_la_entrega_guarda_el_cuerpo_que_firmó(self, monkeypatch) -> None:
        """Reconstruirlo en el reintento cambiaría el `timestamp`, y con él la firma."""
        escrito, enviado = self._webhook_falso(monkeypatch, 500)
        self._entregar()
        assert escrito["payload_json"].encode("utf-8") == enviado[0]["body"]

    def test_el_identificador_de_entrega_viaja_en_la_cabecera(self, monkeypatch) -> None:
        escrito, enviado = self._webhook_falso(monkeypatch, 500)
        self._entregar()
        assert enviado[0]["headers"]["X-Webhook-Delivery"] == escrito["delivery_uid"]

    def test_el_reenvío_repite_cuerpo_firma_e_identificador(self, monkeypatch) -> None:
        """El criterio del ítem: la firma se recalcula sobre el **mismo** cuerpo."""
        import db.webhooks as wh

        intentos: list[dict[str, object]] = []
        estados: list[dict[str, object]] = []

        class _Cursor:
            def execute(self, *_a, **_k):
                return self

            def fetchone(self):
                return ("https://hook.example.com/x", "s3cret")

            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

        monkeypatch.setattr(wh, "connect", lambda: _Cursor())
        monkeypatch.setattr(wh, "validate_outbound_url", lambda *_a, **_k: None)
        monkeypatch.setattr(wh, "_allowed_webhook_hosts", frozenset)
        monkeypatch.setattr(wh, "_resolve_secret", lambda _wid, s: s)
        monkeypatch.setattr(wh, "_record_delivery", lambda *_a, **_k: None)
        monkeypatch.setattr(wh, "marcar_webhook_tras_intento", lambda *_a, **_k: None)
        monkeypatch.setattr(
            wh, "marcar_para_reintento", lambda _id, **kw: estados.append(kw) or True
        )

        def _fake_send(*, url, headers, body, allowed_hosts):
            intentos.append({"headers": headers, "body": body})
            return (200 if len(intentos) == 4 else 503), None

        monkeypatch.setattr(wh, "_intentar_entrega", _fake_send)

        entrega = {
            "id": 42,
            "webhook_id": 7,
            "event_type": "watchlist_match",
            "payload_json": '{"event":"watchlist_match","data":{},"timestamp":"2026-09-06T00:00:00Z"}',
            "delivery_uid": "abc123",
            "intentos": 1,
        }
        for n in (1, 2, 3):
            assert wh.reenviar(entrega) is False
            entrega["intentos"] = n + 1
            assert estados[-1]["estado"] == "pending"

        assert wh.reenviar(entrega) is True
        assert estados[-1]["estado"] == "delivered"
        assert estados[-1]["proximo_intento"] is None

        firmas = {i["headers"]["X-Webhook-Signature"] for i in intentos}
        cuerpos = {i["body"] for i in intentos}
        uids = {i["headers"]["X-Webhook-Delivery"] for i in intentos}
        assert len(cuerpos) == 1, "el reintento cambió el cuerpo"
        assert len(firmas) == 1, "la firma dejó de cuadrar con el cuerpo original"
        assert uids == {"abc123"}, "el receptor no podría deduplicar"

    def test_el_bloqueo_ssrf_no_entra_en_la_cola(self, monkeypatch) -> None:
        """Reintentar una IP privada seis veces no la vuelve pública."""
        import db.webhooks as wh

        estados: list[dict[str, object]] = []
        monkeypatch.setattr(
            wh,
            "validate_outbound_url",
            lambda *_a, **_k: (_ for _ in ()).throw(ValueError("ip privada")),
        )
        monkeypatch.setattr(wh, "_allowed_webhook_hosts", frozenset)
        monkeypatch.setattr(
            wh, "marcar_para_reintento", lambda _id, **kw: estados.append(kw) or True
        )

        class _Cursor:
            def execute(self, *_a, **_k):
                return self

            def fetchone(self):
                return ("https://10.0.0.1/x", "s")

            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

        monkeypatch.setattr(wh, "connect", lambda: _Cursor())
        entrega = {
            "id": 42,
            "webhook_id": 7,
            "event_type": "e",
            "payload_json": "{}",
            "delivery_uid": "u",
            "intentos": 1,
        }
        assert wh.reenviar(entrega) is False
        assert estados[-1]["estado"] == "failed"
        assert estados[-1]["proximo_intento"] is None

    def test_el_job_está_en_el_plano_de_ejecución(self) -> None:
        """Un job fuera de `CANONICAL_STEPS` es código que en producción no corre."""
        from scheduler.jobs import build_default_registry
        from scheduler.pipeline_runs import CANONICAL_STEPS, STEP_TIER

        job = next(j for j in build_default_registry() if j.name == "webhook_reintentos")
        assert job.plane == "pipeline"
        assert "webhook_reintentos" in CANONICAL_STEPS
        assert STEP_TIER["webhook_reintentos"] == "advisory", (
            "un receptor externo caído no puede sacar la pasada en rojo"
        )

    def test_el_job_tolera_la_tabla_sin_migrar(self, monkeypatch) -> None:
        import db.repositories.webhooks as repo
        import scheduler.jobs.webhook_reintentos as job

        def _boom(**_kw):
            raise RuntimeError("column proximo_intento does not exist")

        monkeypatch.setattr(repo, "pendientes_de_reintento", _boom)
        assert job.run() == {"pendientes": 0, "entregadas": 0, "fallidas": 0}
