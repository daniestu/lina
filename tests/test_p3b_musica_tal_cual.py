# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""P3b («Lina menos pesada», 2026-12-10): lo que pides poner se busca primero TAL CUAL lo dijiste. Caso real: dijiste «Fallaboy» (Swan Fyahbwoy), la IA
pidió «Fall Out Boy» y sonó otro artista. Si la IA lo cambia, se busca lo dicho; si no tiene coincidencia, no se pone lo que ella supuso: tiene que
investigarlo en la web y decir qué ha entendido. Lo genérico («algo de rock», «música relajante») y lo que solo añade («Queen») se pone como siempre.
Se decide por cómo está formada la consulta, sin listas. Casos inventados; sin red ni música."""
from unittest.mock import MagicMock

import pytest

from lina.nucleo import herramientas as H
from lina.nucleo import reproductor as REP


@pytest.mark.parametrize("consulta, frase, esperado", [
    ("Fall Out Boy", "Pon una canción de Fallaboy", "Fallaboy"),                   # cambiada: lo dicho
    ("Fall Out Boy Sugar", "Pon Sugar de Fallaboy", "Fallaboy Sugar"),             # solo se cambia lo cambiado
    ("Queen Bohemian Rhapsody", "Pon Bohemian Rhapsody", None),                    # solo añade: como está
    ("rock", "Pon algo de rock", None),                                            # genérico ya dicho
    ("rock music mix", "Pon algo de rock", None),
    ("relaxing music", "Pon música relajante", None),
    ("lofi hip hop", "pon música para concentrarme", None),
    ("ZXQVLORP", "Pon una canción de ZXQVLORP", None),
    ("Los Planetas", "pon algo de los planetas", None),
    ("https://www.youtube.com/watch?v=x", "pon esto", None),                      # un enlace, tal cual
    ("Swan Fyahbwoy", "Pon una canción de Fallaboy", None),                        # lo averiguado no se parece letra a letra: no se toca
])
def test_lo_dicho_tal_cual_por_como_esta_formada_la_consulta(consulta, frase, esperado):
    assert REP.lo_dicho_tal_cual(consulta, frase) == esperado


SIN_COINCIDENCIA = ("código de salida: 3 (1 s)\n\nNo encuentro «Fallaboy» en YouTube. No suena nada. Lo más parecido es «Frobni – Tanto» (Frobni "
                    "Oficial); pregúntale si es eso o cómo se llama.")


@pytest.fixture
def ej(monkeypatch):
    monkeypatch.setattr(H, "anotar", lambda *a: None)
    e = H.Ejecutor(avisar=MagicMock(), confirmar=True)
    e.pregunta_pura = "Pon una canción de Fallaboy"
    e.ejecutadas, e.respuestas, e.webs = [], {}, 0
    e.web_consultada = lambda: e.webs

    def falsa(args):
        e.ejecutadas.append(args["comando"])
        return e.respuestas.get(args["comando"], f"código de salida: 0 (2 s)\n\nSonando: {args['comando'].split('poner ', 1)[1]}.")
    monkeypatch.setattr(e, "_herramienta", falsa)
    return e


def _poner(ej, que):
    return str(ej.herramienta({"comando": f'lina musica poner "{que}"', "motivo": "música"}))


def test_si_lo_dicho_suena_se_pone_lo_dicho_y_no_lo_que_supuso_la_ia(ej):
    r = _poner(ej, "Fall Out Boy")
    assert ej.ejecutadas == ["lina musica poner Fallaboy"]
    assert r.startswith("código de salida: 0") and "tal cual, «Fallaboy», y no «Fall Out Boy»" in r


def test_sin_coincidencia_no_se_pone_lo_supuesto_hasta_investigarlo(ej):
    ej.respuestas = {"lina musica poner Fallaboy": SIN_COINCIDENCIA}
    r = _poner(ej, "Fall Out Boy")
    assert ej.ejecutadas == ["lina musica poner Fallaboy"]
    assert r.startswith("NO EJECUTADO «Fall Out Boy»") and "busca en la web qué es «Fallaboy»" in r and "Lo más parecido es «Frobni – Tanto»" in r
    assert "qué has entendido" in r
    r = _poner(ej, "Frobni")                                                       # sin haber buscado en la web: aún no
    assert r.startswith("NO EJECUTADO") and len(ej.ejecutadas) == 1
    ej.webs = 1                                                                    # ya lo ha investigado: se pone lo que averiguó
    assert _poner(ej, "Swan Frobni").startswith("código de salida: 0") and ej.ejecutadas[-1] == 'lina musica poner "Swan Frobni"'


def test_sin_poder_buscar_en_la_web_si_la_ia_lo_repite_igual_se_pone(ej):
    ej.respuestas = {"lina musica poner Fallaboy": SIN_COINCIDENCIA}
    _poner(ej, "Fall Out Boy")
    assert _poner(ej, "Fall Out Boy").startswith("NO EJECUTADO")
    assert _poner(ej, "Fall Out Boy").startswith("código de salida: 0") and ej.ejecutadas[-1] == 'lina musica poner "Fall Out Boy"'


@pytest.mark.parametrize("frase, que", [("Pon algo de rock", "rock"), ("Pon música relajante", "música relajante"),
                                        ("Pon Bohemian Rhapsody", "Queen Bohemian Rhapsody")])
def test_lo_generico_y_lo_que_solo_anade_suena_como_siempre(ej, frase, que):
    ej.pregunta_pura = frase
    assert _poner(ej, que).startswith("código de salida: 0") and ej.ejecutadas == [f'lina musica poner "{que}"']


def test_cada_peticion_empieza_de_cero(ej):
    ej.respuestas = {"lina musica poner Fallaboy": SIN_COINCIDENCIA}
    _poner(ej, "Fall Out Boy")
    ej.nueva_tarea()
    ej.pregunta_pura = "Pon Bohemian Rhapsody"
    assert ej.musica_sin_coincidencia is None and _poner(ej, "Bohemian Rhapsody").startswith("código de salida: 0")


def test_el_asistente_le_dice_al_ejecutor_cuantas_veces_ha_mirado_la_web():
    import inspect
    import sys
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    assert "self.ejecutor.web_consultada = lambda:" in inspect.getsource(A.Asistente.__init__)
