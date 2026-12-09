# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""Bloque 3 de «Lina menos pesada» (2026-12-10), lo que quedaba apuntado. (1) Si una orden no encuentra una ruta porque la IA supuso el nombre
(«~/.cache/Frobnicador» con la carpeta «frobnicador»), el resultado le dice qué hay de verdad con un nombre parecido: un hecho del sistema de archivos.
(2) La consulta de «¿qué dice la respuesta?» prueba el otro modelo si el primero no contesta (con Google saturado agotaba sus 4 s y no se insistía).
Con carpetas en tmp_path; sin red ni IA."""
from unittest.mock import MagicMock

from lina.nucleo import herramientas as H


def test_lo_que_hay_de_verdad_con_un_nombre_parecido(tmp_path):
    (tmp_path / ".cache/frobnicador").mkdir(parents=True)
    (tmp_path / ".cache/otra-cosa").mkdir()
    salida = (f"find: ‘{tmp_path}/.cache/Frobnicador’: No such file or directory\n"
              f"ls: no se puede acceder a '{tmp_path}/.cache/Frobnicadr': No existe el fichero o el directorio\n"
              f"cat: {tmp_path}/.cache/zarandaja/x.conf: No such file or directory")
    hallados = H.nombres_que_existen(salida, tmp_path)
    assert hallados == [(f"{tmp_path}/.cache/Frobnicador", f"{tmp_path}/.cache", ["frobnicador"]),
                        (f"{tmp_path}/.cache/Frobnicadr", f"{tmp_path}/.cache", ["frobnicador"])]
    assert H.nombres_que_existen("código 1: otra cosa", tmp_path) == []
    assert H.nombres_que_existen(f"ls: '{tmp_path}/.cache/frobnicador': No such file or directory", tmp_path) == []     # existe: no hay nada que decir


def test_va_en_el_resultado_que_ve_la_ia_con_la_carpeta_personal_como_virgulilla(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(H, "anotar", lambda *a: None)
    (tmp_path / ".cache/frobnicador").mkdir(parents=True)
    ej = H.Ejecutor(avisar=MagicMock(), confirmar=True)
    texto = ej._resultado(1, f"find: ‘{tmp_path}/.cache/Frobnicador’: No such file or directory", 0, "find ~/.cache/Frobnicador -name '*.tmp'")
    assert "[«~/.cache/Frobnicador» no existe; en ~/.cache hay: frobnicador. Usa el nombre que existe" in texto
    assert "no existe; en" not in ej._resultado(0, f"'{tmp_path}/.cache/Frobnicador': No such file or directory", 0, "x")      # salió bien: nada


def test_el_juicio_prueba_el_otro_modelo_si_el_primero_no_contesta(monkeypatch):
    from lina.nucleo import ia as IA
    vistos = {}
    monkeypatch.setattr(IA, "_mini_consulta_ia", lambda *a, **k: vistos.update(k) or None)
    assert IA.juicio_de_respuesta("clave", "Instálame Frobnicador", "No he podido.") is None
    assert not vistos.get("solo_primero") and vistos["timeout"] == IA.TIMEOUT_REVISOR          # sin llamadas en la petición: el mínimo


def test_el_tope_sigue_a_lo_que_tarda_google_ahora(monkeypatch):
    """Medido el 2026-12-10: con las llamadas tardando 7–10 s, la consulta con 4 s fijos no contestó ni una vez y no se insistió."""
    from lina.nucleo import ia as IA
    monkeypatch.setattr(IA, "_llamadas", [(1.2, "ok"), (7.4, "ok"), (4.0, "red")])
    assert IA.tope_segun_lo_que_tarda(4, 10) == 7.4                                # la última que respondió
    monkeypatch.setattr(IA, "_llamadas", [(30.0, "ok")])
    assert IA.tope_segun_lo_que_tarda(4, 10) == 10                                 # nunca más del máximo
    monkeypatch.setattr(IA, "_llamadas", [(0.8, "ok")])
    assert IA.tope_segun_lo_que_tarda(4, 10) == 4                                  # ni menos del mínimo


def test_con_varias_claves_no_se_alarga_sin_fin(monkeypatch):
    import sys
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    a = A.Asistente.__new__(A.Asistente)
    a._n_peticion = 1
    a._claves = lambda modo: ["gratis", "pago"]
    reloj, probadas = [0.0], []

    def juicio(clave, peticion, texto):
        probadas.append(clave)
        reloj[0] += 16                                                             # la primera agotó sus topes
        return None
    monkeypatch.setattr(A, "IA_JUICIO", juicio)
    monkeypatch.setattr(A.time, "monotonic", lambda: reloj[0])
    assert a._juicio("Instálame Frobnicador", "No he podido.") is None and probadas == ["gratis"]
    reloj[0], probadas[:] = 0.0, []
    a._n_peticion = 2
    monkeypatch.setattr(A, "IA_JUICIO", lambda clave, p, t: probadas.append(clave) or (None if clave == "gratis" else {"decision": "no_conseguido"}))
    assert a._juicio("Instálame Frobnicador", "No he podido.") == "no_conseguido" and probadas == ["gratis", "pago"]
