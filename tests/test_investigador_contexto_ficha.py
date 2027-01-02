"""El asistente responde de los mismos contratos que enseña la lista del Investigador."""

from __future__ import annotations

from typing import Any, get_args
from unittest.mock import patch

import pytest

from services.investigador import contexto_ficha
from services.investigador.contexto_ficha import contexto_de_ficha
from services.investigador.preguntas import FORMA, responder, traducir
from shared.dto import AvisoInvestigador, Ficha, PreguntaIn
from tests.semilla_ficha import HOY, contrato, duplicado, sap


def _contexto(top_k: int = 5, **campos: Any) -> tuple[list[dict[str, Any]], list[str]]:
    docs, cifras = contexto_de_ficha(
        Ficha.model_validate(campos), "¿Quién los ganó?", hoy=HOY, top_k=top_k
    )
    return docs, cifras.splitlines()


@pytest.fixture()
def contratos(tmp_db: object) -> None:
    for i, (ganadora, importe) in enumerate((("ACME SL", 100), ("ACME SL", 200), ("BETA SA", 50))):
        sap(
            f"s{i}",
            estado="ADJ",
            fecha_publicacion=f"2026-06-0{i + 1}",
            descripcion=f"Soporte {i}",
            importe=300.0,
            importe_tipo="sin_iva",
            importe_base_sin_iva=300.0,
            adjudicaciones=[{"nombre": ganadora, "importe_adjudicado": float(importe)}],
        )
    sap("quiza", raw_keywords="sap", titulo="Apartamentos SAP", cpv="55000000")
    # Nombra SAP y no es de SAP: buscando por palabras entraría.
    contrato("otro", titulo="Contrato sin SAP")


@pytest.mark.usefixtures("contratos")
class TestLosMismosQueLaLista:
    def test_la_cuenta_y_el_orden_son_los_de_la_pantalla(self):
        pregunta = PreguntaIn(ficha=Ficha(tecnologias=("SAP",)))
        pantalla = responder(pregunta, traducir(pregunta, hoy=HOY), hoy=HOY)
        docs, cifras = _contexto(top_k=2, tecnologias=["SAP"])

        assert pantalla.total == 3
        assert f"- Contratos que lo cumplen: {pantalla.total}" in cifras
        assert f"- En duda, fuera de esa cuenta: {pantalla.total_dudosos}" in cifras
        assert [d["id_externo"] for d in docs] == [c.id_externo for c in pantalla.contratos[:2]]
        assert cifras[-1] == (
            "- La muestra de expedientes son los primeros de la lista, en su orden"
        )

    def test_cada_contrato_lleva_lo_que_ensena_su_fila(self):
        docs, _ = _contexto(tecnologias=["SAP"])

        primero = docs[0]
        assert primero["descripcion"] == "Soporte 2"
        assert (primero["importe"], primero["adjudicado"]) == (300.0, 50.0)
        assert primero["adjudicatarias"] == "BETA SA"
        assert primero["baja_pct"] == pytest.approx(83.3, abs=0.1)

    def test_suma_y_ranking_de_todos_y_no_de_la_muestra(self):
        docs, cifras = _contexto(top_k=1, tecnologias=["SAP"])

        assert len(docs) == 1
        assert "- De ellos, admiten ofertas hoy: 0" in cifras
        assert "- Suma de lo adjudicado: 350 € (3 contratos)" in cifras
        (empresas,) = [linea for linea in cifras if "adjudicatarias" in linea]
        assert "ACME SL: 2 (300 €), BETA SA: 1 (50 €)" in empresas

    def test_un_ranking_lleva_el_suyo_y_no_otra_cuenta(self):
        docs, cifras = _contexto(tecnologias=["SAP"], salida="ranking_empresas", medida="importe")

        assert len(docs) == 3
        assert cifras[1] == (
            "- Empresas adjudicatarias, por importe adjudicado: ACME SL: 2 (300 €), "
            "BETA SA: 1 (50 €)"
        )
        assert sum("adjudicatarias" in linea for linea in cifras) == 1
        assert not any("lo cumplen:" in linea for linea in cifras)

    def test_sin_ninguno_lo_dice_y_ensena_lo_mas_parecido(self):
        docs, cifras = _contexto(tecnologias=["SAP"], baja_min=90)

        assert "- Contratos que lo cumplen: 0" in cifras
        assert docs[0]["id_externo"] == "s2"
        assert cifras[-1].endswith("lo más parecido: ninguno lo cumple")

    def test_sin_nada_que_ensenar_queda_la_cuenta(self):
        docs, cifras = _contexto(tecnologias=["ERP"])

        assert docs == []
        assert cifras[1] == "- Contratos que lo cumplen: 0"

    def test_si_falla_una_cifra_quedan_la_cuenta_y_la_muestra(self):
        with patch.object(contexto_ficha.repo, "ranking", side_effect=RuntimeError("tarda")):
            docs, cifras = _contexto(tecnologias=["SAP"])

        assert len(docs) == 3
        assert "- Contratos que lo cumplen: 3" in cifras


