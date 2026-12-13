# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""V6: la bajada del sonido al oír una voz, separada del corte de frases y más suave. Con su propio Silero (va con cualquier detector_voz); baja al
nivel provisional (bajada_provisional, que admite también el 20 % de siempre) y, al oír el nombre, al de siempre; solo con una voz cercana (bajada_voz
_minima, o el 40 % de la tuya); tras 0,25 s seguidos; y vuelve antes si a 1,2 s la voz no empezaba con el nombre, o si la voz acaba y no hay nombre en
1,5 s. Y en el modo en vivo, lo que transcribió Whisper, solo si se pide. Sin micrófono, sin Whisper, sin el modelo de verdad y sin tocar el volumen."""
import datetime
import json
from unittest.mock import MagicMock

import numpy as np
import pytest

from lina.nucleo import ajustes as AJ
from lina.nucleo import probar_oye as PO
from lina.nucleo import tiempos as TIE
from lina.voz import atenuador as ATE
from lina.voz import manos_libres as ML

F, B = ML.FRECUENCIA, ML.BLOQUE


def voz(seg, nivel=0.1):
    t = np.arange(int(seg * F)) / F
    return (nivel * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def musica(seg, nivel=0.1):
    t = np.arange(int(seg * F)) / F
    return (nivel * np.sin(2 * np.pi * 523 * t)).astype(np.float32)


class Detector:
    """Silero simulado: «voz» es el tono de 220 Hz (por bajo que suene), y la «música» (523 Hz) no lo es."""
    def reiniciar(self):
        pass

    def prob(self, bloque):
        if np.sqrt(np.mean(bloque ** 2)) < 0.002:
            return 0.02
        e = np.abs(np.fft.rfft(bloque))
        f = np.fft.rfftfreq(len(bloque), 1 / F)
        return 0.95 if e[(f > 150) & (f < 300)].sum() > e[(f > 450) & (f < 600)].sum() else 0.05


class Lina:
    estado = "esperando"
    interrumpiendo = False
    modo_privado = False

    def __init__(self, reloj):
        self.ordenes, self.volumen, self.reloj = [], [], reloj

    def atender_manos_libres(self, texto):
        self.ordenes.append(texto)

    def en_juego(self):
        return False

    def _bajar_sonido(self, dueno="", nivel=None):
        self.volumen.append(("baja", nivel, round(self.reloj(), 2)))

    def _subir_sonido(self, dueno=""):
        self.volumen.append(("sube", None, round(self.reloj(), 2)))


@pytest.fixture
def oyente(tmp_path, monkeypatch):
    monkeypatch.setattr(ML, "DetectorSilero", Detector)
    monkeypatch.setattr(ML, "leer_nivel", lambda archivo=None: None)

    def crear(transcribir, suena=True, **valores):
        ruta = tmp_path / "ml.txt"
        ruta.write_text("nombre = lina\nbajar_al_oir_voz = si\n" + "".join(f"{k} = {v}\n" for k, v in valores.items()))
        cfg = ML.Config(ruta=ruta)
        t = {"ahora": 0.0}
        a = Lina(lambda: t["ahora"])
        pitidos = []
        ml = ML.ManosLibres(a, transcribir, log=lambda m: None, pitido=lambda f: pitidos.append((f, t["ahora"])), reloj=lambda: t["ahora"], cfg=cfg,
                            pactl=lambda *x, **k: "")
        ml._suena_algo = lambda: suena
        ml._sonido_en_espera_de_orden = lambda: None

        def dar(audio):
            for i in range(0, len(audio) - B + 1, B):
                t["ahora"] += B / F
                ml.procesar_bloque(audio[i:i + B])
        return ml, a, pitidos, dar
    return crear


def acciones(a):
    return [(x, n) for x, n, _ in a.volumen]


# ---------------------------------------------------------------- los ajustes
def test_los_ajustes_de_la_bajada():
    esq = AJ.ESQUEMA["activacion"]
    assert esq["bajar_al_oir_voz"][0] is False                                    # apagada de fábrica (corregido el 2026-12-02 tras el uso real)
    assert esq["bajada_provisional"][0] == 35 and esq["bajada_provisional"][2] == (0, 100)
    assert ML.PREDETERMINADOS["bajar_al_oir_voz"] == "no" and ML.PREDETERMINADOS["bajada_provisional"] == "35"   # las dos tablas, iguales
    assert AJ.validar("activacion", "bajada_provisional", 20) == 20                # también el 20 % de siempre
    assert esq["bajada_voz_minima"][0] == 0.0
    for k in ("bajada_provisional", "bajada_voz_minima"):
        assert AJ.PLANAS[k] == ("activacion", k) and k in ML.PREDETERMINADOS


# ---------------------------------------------------------------- separada del corte de frases
@pytest.mark.parametrize("detector", ["volumen", "silero"])
def test_baja_con_cualquier_detector_de_frases(oyente, detector):
    ml, a, pitidos, dar = oyente(lambda x: "qué día hace hoy", detector_voz=detector)
    dar(np.concatenate([musica(1), musica(1.0) + voz(1.0), musica(3)]))
    assert ml.detector == detector and acciones(a)[:1] == [("baja", 35)] and ("sube", None) in acciones(a)


@pytest.mark.parametrize("nivel", [20, 35, 50])
def test_al_nivel_provisional_y_al_de_siempre_con_el_nombre(oyente, nivel):
    ml, a, pitidos, dar = oyente(lambda x: "Oye Lina", bajada_provisional=nivel)
    fondo = 0.005                                                                  # bajo el umbral del corte por volumen: el trozo se cierra al callar
    dar(np.concatenate([musica(1, fondo), musica(0.8, fondo) + voz(0.8), musica(1.5, fondo)]))
    assert acciones(a) == [("baja", nivel), ("baja", None)] and ml.modo == "orden"


# ---------------------------------------------------------------- solo con una voz cercana, y no por un golpe
def test_no_baja_con_una_voz_lejana(oyente, monkeypatch):
    monkeypatch.setattr(ML, "leer_nivel", lambda archivo=None: {"voz": 0.21, "ruido": 0.0076})
    ml, a, _, dar = oyente(lambda x: "qué día hace hoy")
    assert ml._umbral_bajada == pytest.approx(0.084)                              # el 40 % de tu voz
    dar(np.concatenate([musica(1), musica(1.0) + voz(1.0, nivel=0.05), musica(2)]))    # RMS 0,035: más baja que la tuya
    assert a.volumen == []
    dar(np.concatenate([musica(1.0) + voz(1.0, nivel=0.2), musica(2)]))                 # RMS 0,14: cercana
    assert acciones(a)[0] == ("baja", 35)


def test_la_voz_minima_se_puede_fijar(oyente):
    ml, a, _, dar = oyente(lambda x: "qué día hace hoy", bajada_voz_minima="0.2")
    assert ml._umbral_bajada == 0.2
    dar(np.concatenate([musica(1), musica(1.0) + voz(1.0, nivel=0.2), musica(2)]))
    assert a.volumen == []


def test_no_baja_por_un_ruido_corto(oyente):
    ml, a, _, dar = oyente(lambda x: "")
    dar(np.concatenate([musica(1), musica(0.15) + voz(0.15), musica(2)]))
    assert a.volumen == []


def test_baja_tras_un_cuarto_de_segundo(oyente):
    ml, a, _, dar = oyente(lambda x: "qué día hace hoy")
    dar(np.concatenate([musica(1), musica(1.0) + voz(1.0), musica(2)]))
    baja = a.volumen[0][2]
    assert 1.0 + 0.2 < baja < 1.0 + 0.4


# ---------------------------------------------------------------- vuelve antes si no era el nombre
def test_si_la_voz_no_empezaba_con_el_nombre_vuelve_sin_esperar_a_que_calles(oyente):
    vistos = []
    ml, a, _, dar = oyente(lambda x: vistos.append(len(x) / F) or "pues mañana iremos a ver a la abuela")
    dar(np.concatenate([musica(1), musica(4.0) + voz(4.0), musica(2)]))
    sube = [t for x, _, t in a.volumen if x == "sube"][0]
    assert 1.0 + 1.2 < sube < 1.0 + 2.0 < 1.0 + 4.0                               # antes de que acabara de hablar
    assert vistos[0] == pytest.approx(1.5, abs=0.06)                               # 1,2 s de voz y 0,3 s de antes
    assert [x for x, _, _ in a.volumen].count("baja") == 1                          # no vuelve a bajar con la misma voz


def test_si_empezaba_con_el_nombre_sigue_bajo(oyente):
    ml, a, _, dar = oyente(lambda x: "Oye Lina, pon música y luego otra cosa")
    dar(np.concatenate([musica(1), musica(3.0) + voz(3.0)]))
    assert [x for x, _, _ in a.volumen] == ["baja"]


def test_si_la_voz_acaba_y_no_hay_nombre_vuelve_aunque_el_trozo_siga_abierto(oyente):
    """Con el corte por volumen y una música que no calla, el trozo puede seguir abierto: el sonido no se queda bajo por eso."""
    ml, a, _, dar = oyente(lambda x: "", detector_voz="volumen")
    audio = musica(6)                                                              # no calla: el corte por volumen no cierra el trozo
    audio[F:F + int(0.8 * F)] += voz(0.8)
    dar(audio)
    sube = [t for x, _, t in a.volumen if x == "sube"]
    assert sube and 1.0 + 0.8 + 0.6 + 1.4 < sube[0] < 1.0 + 0.8 + 0.6 + 1.7


def test_sin_el_ajuste_no_carga_ni_mira_nada(oyente, monkeypatch):
    monkeypatch.setattr(ML, "DetectorSilero", MagicMock(side_effect=AssertionError("no hacía falta cargarlo")))
    ml, a, _, dar = oyente(lambda x: "qué día hace hoy", bajar_al_oir_voz="no")
    dar(np.concatenate([musica(1), musica(1.0) + voz(1.0), musica(2)]))
    assert a.volumen == []


# ---------------------------------------------------------------- el atenuador: del provisional al de siempre, sin subir entre medias
class Pactl:
    def __init__(self):
        self.vol = {"7": 60}
        self.ordenes = []

    def __call__(self, *args, **k):
        self.ordenes.append(args)
        if args[0] == "list":
            return "".join(f"Sink Input #{i}\n\tapplication.name = \"musica\"\n\tVolume: front-left: 1 / {v}% / 0 dB\n" for i, v in self.vol.items())
        if args[0] == "set-sink-input-volume":
            self.vol[args[1]] = int(args[2].rstrip("%"))
        return ""


def test_el_atenuador_baja_al_provisional_y_luego_mas(tmp_path, monkeypatch):
    p = Pactl()
    monkeypatch.setattr(ATE, "leer_programas", lambda texto, propios=False, **k: [{"id": i, "volumen": v, "app": "musica"} for i, v in p.vol.items()])
    at = ATE.Atenuador(nivel=20, ejecutar=p, archivo=tmp_path / "s.json", log=lambda m: None)
    at.bajar("manos libres", 50)
    assert p.vol["7"] == 30
    at.bajar("manos libres")                                                       # al de siempre: el 20 % de lo que tenía
    assert p.vol["7"] == 12
    at.bajar("manos libres", 50)                                                   # nunca lo sube
    assert p.vol["7"] == 12
    at.subir("manos libres")
    assert p.vol["7"] == 60


def test_si_tocas_tu_el_volumen_no_se_baja_mas(tmp_path, monkeypatch):
    p = Pactl()
    monkeypatch.setattr(ATE, "leer_programas", lambda texto, propios=False, **k: [{"id": i, "volumen": v, "app": "musica"} for i, v in p.vol.items()])
    at = ATE.Atenuador(nivel=20, ejecutar=p, archivo=tmp_path / "s.json", log=lambda m: None)
    at.bajar("manos libres", 50)
    p.vol["7"] = 45                                                               # lo has subido tú
    at.bajar("manos libres")
    assert p.vol["7"] == 45


def test_el_asistente_pasa_el_nivel_al_atenuador(monkeypatch):
    import sys
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    a = A.Asistente.__new__(A.Asistente)
    a.atenuador = MagicMock()
    a._bajar_sonido("manos libres", nivel=35)
    a.atenuador.bajar.assert_called_once_with("manos libres", 35)
    a._bajar_sonido("atajo")
    assert a.atenuador.bajar.call_args[0] == ("atajo", None)


# ---------------------------------------------------------------- el informe en vivo: bajadas y lo transcrito
def test_cuenta_las_bajadas_en_falso_y_antes_del_pitido():
    assert PO.bajadas_de([10.3], [11.5], [], 10.0, 14.0) == {"bajo": True, "antes_del_pitido": None, "en_falso": 1.2}
    assert PO.bajadas_de([10.3, 10.9], [], [(1000, 10.9)], 10.0, 14.0) == {"bajo": True, "antes_del_pitido": 0.6, "en_falso": None}
    assert PO.bajadas_de([], [], [], 10.0, 14.0)["bajo"] is False
    assert PO.bajadas_de([10.3], [], [], 10.0, 14.0)["en_falso"] == 3.7            # no volvió en la ventana: hasta el final


def test_el_informe_dice_las_bajadas_y_lo_transcrito_solo_si_se_guardo():
    filas = [{"forma": "una_frase", "orden": "pon música", "detectado": True, "latencia": 0.4, "entendida": False, "bajo": True,
              "antes_del_pitido": 0.9, "en_falso": None, "transcripcion": [{"texto": "Oye Lina, pon mú…", "dur": 2.1}], "oidas": ["pon mú"]}]
    trampas = {"la niña ya está dormida": {"activaciones": 1, "bajo": True, "antes_del_pitido": 0.5, "en_falso": None,
                                           "transcripcion": [{"texto": "La Lina ya está dormida.", "dur": 1.4}]},
               "la cena está lista": {"activaciones": 0, "bajo": True, "antes_del_pitido": None, "en_falso": 1.1, "transcripcion": []}}
    ajustes = {"detector_voz": "volumen", "bajar_al_oir_voz": "sí", "pista_temprana": "no", "bajada_provisional": 35, "volumen_al_escuchar": 20,
               "bajada_voz_minima": "automática: 0.084 (el 40 % de tu voz)"}
    txt = PO.informe_en_vivo({"frases": filas, "trampas": trampas}, "prueba", ajustes, "con tu música")
    assert "provisional al 35 %" in txt and "al oír el nombre, al 20 %" in txt
    assert "en falso (sin nombre), 1 veces" in txt and "con nombre, 1 veces" in txt
    assert "Whisper oyó: «La Lina ya está dormida.»" in txt and "«Oye Lina, pon mú…» (2.1 s)" in txt and "→ orden: «pon mú»" in txt
    sin = PO.informe_en_vivo({"frases": [{k: v for k, v in filas[0].items() if k not in ("transcripcion", "oidas")}], "trampas": {}}, "prueba", ajustes, "x")
    assert "Lo que transcribió Whisper" not in sin


# ---------------------------------------------------------------- lo transcrito, solo dentro de las ventanas del guion y solo si se pide
def test_medir_en_vivo_guarda_lo_transcrito_solo_si_se_pide_y_solo_en_las_ventanas(tmp_path, monkeypatch):
    import threading
    import time
    for k, v in dict(ANTES_DE_HABLAR_S=0.0, PAUSA_VIVO_S=0.6, COLA_VIVO_S=0.1, VENTANA_UNA_S=4.0).items():
        monkeypatch.setattr(PO, k, v)
    monkeypatch.setattr(ML.ManosLibres, "_suena_algo", lambda self: False)
    ruta = tmp_path / "ml.txt"
    ruta.write_text("nombre = lina\n")
    cfg = PO.config_de_medida(ML.Config(ruta=ruta))
    oidos = []

    def transcribir(audio):
        oidos.append(len(audio))
        return "Oye Lina, pon música"
    meter = {}

    class Micro:
        def __init__(self, m):
            meter["m"] = m

        def __enter__(self):
            return self

        def __exit__(self, *e):
            return False

    def hablar():
        for x in (voz(1.4, 0.3), np.zeros(int(1.2 * F), dtype=np.float32)):
            for i in range(0, len(x) - B + 1, B):
                meter["m"](x[i:i + B])
                time.sleep(B / F)

    def salida(t):
        if t.strip() == "Ahora.":
            threading.Thread(target=hablar, daemon=True).start()
    for guardar in (False, True):
        datos = PO.medir_en_vivo(transcribir, cfg, PO.frases_en_vivo("lina")[:1], [], salida=salida, abrir_micro=Micro, pitar=lambda f: None,
                                 atenuador=MagicMock(), medidor=lambda b: PO.rms(b) > 0.02, guardar_transcripcion=guardar)
        if guardar:
            assert datos["frases"][0]["transcripcion"][0]["texto"] == "Oye Lina, pon música" and datos["frases"][0]["oidas"] == ["pon música"]
            assert json.dumps(datos)                                                   # se puede guardar tal cual
        else:
            assert "transcripcion" not in datos["frases"][0]


# ---------------------------------------------------------------- lo de fábrica (apagada, al 35 % si se enciende): lo que ya tengas puesto no cambia
@pytest.mark.parametrize("texto, bajar, nivel", [
    ("[activacion]\nbajar_al_oir_voz = false\nbajada_provisional = 50\n", "no", "50"),     # lo tenías puesto: se queda
    ("[activacion]\nbajar_al_oir_voz = true\nbajada_provisional = 20\n", "si", "20"),
    ("[activacion]\nnombre = \"lina\"\n", "no", "35"),                                      # un config.toml sin esas líneas: lo de fábrica
])
def test_tu_config_toml_manda_sobre_lo_de_fabrica(tmp_path, texto, bajar, nivel):
    ruta = tmp_path / "config.toml"
    ruta.write_text(texto)
    cfg = ML.Config(ajustes=AJ.Ajustes(ruta, log=lambda m: None))
    assert cfg.si("bajar_al_oir_voz") is (bajar == "si") and cfg.valores["bajada_provisional"] == nivel
    assert ruta.read_text() == texto                                                       # leerlo no lo reescribe


def test_quien_instala_desde_cero_tiene_la_bajada_apagada_y_al_35_si_la_enciende(tmp_path):
    ruta, _ = AJ.migrar(carpeta=tmp_path, log=lambda m: None)
    texto = ruta.read_text()
    assert "\nbajar_al_oir_voz = false\n" in texto and "\nbajada_provisional = 35\n" in texto
    cfg = ML.Config(ajustes=AJ.Ajustes(ruta, log=lambda m: None))
    assert not cfg.si("bajar_al_oir_voz") and cfg.numero("bajada_provisional") == 35


# ---------------------------------------------------------------- tras una bajada en falso, una pausa (una conversación seguida no baja con cada frase)
class LinaQueApunta(Lina):
    def __init__(self, reloj):
        super().__init__(reloj)
        self.escuchas = []

    def _anotar_escucha(self, fin, **datos):
        self.escuchas.append((fin, datos))


@pytest.fixture
def conversando(tmp_path, monkeypatch):
    """Como `oyente`, pero el asistente apunta en escuchas lo que le llega (el registro de verdad lo prueba aparte)."""
    monkeypatch.setattr(ML, "DetectorSilero", Detector)
    monkeypatch.setattr(ML, "leer_nivel", lambda archivo=None: None)

    def crear(transcribir, **valores):
        ruta = tmp_path / "ml.txt"
        ruta.write_text("nombre = lina\nbajar_al_oir_voz = si\n" + "".join(f"{k} = {v}\n" for k, v in valores.items()))
        t = {"ahora": 0.0}
        a = LinaQueApunta(lambda: t["ahora"])
        ml = ML.ManosLibres(a, transcribir, log=lambda m: None, pitido=lambda f: None, reloj=lambda: t["ahora"], cfg=ML.Config(ruta=ruta),
                            pactl=lambda *x, **k: "")
        ml._suena_algo = lambda: True
        ml._sonido_en_espera_de_orden = lambda: None

        def dar(audio):
            for i in range(0, len(audio) - B + 1, B):
                t["ahora"] += B / F
                ml.procesar_bloque(audio[i:i + B])
        return ml, a, dar
    return crear


def frases_de_charla(n, voz_s=2.0, entre_s=1.5):
    """n frases seguidas, sin el nombre, con la tele de fondo: dos personas comentando un partido."""
    return np.concatenate([np.concatenate([musica(voz_s) + voz(voz_s), musica(entre_s)]) for _ in range(n)])


def test_en_una_conversacion_seguida_baja_solo_la_primera_vez(conversando):
    ml, a, dar = conversando(lambda x: "qué paradón")
    dar(musica(1))
    dar(frases_de_charla(30))                                               # ~105 s de charla, una frase cada 3,5 s
    assert [x for x, _ in acciones(a)] == ["baja", "sube"]                    # la primera; luego cada frase alarga la pausa y no vuelve a bajar
    falsas = [d for fin, d in a.escuchas if fin == "bajada_en_falso"]
    assert len(falsas) == 1 and 500 <= falsas[0]["bajada_ms"] <= 2000 and falsas[0]["pausa"] == ML.PAUSA_FALSA_S
    assert set(falsas[0]) == {"hora", "bajada_ms", "pausa"}                   # la hora y cuánto duró; nada de lo dicho


def test_si_siguen_las_bajadas_en_falso_la_pausa_se_dobla_hasta_el_tope(conversando):
    ml, a, dar = conversando(lambda x: "qué paradón")
    for _ in range(6):                                                       # un comentario poco después de acabar cada pausa: la charla sigue, espaciada
        dar(musica(max(0.0, ml._sin_bajar_hasta - ml.reloj()) + 0.5))
        dar(np.concatenate([musica(2) + voz(2), musica(2)]))
    assert [d["pausa"] for fin, d in a.escuchas if fin == "bajada_en_falso"] == [10.0, 20.0, 40.0, 60.0, 60.0, 60.0]


def test_tras_un_rato_sin_bajadas_en_falso_la_pausa_vuelve_a_10(conversando):
    ml, a, dar = conversando(lambda x: "qué paradón")
    dar(np.concatenate([musica(1), musica(2) + voz(2), musica(2)]))
    dar(musica(ML.PAUSA_FALSA_S + ML.PAUSA_FALSA_SEGUIDA_S + 2))             # la charla se acabó
    dar(np.concatenate([musica(2) + voz(2), musica(2)]))
    assert [d["pausa"] for fin, d in a.escuchas if fin == "bajada_en_falso"] == [10.0, 10.0]


def test_oye_lina_fuera_de_la_pausa_baja_como_hasta_ahora(conversando):
    oido = {"t": "qué paradón"}
    ml, a, dar = conversando(lambda x: oido["t"], detector_voz="silero")
    dar(np.concatenate([musica(1), musica(2) + voz(2), musica(2)]))          # una frase de la charla: baja en falso y pone la pausa
    dar(musica(ML.PAUSA_FALSA_S))                                             # pasa la pausa
    oido["t"] = "Oye Lina"
    n = len(a.volumen)
    dar(np.concatenate([musica(0.8) + voz(0.8), musica(1.5)]))
    assert acciones(a)[n:] == [("baja", 35), ("baja", None)]                  # al provisional y, con el nombre, del todo: como siempre
    assert ml.modo == "orden" and [fin for fin, _ in a.escuchas].count("bajada_en_falso") == 1


def test_oye_lina_dentro_de_la_pausa_te_oye_sin_bajar_antes_y_acaba_la_pausa(conversando):
    oido = {"t": "qué paradón"}
    ml, a, dar = conversando(lambda x: oido["t"], detector_voz="silero")
    dar(np.concatenate([musica(1), musica(2) + voz(2), musica(1)]))
    oido["t"] = "Oye Lina"
    n = len(a.volumen)
    dar(np.concatenate([musica(0.8) + voz(0.8), musica(1.5)]))                # dentro de los 10 s
    assert acciones(a)[n:] == [] and ml.modo == "orden"                       # te oye igual (como antes de V6), sin la bajada temprana
    assert ml._sin_bajar_hasta == 0.0 and ml._pausa_falsa == 0.0              # has llamado a Lina: la pausa se acaba


def test_una_orden_con_el_nombre_no_cuenta_como_bajada_en_falso(conversando):
    ml, a, dar = conversando(lambda x: "Oye Lina pon la radio", detector_voz="silero")
    dar(np.concatenate([musica(1), musica(2) + voz(2), musica(2)]))
    assert a.ordenes and ("sube", None) in acciones(a)
    assert not [fin for fin, _ in a.escuchas if fin == "bajada_en_falso"] and ml._sin_bajar_hasta == 0.0


def test_en_pausa_no_cuenta_como_bajada_en_falso(conversando):
    ml, a, dar = conversando(lambda x: "qué paradón")
    dar(np.concatenate([musica(1), musica(0.6) + voz(0.6)]))                  # baja...
    assert acciones(a) == [("baja", 35)]
    a.modo_privado = True                                                     # ...y pones el modo privado
    dar(musica(1))
    assert ("sube", None) in acciones(a) and not a.escuchas and ml._sin_bajar_hasta == 0.0


def test_el_banco_en_vivo_mide_cada_frase_como_la_primera():
    ml = ML.ManosLibres.__new__(ML.ManosLibres)
    ml._sin_bajar_hasta, ml._pausa_falsa, ml._ultima_falsa = 99.0, 40.0, 50.0
    ml.olvidar_pausa_falsa()
    assert (ml._sin_bajar_hasta, ml._pausa_falsa, ml._ultima_falsa) == (0.0, 0.0, None)
    fuente = (PO.__file__)
    assert "ml.olvidar_pausa_falsa()" in open(fuente, encoding="utf-8").read()


# ---------------------------------------------------------------- el registro de las bajadas en falso (escuchas.jsonl) y  lina tiempos escucha
def test_la_bajada_en_falso_se_apunta_solo_con_la_hora_y_la_duracion(tmp_path):
    hoy = datetime.date(2026, 12, 3)
    archivo = tmp_path / "escuchas.jsonl"
    for hora, ms, pausa in (("21:05", 960, 10), ("21:07", 480, 20), ("22:40", 1200, 60)):
        assert TIE.apuntar_escucha(TIE.registro_escucha("bajada_en_falso", hora=hora, bajada_ms=ms, pausa=pausa, hoy=hoy), archivo)
    TIE.apuntar_escucha(TIE.registro_escucha("bajada_en_falso", hora="21:05", bajada_ms=500, hoy=hoy) | {"texto": "qué paradón"}, archivo)
    lineas = [json.loads(x) for x in archivo.read_text().splitlines()]
    assert lineas[0] == {"dia": "2026-12-03", "fin": "bajada_en_falso", "hora": "21:05", "bajada_ms": 960, "pausa": 10.0}
    assert all("texto" not in x for x in lineas)                                 # lo que se dijo no entra nunca
    for mal in ({"hora": "21:05"}, {"hora": "9 de la noche", "bajada_ms": 1}, {"hora": "21:05:33", "bajada_ms": 1}):
        with pytest.raises(ValueError):
            TIE.registro_escucha("bajada_en_falso", hoy=hoy, **mal)
    with pytest.raises(ValueError):
        TIE.registro_escucha("silencio", hora="21:05", hoy=hoy)                  # las demás escuchas siguen sin hora
    otro = tmp_path / "otro.jsonl"
    TIE.apuntar_escucha({"dia": "2026-12-03", "fin": "silencio", "hora": "21:05", "bajada_ms": 3, "pausa": 10}, otro)
    assert json.loads(otro.read_text()) == {"dia": "2026-12-03", "fin": "silencio"}  # ni aunque se la pasen
    salida = []
    TIE.principal_escucha([], salida=salida.append, archivo=archivo, hoy=hoy)
    txt = "\n".join(salida)
    assert "Bajadas del sonido en falso (manos libres, la voz no era para Lina): 4 en 1 días" in txt and "0,7 s (mediana)" in txt
    assert "el día con más: 2026-12-03, 4" in txt and "(conversación larga): 1" in txt
    assert "Escuchas con el atajo, últimos 14 días: 0" in txt                    # no se cuentan como escuchas del atajo
