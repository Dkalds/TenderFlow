"""`scripts/descargar_modelo_embeddings.py`: revisión fija, sha256 obligatorio, todo o nada.

Sin red: el abridor de URLs se sustituye por uno que sirve bytes en memoria.
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Any

import pytest

from scripts import descargar_modelo_embeddings as mod

_COMMIT = "a" * 40
_CONTENIDO = {
    "onnx/model.onnx": b"grafo onnx",
    "tokenizer.json": b'{"model": {}}',
    "sentence_bert_config.json": b'{"max_seq_length": 128}',
}


def _sha(ruta: str) -> str:
    return hashlib.sha256(_CONTENIDO[ruta]).hexdigest()


def _descargar(
    destino: Path, pedidas: list[str], *, revision: str = _COMMIT, **hashes: str
) -> None:
    """Descarga de ``_CONTENIDO``, anotando las URL en ``pedidas``. ``hashes`` pisa los buenos."""

    def abrir(url: str) -> Any:
        pedidas.append(url)
        return mod._Respuesta(io.BytesIO(_CONTENIDO[url.split(f"/resolve/{_COMMIT}/", 1)[1]]))

    buenos = {
        "sha256_modelo": _sha("onnx/model.onnx"),
        "sha256_tokenizador": _sha("tokenizer.json"),
        "sha256_config": _sha("sentence_bert_config.json"),
    }
    mod.descargar(
        repo=mod.REPO_POR_DEFECTO,
        revision=revision,
        destino=destino,
        lista=mod.ficheros(**(buenos | hashes)),
        abrir=abrir,
    )


def test_descarga_verifica_y_deja_origen(tmp_path: Path) -> None:
    destino = tmp_path / "embeddings"
    pedidas: list[str] = []

    _descargar(destino, pedidas)

    assert (destino / "model.onnx").read_bytes() == _CONTENIDO["onnx/model.onnx"]
    assert (destino / "tokenizer.json").is_file()
    assert (destino / "sentence_bert_config.json").is_file()
    origen = json.loads((destino / "origen.json").read_text(encoding="utf-8"))
    assert origen["repo"] == mod.REPO_POR_DEFECTO
    assert origen["revision"] == _COMMIT
    assert set(origen["ficheros"]) == {"model.onnx", "tokenizer.json", "sentence_bert_config.json"}
    assert all(
        u.startswith(f"https://huggingface.co/{mod.REPO_POR_DEFECTO}/resolve/") for u in pedidas
    )
    # Sin restos del directorio temporal junto al destino.
    assert [p.name for p in tmp_path.iterdir()] == ["embeddings"]


def test_un_hash_que_no_cuadra_no_deja_nada(tmp_path: Path) -> None:
    with pytest.raises(mod.DescargaInvalida, match=r"tokenizer\.json"):
        _descargar(tmp_path / "embeddings", [], sha256_tokenizador="0" * 64)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("cambio", "motivo"),
    [
        ({"revision": "main"}, "commit"),
        ({"revision": "v1.0"}, "commit"),
        ({"revision": "A" * 40}, "commit"),
        ({"revision": "a" * 39}, "commit"),
        ({"sha256_config": ""}, "sha256"),
    ],
    ids=["rama", "etiqueta", "mayusculas", "commit-corto", "sin-hash"],
)
def test_sin_commit_o_sin_hash_no_se_pide_nada(
    tmp_path: Path, cambio: dict[str, str], motivo: str
) -> None:
    pedidas: list[str] = []
    with pytest.raises(mod.DescargaInvalida, match=motivo):
        _descargar(tmp_path / "x", pedidas, **cambio)
    assert pedidas == []


def test_sin_revision_sale_bien_y_sin_modelo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """El CI construye la imagen sin argumentos: no puede fallar ni bajar nada."""
    monkeypatch.delenv("EMBEDDINGS_ONNX_REVISION", raising=False)
    destino = tmp_path / "embeddings"

    assert mod.main(["--destino", str(destino)]) == 0

    assert destino.is_dir() and list(destino.iterdir()) == []
    assert "sin EMBEDDINGS_ONNX_REVISION" in capsys.readouterr().out


def test_con_revision_y_sin_hashes_falla(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("MODELO", "TOKENIZADOR", "CONFIG"):
        monkeypatch.delenv(f"EMBEDDINGS_ONNX_SHA256_{var}", raising=False)
    assert mod.main(["--destino", str(tmp_path / "e"), "--revision", _COMMIT]) == 1


def test_solo_https() -> None:
    with pytest.raises(mod.DescargaInvalida, match="HTTPS"):
        mod._abrir_url("http://huggingface.co/x")
