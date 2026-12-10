# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""P8 («Lina menos pesada», 2026-12-10): lo que Whisper oye torcido. Caso real: «Swan Fyahbwoy» oído «Fallaboy», «Fallagoy» o «Fallagoi». Medido el
2026-12-10 (solo listando, sin sonido): YouTube da Fyahbwoy para «Fallaboy» y «Swan Fallaboy», pero P3 los rechaza por las letras (0 y 0,5), y para
«Fallagoy» y «Swan Fallagoy» no da nada. (1) Lo que P3 rechaza no se tira: una consulta corta a la IA, con lo que dijiste, los candidatos y tu
vocabulario, decide si alguno es lo mismo mal oído; si sí, suena y se dice «He entendido …». (2) Tu vocabulario: lo que añades tú (vocabulario.txt,
también con  lina vocabulario añadir) y lo que ha sonado bien (lo apunta el código; no en modo privado ni en una medida; no entra en la pista de
Whisper). Nombres inventados; sin red, sin IA y sin música."""
import json
from unittest.mock import MagicMock

import pytest

from lina.nucleo import herramientas as H
from lina.nucleo import vocabulario as VOC


SIN_COINCIDENCIA = ("código de salida: 3 (1 s)\n\nNo encuentro «Zarandoy» en YouTube. No suena nada. Lo más parecido es «ZARANDWOY – TANTO» (ZARANDWOY "
                    "OFICIAL); pregúntale si es eso o cómo se llama.\n[candidato] ZARANDWOY – TANTO · ZARANDWOY OFICIAL · https://www.youtube.com/watch?v=aaa\n"
                    "[candidato] Otra cosa · ? · https://www.youtube.com/watch?v=bbb")


@pytest.fixture
def ej(monkeypatch, tmp_path):
    monkeypatch.setattr(H, "anotar", lambda *a: None)
    monkeypatch.setattr(VOC, "ARCHIVO_SONADOS", tmp_path / "sonada.json")
    monkeypatch.setattr(VOC, "manuales", lambda archivo=None: ["Swan Zarandwoy", "Frobnicador"])
    e = H.Ejecutor(avisar=MagicMock(), confirmar=True)
    e.nueva_tarea()
    e.pregunta_pura, e.hechas, e.vistos = "Pon una canción de Zarandoy", [], []

    def falsa(args):
        e.hechas.append(args["comando"])
        return SIN_COINCIDENCIA if "Zarandoy" in args["comando"] else "código de salida: 0 (2 s)\n\nSonando."
    monkeypatch.setattr(e, "_herramienta", falsa)
    return e


def test_un_candidato_rechazado_por_las_letras_suena_si_la_ia_dice_que_es_lo_mismo_mal_oido(ej):
    ej.elegir_parecido = lambda frase, candidatos, nombres: ej.vistos.append((frase, candidatos, nombres)) or ("c1", "Swan Zarandwoy")
    r = str(ej.herramienta({"comando": 'lina musica poner "Zarandoy"', "motivo": "m"}))
    assert r.startswith("código de salida: 0") and "He entendido Swan Zarandwoy" in r
    assert ej.hechas[-1] == "lina musica poner 'https://www.youtube.com/watch?v=aaa'"
    frase, candidatos, nombres = ej.vistos[0]
    assert frase == "Pon una canción de Zarandoy" and candidatos == [("ZARANDWOY – TANTO", "ZARANDWOY OFICIAL"), ("Otra cosa", "")]
    assert nombres[:2] == ["Swan Zarandwoy", "Frobnicador"]
    assert VOC.sonados() == ["Swan Zarandwoy"]                                  # lo que sonó queda en el vocabulario de lo que ha sonado


def test_sin_candidatos_vale_un_nombre_de_tu_vocabulario(ej):
    ej.elegir_parecido = lambda frase, candidatos, nombres: ("n1", "")
    r = str(ej.herramienta({"comando": 'lina musica poner "Zarandoy"', "motivo": "m"}))
    assert ej.hechas[-1] == "lina musica poner 'Swan Zarandwoy'" and "He entendido Swan Zarandwoy" in r


@pytest.mark.parametrize("respuesta", [None, ("c9", "x")])
def test_si_la_ia_dice_que_ninguno_o_no_contesta_no_suena_nada(ej, respuesta):
    ej.elegir_parecido = lambda frase, candidatos, nombres: respuesta
    r = str(ej.herramienta({"comando": 'lina musica poner "Zarandoy"', "motivo": "m"}))
    assert r.startswith("código de salida: 3") and ej.hechas == ['lina musica poner "Zarandoy"']


def test_una_sola_consulta_por_peticion(ej):
    llamadas = []
    ej.elegir_parecido = lambda *a: llamadas.append(a) or None
    ej.herramienta({"comando": 'lina musica poner "Zarandoy"', "motivo": "m"})
    ej.herramienta({"comando": 'lina musica poner "Zarandoy Uno"', "motivo": "m"})
    assert len(llamadas) == 1


def test_lo_que_suena_se_apunta_y_un_enlace_privado_o_una_medida_no(tmp_path, monkeypatch):
    from lina.nucleo import ia as IA
    from lina.nucleo import registro
    archivo = tmp_path / "s.json"
    assert VOC.apuntar_sonado("Frobnicador", archivo) and VOC.apuntar_sonado("Zarandaja", archivo) and VOC.apuntar_sonado("frobnicador", archivo)
    assert VOC.sonados(archivo) == ["frobnicador", "Zarandaja"]                 # lo último primero, sin repetir
    assert not VOC.apuntar_sonado("https://www.youtube.com/watch?v=x", archivo)
    monkeypatch.setattr(registro, "PRIVADO", True)
    assert not VOC.apuntar_sonado("Otra", archivo)
    monkeypatch.setattr(registro, "PRIVADO", False)
    monkeypatch.setattr(IA, "en_medida", lambda: True)
    assert not VOC.apuntar_sonado("Otra", archivo) and json.loads(archivo.read_text()) == ["frobnicador", "Zarandaja"]


def test_lina_vocabulario_anade_y_quita_a_mano(tmp_path):
    vocab, sonada, salida = tmp_path / "vocabulario.txt", tmp_path / "s.json", []
    vocab.write_text("# comentario\nFrobnicador\n", encoding="utf-8")
    VOC.apuntar_sonado("Zarandaja", sonada)
    assert VOC.principal(["añadir", "Swan", "Zarandwoy"], salida.append, vocab, sonada) == 0
    assert VOC.manuales(vocab) == ["Frobnicador", "Swan Zarandwoy"] and "lina probar-voz oye" in salida[-1]
    assert VOC.principal(["añadir", "swan zarandwoy"], salida.append, vocab, sonada) == 0 and VOC.manuales(vocab) == ["Frobnicador", "Swan Zarandwoy"]
    assert VOC.principal(["quitar", "Zarandaja"], salida.append, vocab, sonada) == 0 and VOC.sonados(sonada) == []
    assert VOC.principal([], salida.append, vocab, sonada) == 0 and "Swan Zarandwoy" in salida[-2]
    assert VOC.principal(["borrar", "x"], salida.append, vocab, sonada) == 2


def test_lo_que_ha_sonado_no_entra_en_la_pista_de_whisper():
    import inspect
    import sys
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    assert "sonados" not in inspect.getsource(A.prompt_whisper) and "musica_sonada" not in inspect.getsource(A.prompt_whisper)


def test_poner_ensena_los_candidatos_que_rechaza(monkeypatch):
    from lina.nucleo import reproductor as REP
    monkeypatch.setattr(REP.shutil, "which", lambda p: "/usr/bin/" + p)
    monkeypatch.setattr(REP, "enviar_mpv", lambda *a, **k: False)
    monkeypatch.setattr(REP, "candidatos_youtube", lambda y, c: [{"titulo": "KFROB – TANTO", "canal": "", "url": "https://www.youtube.com/watch?v=aaa"}])
    monkeypatch.setattr(REP, "_sonar", MagicMock(side_effect=AssertionError("no debe sonar nada")))
    monkeypatch.setattr(REP, "abrir_en_navegador", MagicMock(side_effect=AssertionError("no debe abrir nada")))
    salida = []
    assert REP.poner("Zarandoy", ruta="/tmp/no-hay", salida=salida.append) == 3
    assert "[candidato] KFROB – TANTO · ? · https://www.youtube.com/watch?v=aaa" in salida


def test_la_consulta_ve_tus_palabras_los_candidatos_y_los_nombres(monkeypatch):
    from lina.nucleo import ia as IA
    vistos = {}

    def consulta(clave, prompt, esquema, contenido, etiqueta, validar, **k):
        vistos.update(prompt=prompt, contenido=contenido, esquema=esquema)
        return {"decision": "c1", "nombre": "Swan Zarandwoy"}, "m"
    monkeypatch.setattr(IA, "_mini_consulta_json", consulta)
    assert IA.elegir_lo_mas_parecido_ia("k", "Pon Zarandoy", [("ZARANDWOY – TANTO", "ZARANDWOY OFICIAL")], ["Frobnicador"]) == ("c1", "Swan Zarandwoy")
    assert "c1: ZARANDWOY – TANTO (ZARANDWOY OFICIAL)" in vistos["contenido"] and "n1: Frobnicador" in vistos["contenido"]
    assert vistos["esquema"]["properties"]["decision"]["enum"] == ["c1", "n1", "ninguno"] and "Ante la duda, ninguno" in vistos["prompt"]
    assert IA.elegir_lo_mas_parecido_ia("k", "Pon Zarandoy", [], []) is None
