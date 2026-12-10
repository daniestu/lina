# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""B3 («Lina menos pesada», 2026-12-08): antes de poner una canción buscada, mirar que el resultado se parezca a lo pedido. Caso real: se descargó el
primer resultado de YouTube cuando la búsqueda no encontraba la canción. Ahora se miran los primeros resultados (solo la lista, sin descargar) y solo
se pone uno cuyo título o canal tenga lo pedido; si ninguno, no suena nada y se dice lo más parecido, para preguntar. Si no se puede mirar, como
siempre. Sin red ni reproductor de verdad: nombres inventados."""
import pytest

from lina.nucleo import reproductor as RP

BUSCAR_DE_VERDAD = RP.candidatos_youtube          # conftest lo apaga en cada prueba


@pytest.mark.parametrize("consulta, titulo, canal, sale", [
    ("frobnicador", "Frobnicador - Canción Oficial (Videoclip)", "Frobnicador", True),
    ("la canción de la zarandaja", "Zarandaja - La canción (Directo)", "Zarandaja Oficial", True),
    ("Frobnicadór", "FROBNICADOR - en directo", "", True),                        # sin tildes ni mayúsculas
    ("frobnikador", "Frobnicador - Canción Oficial", "Frobnicador", True),         # casi igual: la voz lo oye un poco distinto
    ("fallaboy", "Fall Out Boy - Centuries", "Fall Out Boy", False),               # el ejemplo real: no se cambia por otro que suene parecido
    ("zarandaja azul", "Otra Cosa - Tema Distinto", "Nadie", False),
])
def test_se_parece_o_no(consulta, titulo, canal, sale):
    assert (RP.parecido(consulta, titulo, canal) >= RP.PARECIDO_MINIMO) is sale


@pytest.fixture
def poner(monkeypatch, tmp_path):
    monkeypatch.setattr(RP.shutil, "which", lambda p: f"/usr/bin/{p}")
    monkeypatch.setattr(RP, "enviar_mpv", lambda *a, **k: True)
    sonados = []
    monkeypatch.setattr(RP, "_sonar", lambda mpv, ytdlp, objetivo, *a, **k: sonados.append(objetivo) or (True, None, None))
    salida = []

    def llamar(consulta, candidatos):
        monkeypatch.setattr(RP, "candidatos_youtube", lambda ytdlp, c: candidatos)
        salida.clear()
        return RP.poner(consulta, ruta=tmp_path / "mpv.sock", salida=salida.append), sonados, salida
    return llamar


def test_pone_el_resultado_que_se_parece_aunque_no_sea_el_primero(poner):
    r, sonados, _ = poner("frobnicador", [{"titulo": "Otra Cosa", "canal": "Nadie", "url": "https://www.youtube.com/watch?v=otro"},
                                          {"titulo": "Frobnicador - Oficial", "canal": "Frobnicador", "url": "https://www.youtube.com/watch?v=bueno"}])
    assert r == 0 and sonados == ["https://www.youtube.com/watch?v=bueno"]


def test_si_ninguno_se_parece_no_suena_nada_y_dice_lo_mas_parecido(poner):
    r, sonados, salida = poner("fallaboy", [{"titulo": "Fall Out Boy - Centuries", "canal": "Fall Out Boy", "url": "https://www.youtube.com/watch?v=x"}])
    assert r == 3 and sonados == []
    assert salida == ["No encuentro «fallaboy» en YouTube. No suena nada. Lo más parecido es «Fall Out Boy - Centuries» (Fall Out Boy); "
                      "pregúntale si es eso o cómo se llama.",
                      "[candidato] Fall Out Boy - Centuries · Fall Out Boy · https://www.youtube.com/watch?v=x"]     # P8: para elegir lo mal oído


def test_si_no_se_puede_mirar_se_pone_como_siempre(poner):
    r, sonados, _ = poner("frobnicador", None)
    assert r == 0 and sonados == ["ytsearch1:frobnicador"]


def test_un_enlace_no_se_mira(poner):
    r, sonados, _ = poner("https://www.youtube.com/watch?v=abc", [])
    assert r == 0 and sonados == ["https://www.youtube.com/watch?v=abc"]


def test_mirar_solo_lee_la_lista_sin_descargar(monkeypatch):
    llamadas = []

    class Hecho:
        returncode, stdout = 0, ("Frobnicador - Oficial\tFrobnicador\thttps://www.youtube.com/watch?v=a\n"
                                 "Otra\tNA\thttps://www.youtube.com/watch?v=b\nbasura sin tabuladores\n")
    monkeypatch.setattr(RP.subprocess, "run", lambda argv, **k: llamadas.append(argv) or Hecho())
    c = BUSCAR_DE_VERDAD("/usr/bin/yt-dlp", "frobnicador")
    assert c == [{"titulo": "Frobnicador - Oficial", "canal": "Frobnicador", "url": "https://www.youtube.com/watch?v=a"},
                 {"titulo": "Otra", "canal": "", "url": "https://www.youtube.com/watch?v=b"}]
    assert "--flat-playlist" in llamadas[0] and llamadas[0][-1] == "ytsearch3:frobnicador" and "-o" not in llamadas[0]
