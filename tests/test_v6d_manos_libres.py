# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""V6, paso (d): cortar las frases del manos libres por voz humana (Silero) en vez de por volumen, bajar el sonido en cuanto se oye una voz (y subirlo
si no era para Lina) y la pista temprana (mirar el principio de una frase larga para pitar antes). Los tres con su ajuste, apagados de fábrica hasta
que la medida diga lo contrario. Sin micrófono, sin el modelo de verdad (un detector simulado o una sesión ONNX simulada) y sin Whisper."""
from unittest.mock import MagicMock

import numpy as np
import pytest

from lina.nucleo import ajustes as AJ
from lina.voz import manos_libres as ML

F, B = ML.FRECUENCIA, ML.BLOQUE


@pytest.fixture(autouse=True)
def silero_de_verdad_despues(monkeypatch):
    """Lo que las pruebas cambien de ML.DetectorSilero, y la altura de tu voz medida, vuelven a ser lo de siempre al acabar."""
    monkeypatch.setattr(ML, "DetectorSilero", ML.DetectorSilero)
    monkeypatch.setattr(ML, "leer_nivel", lambda archivo=None: None)


def voz(seg, nivel=0.1):
    t = np.arange(int(seg * F)) / F
    return (nivel * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def musica(seg, nivel=0.1):
    t = np.arange(int(seg * F)) / F
    return (nivel * np.sin(2 * np.pi * 523 * t)).astype(np.float32)


class Detector:
    """Silero simulado: «voz» es el tono de 220 Hz, y la «música» (523 Hz) no lo es, por fuerte que suene."""
    def __init__(self):
        self.reinicios = 0

    def reiniciar(self):
        self.reinicios += 1

    def prob(self, bloque):
        if np.sqrt(np.mean(bloque ** 2)) < 0.01:
            return 0.02
        e = np.abs(np.fft.rfft(bloque))
        f = np.fft.rfftfreq(len(bloque), 1 / F)
        return 0.95 if e[(f > 150) & (f < 300)].sum() > e[(f > 450) & (f < 600)].sum() else 0.05


def config(tmp_path, **valores):
    ruta = tmp_path / "ml.txt"
    ruta.write_text("nombre = lina\n" + "".join(f"{k} = {v}\n" for k, v in valores.items()))
    return ML.Config(ruta=ruta)


class Lina:
    estado = "esperando"
    interrumpiendo = False
    modo_privado = False

    def __init__(self):
        self.ordenes, self.volumen = [], []

    def atender_manos_libres(self, texto):
        self.ordenes.append(texto)

    def en_juego(self):
        return False

    def _bajar_sonido(self, dueno="", nivel=None):
        self.volumen.append("baja" if nivel is None else f"baja {nivel}")

    def _subir_sonido(self, dueno=""):
        self.volumen.append("sube")


def oyente(tmp_path, transcribir, suena=True, **valores):
    cfg = config(tmp_path, **valores)
    t = {"ahora": 0.0}
    pitidos = []
    a = Lina()
    ML.DetectorSilero = Detector                            # se deshace en la fixture (también el Silero de la bajada, que se carga al usarla)
    ml = ML.ManosLibres(a, transcribir, log=lambda m: None, pitido=lambda f: pitidos.append((f, t["ahora"])), reloj=lambda: t["ahora"], cfg=cfg,
                        pactl=lambda *x, **k: "")
    ml._suena_algo = lambda: suena
    ml._sonido_en_espera_de_orden = lambda: None            # sin temporizadores en las pruebas

    def dar(audio):
        for i in range(0, len(audio) - B + 1, B):
            t["ahora"] += B / F
            ml.procesar_bloque(audio[i:i + B])
    return ml, a, pitidos, dar


# ---------------------------------------------------------------- los ajustes
def test_los_tres_ajustes_y_sus_valores_de_fabrica():
    esq = AJ.ESQUEMA["activacion"]
    assert esq["detector_voz"][0] == "volumen" and esq["detector_voz"][2] == ("volumen", "silero")
    assert esq["bajar_al_oir_voz"][0] is False and esq["pista_temprana"][0] is False      # apagada: en una conversación seguida baja cada vez que alguien habla
    for k in ("detector_voz", "bajar_al_oir_voz", "pista_temprana"):
        assert AJ.PLANAS[k] == ("activacion", k) and k in ML.PREDETERMINADOS
    with pytest.raises(ValueError):
        AJ.validar("activacion", "detector_voz", "otro")


def test_de_fabrica_sigue_cortando_por_volumen(tmp_path):
    seg, nombre = ML.crear_segmentador(config(tmp_path))
    assert nombre == "volumen" and type(seg) is ML.Segmentador


def test_si_silero_no_carga_corta_por_volumen_y_lo_dice(tmp_path, monkeypatch):
    monkeypatch.setattr(ML, "DetectorSilero", MagicMock(side_effect=ImportError("sin onnxruntime")))
    dicho = []
    seg, nombre = ML.crear_segmentador(config(tmp_path, detector_voz="silero"), dicho.append)
    assert nombre == "volumen" and type(seg) is ML.Segmentador and "no puedo cargar Silero" in dicho[0]


# ---------------------------------------------------------------- el detector, bloque a bloque
def test_detector_silero_junta_los_bloques_y_guarda_su_estado():
    vistos = []

    class Sesion:
        def run(self, _, entradas):
            vistos.append((entradas["input"].shape, float(entradas["h"].sum())))
            return np.array([0.8], dtype=np.float32), entradas["h"] + 1, entradas["c"] + 1
    d = ML.DetectorSilero(Sesion())
    assert d.prob(np.zeros(480, dtype=np.float32)) == 0.0 and not vistos           # aún no hay 512 muestras
    assert d.prob(np.zeros(480, dtype=np.float32)) == pytest.approx(0.8)
    assert vistos == [((1, 576), 0.0)]                                               # 64 de contexto + 512
    d.prob(np.zeros(480 * 2, dtype=np.float32))
    assert [h for _, h in vistos] == [0.0, 128.0, 256.0]                             # el estado pasa de un tramo al siguiente
    d.reiniciar()
    assert d.h.sum() == 0 and len(d.pendiente) == 0


def test_con_musica_de_fondo_el_trozo_dura_lo_que_tu_frase():
    audio = np.concatenate([musica(3), musica(1.2) + voz(1.2), musica(4)])
    for seg, dura in ((ML.Segmentador(0.012), lambda d: d >= 7), (ML.SegmentadorVoz(Detector(), 0.012), lambda d: 1.2 <= d <= 2.3)):
        trozos = [r for i in range(0, len(audio) - B + 1, B) if (r := seg.alimentar(audio[i:i + B])) is not None]
        if not trozos:                                                               # el de volumen no cierra hasta que acaba el audio
            trozos = [seg.actual()]
        assert dura(len(trozos[0]) / F), (type(seg).__name__, len(trozos[0]) / F)


def test_el_segmentador_por_voz_respeta_el_tope_y_lo_corto():
    seg = ML.SegmentadorVoz(Detector(), 0.012, max_seg=2.0)
    largo = voz(5)
    trozos = [r for i in range(0, len(largo) - B + 1, B) if (r := seg.alimentar(largo[i:i + B])) is not None]
    assert trozos and len(trozos[0]) / F <= 2.05
    seg = ML.SegmentadorVoz(Detector(), 0.012)
    corto = np.concatenate([voz(0.1), np.zeros(F)])
    assert all(seg.alimentar(corto[i:i + B]) is None for i in range(0, len(corto) - B + 1, B))


# ---------------------------------------------------------------- la bajada temprana
def test_si_suena_algo_y_hablas_baja_y_vuelve_si_no_era_para_lina(tmp_path):
    ml, a, pitidos, dar = oyente(tmp_path, lambda x: "qué día hace hoy", detector_voz="silero", bajar_al_oir_voz="si")
    dar(np.concatenate([musica(1), musica(1.5) + voz(1.5), musica(2)]))
    assert a.volumen == ["baja 35", "sube"] and not pitidos                         # al 35 %, el de fábrica


def test_si_era_el_nombre_el_sonido_sigue_bajo_mientras_espera_la_orden(tmp_path):
    ml, a, pitidos, dar = oyente(tmp_path, lambda x: "Oye Lina", detector_voz="silero", bajar_al_oir_voz="si")
    dar(np.concatenate([musica(1), musica(0.8) + voz(0.8), musica(1.5)]))
    assert a.volumen == ["baja 35", "baja"] and ml.modo == "orden" and pitidos and ml._sonido_bajado   # del provisional al de siempre; lo subirá la espera


@pytest.mark.parametrize("valores, suena", [({"detector_voz": "silero", "bajar_al_oir_voz": "no"}, True),
                                            ({"detector_voz": "volumen", "bajar_al_oir_voz": "no"}, True),
                                            ({"detector_voz": "silero", "bajar_al_oir_voz": "si"}, False),
                                            ({"detector_voz": "volumen", "bajar_al_oir_voz": "si"}, False)])
def test_sin_el_ajuste_sin_silero_o_sin_nada_sonando_no_baja(tmp_path, valores, suena):
    ml, a, pitidos, dar = oyente(tmp_path, lambda x: "qué día hace hoy", suena=suena, **valores)
    dar(np.concatenate([musica(1), musica(1.5) + voz(1.5), musica(2)]))
    assert a.volumen == []


def test_de_fabrica_no_baja_al_oir_una_voz_y_quien_lo_encendio_lo_sigue_teniendo(tmp_path):
    ml, a, pitidos, dar = oyente(tmp_path, lambda x: "qué día hace hoy")                 # sin nada puesto: lo de fábrica
    dar(np.concatenate([musica(1), musica(1.5) + voz(1.5), musica(2)]))
    assert a.volumen == []                                                               # una conversación con la tele puesta no baja nada
    ml, a, pitidos, dar = oyente(tmp_path, lambda x: "qué día hace hoy", bajar_al_oir_voz="si")
    dar(np.concatenate([musica(1), musica(1.5) + voz(1.5), musica(2)]))
    assert a.volumen == ["baja 35", "sube"]                                              # encendida, al 35 % de fábrica


# ---------------------------------------------------------------- la pista temprana
def test_la_pista_temprana_pita_antes_de_que_acabes_y_solo_una_vez(tmp_path):
    vistos = []

    def transcribir(x):
        vistos.append(len(x) / F)
        return "Oye Lina, pon música y luego sube el volumen" if len(x) / F > 1.6 else "Oye Lina, pon"
    ml, a, pitidos, dar = oyente(tmp_path, transcribir, detector_voz="silero", pista_temprana="si")
    dar(np.concatenate([np.zeros(F, dtype=np.float32), voz(4), np.zeros(2 * F, dtype=np.float32)]))
    assert vistos[0] == pytest.approx(1.5, abs=0.01) and len([f for f, _ in pitidos if f == 1000]) == 1
    assert pitidos[0][1] < 1 + 4                                                     # antes de que acabara la frase
    assert a.ordenes == ["pon música y luego sube el volumen"]                        # la orden, del trozo entero


def test_sin_pista_temprana_pita_al_final(tmp_path):
    ml, a, pitidos, dar = oyente(tmp_path, lambda x: "Oye Lina, pon música", detector_voz="silero")
    dar(np.concatenate([np.zeros(F, dtype=np.float32), voz(4), np.zeros(2 * F, dtype=np.float32)]))
    assert len(pitidos) == 1 and pitidos[0][1] > 1 + 4


def test_la_pista_temprana_no_pita_si_el_principio_no_lleva_el_nombre(tmp_path):
    ml, a, pitidos, dar = oyente(tmp_path, lambda x: "pues mañana iremos a ver a la abuela", detector_voz="silero", pista_temprana="si")
    dar(np.concatenate([np.zeros(F, dtype=np.float32), voz(3), np.zeros(2 * F, dtype=np.float32)]))
    assert not pitidos and not a.ordenes


# ---------------------------------------------------------------- cambiar el ajuste en marcha
def test_cambiar_el_detector_en_marcha(tmp_path, monkeypatch):
    ml, a, pitidos, dar = oyente(tmp_path, lambda x: "")
    assert ml.detector == "volumen"
    monkeypatch.setattr(ML, "DetectorSilero", Detector)
    ml.cfg.valores["detector_voz"] = "silero"
    ml.cfg.recargar_si_cambio = lambda: True
    ml.t_config = -10
    ml.tic()
    assert ml.detector == "silero" and isinstance(ml.seg, ML.SegmentadorVoz)


def test_el_doctor_dice_que_detector_usa(monkeypatch):
    import importlib.util
    from pathlib import Path

    from lina.nucleo import doctor as D
    spec = importlib.util.spec_from_file_location("prueba_doctor", Path(__file__).with_name("test_doctor.py"))
    prueba_doctor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(prueba_doctor)

    class Sondas(prueba_doctor.Todo):                                                # el equipo simulado de las pruebas del doctor: nada real
        def __init__(self, det):
            self.det = det

        def detector_voz(self):
            return self.det
    for det, estado, texto in ((("volumen", True, ""), D.OK, "volumen"), (("silero", True, ""), D.OK, "silero"),
                               (("silero", False, "ImportError: x"), D.AVISO, "no se puede cargar")):
        res = [r for r in D.comprobar(Sondas(det)) if r[1] == "Manos libres: cómo corta tus frases"]
        assert res and res[0][0] == estado and texto in res[0][2]