@pytest.mark.usefixtures("tmp_db")
class TestLasCuentasCuadran:
    def test_no_salen_mas_abiertos_que_contratos(self):
        """La lista aparta los posibles repetidos y las cifras no: se dice dónde cuentan."""
        for id_ in ("uno", "dos"):
            sap(
                id_,
                fecha_limite="2099-01-15T10:00:00+00:00",
                adjudicaciones=[{"importe_adjudicado": 100.0}],
            )
        duplicado("dos", "uno", "pending")
        _, cifras = _contexto(tecnologias=["SAP"])

        assert "- Contratos que lo cumplen: 1" in cifras
        assert "- 1 pueden estar repetidos y no se cuentan" in cifras
        assert "- De ellos, admiten ofertas hoy: 1" in cifras
        assert "- Suma de lo adjudicado: 200 € (2 contratos)" in cifras
        assert "- En esa suma y en los rankings, 1 pueden estar repetidos y sí se cuentan" in cifras

    def test_dice_cuantos_no_publican_su_duracion(self):
        sap("largo", duracion_valor=48.0, duracion_unidad="MON")
        sap("no-lo-dice")
        _, cifras = _contexto(tecnologias=["SAP"], duracion_min=36)

        assert "- Contratos que lo cumplen: 1" in cifras
        assert "- 1 cumplen lo demás y no publican cuánto duran" in cifras

    def test_dice_cuantos_no_publican_si_gano_una_pyme(self):
        for id_, es_pyme in (("si", 1), ("no", 0), ("no-lo-dice", None)):
            sap(id_, adjudicaciones=[{"importe_adjudicado": 100.0, "es_pyme": es_pyme}])
        docs, cifras = _contexto(tecnologias=["SAP"], adjudicataria="pyme")

        assert [d["id_externo"] for d in docs] == ["si"]
        assert cifras[0].endswith("tecnología SAP; la adjudicataria es una pyme")
        assert "- 1 cumplen lo demás y no publican si su adjudicataria es una pyme" in cifras

    def test_dice_el_nombre_que_no_encuentra(self):
        sap("uno", organo_contratacion="INTA")
        _, cifras = _contexto(organos=["INTA", "Nadie"])

        assert "- No aparecen en ningún contrato: Nadie" in cifras


class TestEnPalabras:
    def test_cada_filtro_y_cada_aviso_tienen_las_suyas(self):
        filtros = {
            next((c.removesuffix(s) for s in contexto_ficha._LIMITES if c.endswith(s)), c)
            for c in Ficha.model_fields.keys() - FORMA
        }
        assert filtros == contexto_ficha._FILTROS.keys()
        avisos = get_args(AvisoInvestigador.model_fields["tipo"].annotation)
        assert set(avisos) == contexto_ficha._AVISOS.keys()
        salidas = set(get_args(Ficha.model_fields["salida"].annotation)) - {"listado"}
        assert salidas == contexto_ficha._CIFRAS.keys() | contexto_ficha._RANKINGS.keys()

    def test_el_criterio_dice_los_limites_y_sus_unidades(self):
        ficha = Ficha(
            tecnologias=("SAP", "ERP"),
            presupuesto_min=5_000_000,
            baja_min=12.5,
            situacion="admite_ofertas",
            duracion_max=36,
            salida="suma_adjudicado",
        )
        assert contexto_ficha._criterio(ficha) == (
            "tecnología SAP o ERP; situación: admite ofertas; "
            "presupuesto sin IVA desde 5.000.000 €; baja desde 12,50 %; duración hasta 36 meses"
        )
        assert contexto_ficha._criterio(Ficha()) == "todos los contratos"
