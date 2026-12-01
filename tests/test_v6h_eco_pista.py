# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""V6: la pista del manos libres ya no lleva tus frases de reinicio (con música, Whisper las repetía, también detrás del nombre, y eso se tomaba por
orden y borraba la conversación); sigue llevando el nombre, tu vocabulario y tus programas, y la del atajo no cambia. El banco en vivo añade tus frases
de reinicio al guion (sin atenderlas nunca), cuenta los trozos que son eco de la pista de antes y los reinicios que no pediste. Sin micrófono, sin
Whisper de verdad y sin tocar tu Lina."""
import re
import sys
import threading
import time
from unittest.mock import MagicMock

import numpy as np
import pytest

from lina.nucleo import comandos as C
from lina.nucleo import probar_oye as PO
from lina.voz import manos_libres as ML

F, B = PO.F, PO.BLOQUE
VOCAB = "MangoHud, GE-Proton, Ponme, navegador."
REINICIO = "Nueva conversación. Olvida lo anterior."
ANTIGUA = f"{VOCAB} {REINICIO}"


# ---------------------------------------------------------------- la pista
def test_la_pista_del_manos_libres_no_lleva_las_frases_de_reinicio():
    o = ML.opciones_whisper("lina", ANTIGUA, 500, reinicio=REINICIO)["initial_prompt"]
    assert o == f"Oye Lina. Escucha Lina. {VOCAB}"                                    # el nombre y el vocabulario siguen
    assert "Nueva conversación" not in o and "Olvida lo anterior" not in o
    assert ML.opciones_whisper("lina", ANTIGUA, 500)["initial_prompt"].endswith(REINICIO)   # sin decirle cuáles son, como antes


def test_se_quitan_esten_donde_esten_y_sin_frases_no_cambia_nada():
    assert ML.sin_frases(f"Nueva conversación. {VOCAB} Olvida lo anterior.", REINICIO) == VOCAB
    assert ML.sin_frases(VOCAB, "") == VOCAB and ML.sin_frases("", REINICIO) == ""
    assert ML.opciones_whisper("lina", REINICIO, 500, reinicio=REINICIO)["initial_prompt"] == "Oye Lina. Escucha Lina."


def test_con_tus_frases_de_verdad():
    from lina.nucleo import asistente as A
    pista = A.prompt_whisper()
    frases = C.frases_de_reinicio()
    assert frases and all(f[:1].upper() + f[1:] in pista for f in frases)             # la pista general las lleva (la del atajo)
    o = ML.opciones_whisper("lina", pista, A.PROMPT_WHISPER_CARACTERES, reinicio=C.prompt_reinicio())["initial_prompt"]
    assert not any(ML.normalizar(f) in ML.normalizar(o) for f in frases) and "navegador" in o


def _asistente(monkeypatch):
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    a = A.Asistente.__new__(A.Asistente)
    a.manos_libres = MagicMock()
    a.manos_libres.cfg.nombre = "lina"
    a.manos_libres.cfg.si = lambda clave: clave == "filtrar_alucinaciones"
    a.cerrojo_whisper = MagicMock(__enter__=lambda s: None, __exit__=lambda *x: None)
    monkeypatch.setattr(A, "prompt_whisper", lambda: ANTIGUA)
    monkeypatch.setattr(A.C, "prompt_reinicio", lambda: REINICIO)
    return A, a


def test_el_manos_libres_de_lina_usa_la_pista_sin_reinicio(monkeypatch):
    A, a = _asistente(monkeypatch)
    visto = {}
    a._whisper_segmentos = lambda audio, **op: visto.update(op) or [MagicMock(text="hola", no_speech_prob=0.1, avg_logprob=-0.3, compression_ratio=1.2)]
    a.transcribir_activacion(np.zeros(10))
    assert visto["initial_prompt"] == f"Oye Lina. Escucha Lina. {VOCAB}" and a.manos_libres.pista_en_uso == visto["initial_prompt"]


def test_la_pista_del_atajo_no_cambia(monkeypatch):
    A, a = _asistente(monkeypatch)
    visto = {}
    a._whisper_texto = lambda audio, **op: visto.update(op) or "hola"
    a._transcribir(np.zeros(10), time.time())
    assert visto["initial_prompt"] == ANTIGUA                                          # con tus frases de reinicio, como siempre


# ---------------------------------------------------------------- tu «nueva conversación» de verdad, en dos tiempos
class Lina:
    estado = "esperando"
    interrumpiendo = False
    modo_privado = False

    def __init__(self):
        self.ordenes = []

    def atender_manos_libres(self, texto):
        self.ordenes.append(texto)

    def en_juego(self):
        return False


@pytest.mark.parametrize("con_reinicio_en_la_pista, pasa", [(True, False), (False, True)])
def test_tu_frase_de_reinicio_tras_el_pitido_ya_no_se_toma_por_eco(tmp_path, con_reinicio_en_la_pista, pasa):
    """Con el filtro encendido, si la pista llevaba tus frases de reinicio, tu «nueva conversación» tras el pitido se descartaba por eco."""
    ruta = tmp_path / "ml.txt"
    ruta.write_text("nombre = lina\nfiltrar_alucinaciones = si\n")
    a = Lina()
    ml = ML.ManosLibres(a, lambda x: "Nueva conversación.", log=lambda m: None, pitido=lambda f: None, reloj=lambda: 100.0, cfg=ML.Config(ruta=ruta),
                        pactl=lambda *x, **k: "")
    ml.pista_en_uso = ML.opciones_whisper("lina", ANTIGUA, 500, reinicio="" if con_reinicio_en_la_pista else REINICIO)["initial_prompt"]
    ml._voz_real = lambda audio: 1.0                                                   # lo has dicho tú
    ml._sonido_en_espera_de_orden = lambda: None
    ml.modo, ml.limite_orden = "orden", 1e9
    ml.tratar_frase(np.zeros(F, dtype=np.float32))
    assert (a.ordenes == ["Nueva conversación"]) is pasa


# ---------------------------------------------------------------- el eco que cuenta el banco
@pytest.fixture
def cfg(tmp_path):
    ruta = tmp_path / "ml.txt"
    ruta.write_text("nombre = lina\ndetector_voz = volumen\npista_temprana = no\nfiltrar_alucinaciones = no\n")
    c = PO.config_de_medida(ML.Config(ruta=ruta))
    c.guardar = MagicMock(side_effect=AssertionError("el banco nunca escribe tus ajustes"))
    return c


@pytest.mark.parametrize("texto, eco", [("Olvida lo anterior.", True), ("Olvida.", True), ("Olvida lo anterior.  Olvida lo anterior.", True),
                                        ("Oye Lina. Nueva conversación.", True), ("Nueva conversación", True), ("navegador", True),
                                        ("Oye Lina.", False), ("Oye Lina, pon música.", False), ("Gracias.", False),
                                        ("Olvida la mesa, por favor.", False), ("Oye Lina, abre el navegador.", False), ("", False)])
def test_el_banco_cuenta_como_eco_lo_que_solo_repite_la_pista(cfg, texto, eco):
    assert PO.eco_de_pista(texto, ANTIGUA, cfg) is eco


def test_sin_pista_no_hay_eco(cfg):
    assert not PO.eco_de_pista("Olvida lo anterior.", "", cfg)


# ---------------------------------------------------------------- el guion
def test_el_guion_lleva_tus_frases_de_reinicio_detras_de_las_de_siempre():
    antes = PO.frases_en_vivo("lina")
    ahora = PO.frases_en_vivo("lina", ["nueva conversación", "olvida lo anterior"])
    assert len(antes) == 20 and ahora[:20] == antes                                    # las veinte de siempre, iguales y en el mismo orden
    extra = ahora[20:]
    assert [(f["forma"], f["orden"]) for f in extra] == [("una_frase", "nueva conversación"), ("dos_tiempos", "nueva conversación"),
                                                          ("una_frase", "olvida lo anterior"), ("dos_tiempos", "olvida lo anterior")]
    assert all(f["reinicio"] for f in extra) and extra[0]["dicho"] == "Oye Lina, nueva conversación"
    assert not any(f.get("reinicio") for f in antes)


# ---------------------------------------------------------------- de principio a fin: tus órdenes de reinicio no se atienden
def tono(hz, seg, nivel=0.3):
    t = np.arange(int(seg * F)) / F
    return (nivel * np.sin(2 * np.pi * hz * t)).astype(np.float32)


def suena(audio, hz):
    e = np.abs(np.fft.rfft(audio))
    f = np.fft.rfftfreq(len(audio), 1 / F)
    banda = e[(f > hz - 8) & (f < hz + 8)]
    return len(banda) and banda.max() > 0.25 * e.max()


class Persona:
    """Dice por el micrófono simulado la frase que toca: el nombre (440 Hz) y la orden (550 Hz); en la trampa, otro tono (300 Hz). El «Whisper» falso
    pone en la orden lo que el banco le pidió decir."""

    def __init__(self):
        self.meter, self.toca, self.orden = None, None, ""

    def abrir_micro(self, meter):
        self.meter = meter
        persona = self

        class Micro:
            def __enter__(self):
                return self

            def __exit__(self, *e):
                persona.meter = None
                return False
        return Micro()

    def whisper(self, audio):
        partes = []
        if suena(audio, 440):
            partes.append("Oye Lina,")
        if suena(audio, 550):
            partes.append(self.orden)
        if suena(audio, 300):
            partes.append("Olvida lo anterior.")                                   # en la trampa, Whisper repite su pista
        return " ".join(partes)

    def decir(self, audio):
        for i in range(0, len(audio) - B + 1, B):
            if self.meter:
                self.meter(audio[i:i + B])
            time.sleep(B / F)

    def salida(self, texto):
        if "Frase " in texto:
            self.toca = "trampa" if "trampa" in texto else ("dos" if "dos tiempos" in texto else "una")
            dicho = re.search(r"«(.*)»", texto).group(1)
            self.orden = dicho.split("…  ")[-1] if "…" in dicho else dicho.split(", ", 1)[-1]
        if texto.strip() == "Ahora.":
            threading.Thread(target=self.hablar, daemon=True).start()

    def hablar(self):
        silencio = np.zeros(int(1.2 * F), dtype=np.float32)
        if self.toca == "una":
            self.decir(np.concatenate([tono(440, 0.6), tono(550, 0.8), silencio]))
        elif self.toca == "dos":
            self.decir(np.concatenate([tono(440, 0.6), silencio]))
            time.sleep(0.6)
            self.decir(np.concatenate([tono(550, 0.8), silencio]))
        else:
            self.decir(np.concatenate([tono(300, 0.9), silencio]))


@pytest.fixture
def rapido(monkeypatch):
    monkeypatch.setattr(PO, "EN_VIVO_UNA", ("pon música",))
    monkeypatch.setattr(PO, "EN_VIVO_DOS", ("pon música",))
    monkeypatch.setattr(PO, "ANTES_DE_HABLAR_S", 0.0)
    monkeypatch.setattr(PO, "PAUSA_VIVO_S", 0.5)
    monkeypatch.setattr(PO, "COLA_VIVO_S", 0.1)
    monkeypatch.setattr(PO, "VENTANA_UNA_S", 5.0)
    monkeypatch.setattr(PO, "VENTANA_DOS_S", 7.0)
    monkeypatch.setattr(ML.ManosLibres, "_suena_algo", lambda self: False)
    monkeypatch.setattr(ML, "pc_suena", lambda *a, **k: False)


def test_en_el_banco_tus_ordenes_de_reinicio_se_apuntan_y_nunca_se_atienden(cfg, rapido, monkeypatch):
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    for metodo in ("atender_manos_libres", "_atender", "quiere_reiniciar", "guardar_en_historial"):    # ningún camino llega a una Lina de verdad
        monkeypatch.setattr(A.Asistente, metodo, MagicMock(side_effect=AssertionError("el banco no atiende órdenes")))
    vistos = []

    def es_reinicio(texto):
        vistos.append(texto)
        return C.quiere_reiniciar(texto)                                              # el mismo código que usa Lina, que solo mira el texto
    p = Persona()
    frases = PO.frases_en_vivo("lina", C.frases_de_reinicio())
    datos = PO.medir_en_vivo(p.whisper, cfg, frases, ["esa lima no corta nada"], salida=p.salida, abrir_micro=p.abrir_micro, pitar=lambda f: None,
                             atenuador=MagicMock(), medidor=lambda b: PO.rms(b) > 0.02, pista_antigua=ANTIGUA, es_reinicio=es_reinicio,
                             guardar_transcripcion=True)
    normales = [f for f in datos["frases"] if not f.get("reinicio")]
    reinicio = [f for f in datos["frases"] if f.get("reinicio")]
    assert len(normales) == 2 and all(f["entendida"] for f in normales), datos["frases"]
    assert len(reinicio) == 4 and all(f["detectado"] and f["entendida"] for f in reinicio), reinicio
    assert all(len(f["oidas"]) == 1 and C.quiere_reiniciar(f["oidas"][0]) for f in reinicio)   # apuntadas, no atendidas
    assert all(f["reinicio_sin_pedirlo"] == 0 for f in datos["frases"]) and vistos
    assert datos["trampas"]["esa lima no corta nada"]["ecos"] == 1                     # «Olvida lo anterior.», que nadie dijo
    assert all(f["ecos"] == 0 for f in normales) and not any("ecos" in f for f in reinicio)   # al decirlo tú, no es eco


def test_un_reinicio_que_no_pediste_se_cuenta(cfg, rapido):
    p = Persona()
    frases = PO.frases_en_vivo("lina")
    p_whisper = p.whisper
    p.whisper = lambda audio: "Oye Lina. Nueva conversación." if suena(audio, 550) else p_whisper(audio)   # Whisper cambia tu orden por su pista
    datos = PO.medir_en_vivo(lambda a: p.whisper(a), cfg, frases, [], salida=p.salida, abrir_micro=p.abrir_micro, pitar=lambda f: None,
                             atenuador=MagicMock(), medidor=lambda b: PO.rms(b) > 0.02, pista_antigua=ANTIGUA)
    una = datos["frases"][0]
    assert not una["entendida"] and una["reinicio_sin_pedirlo"] == 1 and una["ecos"] >= 1


# ---------------------------------------------------------------- el informe
def _fila(forma, orden, entendida, **k):
    return {"forma": forma, "orden": orden, "detectado": True, "latencia": 0.8, "entendida": entendida, **k}


def test_el_informe_cuenta_aparte_tus_frases_de_reinicio_los_ecos_y_los_reinicios_que_no_pediste():
    filas = ([_fila("una_frase", "pon música", True, ecos=1, reinicio_sin_pedirlo=1), _fila("dos_tiempos", "pon música", False, ecos=0,
                                                                                         reinicio_sin_pedirlo=0)]
             + [_fila("una_frase", "nueva conversación", True, reinicio=True, ecos=0, reinicio_sin_pedirlo=0),
                _fila("dos_tiempos", "nueva conversación", False, reinicio=True, ecos=0, reinicio_sin_pedirlo=0)])
    datos = {"frases": filas, "trampas": {"esa lima no corta nada": {"activaciones": 0, "ecos": 2, "reinicio_sin_pedirlo": 0}},
             "mudas": [{"pitido": True, "fantasma": [], "ecos": 1, "reinicio_sin_pedirlo": 0}]}
    ajustes = {"detector_voz": "volumen", "bajar_al_oir_voz": "sí", "pista_temprana": "no"}
    txt = PO.informe_en_vivo(datos, "prueba", ajustes, "con tu música")
    assert "De un tirón: 1 de 1" in txt and "En dos tiempos: 1 de 1" in txt and "En total: 2 de 2" in txt    # las de reinicio, aparte
    assert ("Tus frases de reinicio: nombre 2 de 2 · reinicio entendido 1 de 2 (de un tirón 1 de 1, en dos tiempos 0 de 1) · las demás órdenes del "
            "guion: 1 de 2") in txt
    assert "Eco de la pista de antes (tus frases de reinicio o tu vocabulario repetidos por Whisper): 4 trozos" in txt
    assert "Reinicios que no pediste (habrían borrado tu conversación): 1" in txt


def test_un_informe_de_antes_sale_igual():
    filas = [_fila("una_frase", "pon música", True), _fila("dos_tiempos", "pon música", True)]
    txt = PO.informe_en_vivo({"frases": filas, "trampas": {}, "mudas": []}, "antes", {"detector_voz": "volumen", "bajar_al_oir_voz": "no",
                                                                                      "pista_temprana": "no"}, "sin música")
    assert "reinicio" not in txt.lower() and "Eco de la pista" not in txt
