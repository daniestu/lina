# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""V6, primer bloque: el banco `lina probar-voz oye`. Las «voces» son tonos (cada frase, una frecuencia) y el «Whisper» reconoce esas frecuencias, así
que se prueba de verdad el camino del manos libres (su detector de frases, el pitido, la orden) sin Piper, sin Whisper, sin micrófono, sin `pactl` y
sin `systemctl` reales. El modo acústico para el servicio y lo deja como estaba también si falla, nunca toca ajustes ni el eco, y no guarda nada de lo
que oye el micrófono."""
import json
import os
import sys
from unittest.mock import MagicMock

import numpy as np
import pytest

from lina.nucleo import probar_oye as PO
from lina.voz import manos_libres as ML

F = PO.F
TONOS = {"oye": 440.0, "orden": 550.0, "trampa": 300.0, "tele": 200.0}


def tono(hz, segundos):
    t = np.arange(int(segundos * F)) / F
    return (0.5 * np.sin(2 * np.pi * hz * t)).astype(np.float32)


def decir_falso(texto, modelo, locutor=None, escala=1.0):
    """Piper simulado: «Oye …» es un tono, la orden otro, las trampas otro y la tele otro."""
    silencio = np.zeros(int(0.2 * F), dtype=np.float32)
    if texto.startswith("Oye "):
        cuerpo = tono(TONOS["oye"], 0.6 * escala)
    elif texto.rstrip(".").lower() in PO.ORDENES:
        cuerpo = tono(TONOS["orden"], 0.8 * escala)
    elif texto in PO.TRAMPAS:
        cuerpo = tono(TONOS["trampa"], 0.9)
    else:
        cuerpo = tono(TONOS["tele"], 1.5)
    return np.concatenate([silencio, cuerpo, silencio])


def suena(audio, hz):
    espectro = np.abs(np.fft.rfft(audio))
    f = np.fft.rfftfreq(len(audio), 1 / F)
    banda = espectro[(f > hz - 8) & (f < hz + 8)]
    return len(banda) and banda.max() > 0.25 * espectro.max()


def whisper_falso(audio):
    """«Whisper» simulado: dice lo que corresponde a cada tono que oye con claridad."""
    partes = []
    if suena(audio, TONOS["oye"]):
        partes.append("Oye Lina,")
    if suena(audio, TONOS["orden"]):
        partes.append("pon música")
    if suena(audio, TONOS["trampa"]):
        partes.append("Elena, ven un momento")
    return " ".join(partes)


@pytest.fixture
def cfg(tmp_path):
    ruta = tmp_path / "manos_libres.txt"
    ruta.write_text("nombre = lina\nactivo = no\n")                      # aunque lo tengas apagado, el banco mide (sin escribir nada)
    c = PO.config_de_medida(ML.Config(ruta=ruta))
    c.guardar = MagicMock(side_effect=AssertionError("el banco nunca escribe tus ajustes"))
    return c


@pytest.fixture
def banco(tmp_path, monkeypatch):
    monkeypatch.setattr(PO, "CARPETA", tmp_path / "cache")
    monkeypatch.setattr(PO, "RESULTADOS", tmp_path / "estado")
    monkeypatch.setattr(PO, "ORDENES", ("pon música",))
    monkeypatch.setattr(PO, "POR_CONDICION", 2)
    monkeypatch.setattr(PO, "NIVELES_DB", (20, 0))
    monkeypatch.setattr(PO, "NIVELES_TRAMPA_DB", (10,))
    return tmp_path


# ---------------------------------------------------------------- el audio
def test_mezclar_pone_el_fondo_a_la_altura_pedida():
    voz = tono(440, 1.0) * 0.1
    fondo = PO.ruido("rosa", 5)
    for db in (20, 5, 0, -5):
        m = PO.mezclar(voz, fondo, F, db)
        solo_fondo = m[F:2 * F] - voz
        assert 20 * np.log10(PO.rms(voz) / PO.rms(solo_fondo)) == pytest.approx(db, abs=0.2)
    limpio = PO.mezclar(voz, fondo, F, None)
    assert PO.rms(limpio[:F]) == 0 and np.allclose(limpio[F:2 * F], voz)


def test_el_ruido_es_rosa_o_marron_y_siempre_el_mismo():
    rosa, marron = PO.ruido("rosa", 4), PO.ruido("marron", 4)
    assert PO.rms(rosa) == pytest.approx(1.0, rel=1e-3) and np.array_equal(rosa, PO.ruido("rosa", 4))
    for x in (rosa, marron):
        e = np.abs(np.fft.rfft(x)) ** 2
        f = np.fft.rfftfreq(len(x), 1 / F)
        assert e[(f > 50) & (f < 200)].mean() > e[(f > 2000) & (f < 4000)].mean() * 10


def test_recortar_y_pasar_a_16k():
    x = np.concatenate([np.zeros(F), tono(440, 0.5), np.zeros(F)])
    assert len(PO.recortar(x)) / F == pytest.approx(0.5, abs=0.04)
    assert len(PO.a_16k(np.zeros(22050), 22050)) == F


# ---------------------------------------------------------------- el manos libres en modo medida
def test_una_frase_se_detecta_con_su_tiempo_y_su_orden(cfg):
    e = PO.ensayos("lina", [("voz", None)], decir_falso)[0]
    audio = PO.mezclar(e["audio"], np.zeros(int((2 + 16) * F) + len(e["audio"])), 2 * F, None)
    pitidos, ordenes = PO.pasar(audio, whisper_falso, cfg)
    activa = [t for f, t in pitidos if f == 1000]
    assert activa and PO.orden_entendida("pon música", ordenes)
    assert 0.5 < activa[0] - (2 + e["fin_nombre"]) < 3.5                   # el trozo se cierra tras 0,8 s de silencio (más la orden, si va pegada)


def test_con_un_fondo_que_no_calla_el_aviso_llega_tarde(cfg):
    """Lo que cuenta el mantenedor: con un fondo continuo el detector por volumen no cierra el trozo hasta los 15 s."""
    e = PO.ensayos("lina", [("voz", None)], decir_falso)[0]
    base = PO.ruido("rosa", 2 + 16 + len(e["audio"]) / F + 1) * 0.02
    pitidos, _ = PO.pasar(PO.mezclar(e["audio"], base, 2 * F, 10), whisper_falso, cfg)
    activa = [t for f, t in pitidos if f == 1000]
    assert activa and activa[0] - (2 + e["fin_nombre"]) > 10


def test_el_banco_no_escribe_ajustes_ni_toca_el_volumen(cfg):
    ml, a = PO.oyente(whisper_falso, cfg, lambda: 0.0, [])
    a._bajar_sonido = MagicMock(side_effect=AssertionError("no se toca el volumen"))
    ml.modo = "orden"
    ml._sonido_en_espera_de_orden()                                         # anulado: ni baja ni arranca temporizadores
    assert cfg.si("activo") and not cfg.recargar_si_cambio()


def test_orden_entendida_y_resumen():
    assert PO.orden_entendida("qué hora es", ["Que hora es"]) and not PO.orden_entendida("pon música", ["para la música"])
    r = PO.resumen([{"detectado": True, "latencia": x, "entendida": True} for x in (1.0, 2.0, 3.0)] + [{"detectado": False, "latencia": None, "entendida": False}])
    assert r == {"n": 4, "detectados": 3, "pc": 75.0, "mediana": 2.0, "p90": 3.0, "entendidas": 3}


def test_medir_digital_cuenta_aciertos_y_falsas(cfg, banco):
    voces = [("a", None), ("b", 1)]
    frases, tr = PO.ensayos("lina", voces, decir_falso), PO.trampas(voces, decir_falso)
    datos = PO.medir_digital(whisper_falso, cfg, frases, tr, {"ruido": PO.ruido("rosa", 30)}, minutos_trampa=0.5)
    assert set(datos["condiciones"]) == {"sin fondo", "ruido +20 dB", "ruido +0 dB"}
    assert datos["condiciones"]["sin fondo"]["detectados"] == 2 and datos["falsas"] == {"ruido +10 dB": (0, 0.5)}


def test_las_frases_son_las_mismas_cada_vez():
    voces = [("a", None), ("b", None), ("c", 0)]
    uno, dos = PO.ensayos("lina", voces, decir_falso), PO.ensayos("lina", voces, decir_falso)
    assert [(e["voz"], e["forma"], e["orden"]) for e in uno] == [(e["voz"], e["forma"], e["orden"]) for e in dos]
    assert {e["forma"] for e in PO.ensayos("lina", voces * 4, decir_falso)} == {"una_frase", "dos_tiempos"}


def test_las_frases_usan_tu_nombre():
    dichas = []
    PO.ensayos("marta", [("a", None)], lambda t, *x: dichas.append(t) or decir_falso("Oye x", None))
    assert "Oye Marta." in dichas


# ---------------------------------------------------------------- la orden, en digital
def test_principal_digital_guarda_solo_numeros(cfg, banco, monkeypatch):
    monkeypatch.setattr(PO, "config_de_medida", lambda c=None: cfg)
    monkeypatch.setattr(PO, "TRAMPAS_MIN", 0.5)
    monkeypatch.setattr(PO.shutil, "which", lambda x: None)               # sin ffmpeg: sin música, y se dice
    dicho = []
    r = PO.principal(["--etiqueta", "antes", "--musica", "/no/existe.mp3"], salida=dicho.append, cargar_whisper=lambda s: whisper_falso,
                     voces=[("a", None)], decir=decir_falso)
    assert r == 0 and any("mido sin ella" in d for d in dicho)
    guardados = sorted((banco / "estado").iterdir())
    assert [p.suffix for p in guardados] == [".json", ".txt"] and "digital-antes" in guardados[0].name
    datos = json.loads(guardados[0].read_text())
    assert set(datos) == {"modo", "detector", "etiqueta", "condiciones", "falsas"} and datos["detector"] == "volumen"
    assert "pesa más la medida acústica" in guardados[1].read_text()


def test_sin_voces_de_piper_no_mide(banco):
    dicho = []
    assert PO.principal([], salida=dicho.append, voces=[]) == 1 and "lina voz" in dicho[0]


# ---------------------------------------------------------------- el modo acústico: el servicio
class Sistema:
    """systemctl y pactl simulados. Apunta todo lo que se le pide."""

    def __init__(self, activo=True, para=True, arranca=True, suena=True):
        self.activo, self.para, self.arranca, self.suena, self.ordenes = activo, para, arranca, suena, []

    def ejecutar(self, orden, **k):
        self.ordenes.append(orden)
        r = MagicMock(returncode=0, stdout="", stderr="")
        if orden[:2] == ["systemctl", "--user"]:
            assert orden[2] in ("is-active", "stop", "start") and orden[-1] == "lina.service", orden
            if orden[2] == "is-active":
                r.returncode = 0 if self.activo else 3
            elif orden[2] == "stop":
                self.activo = not self.para
            elif orden[2] == "start":
                self.activo = self.arranca
                r.returncode = 0 if self.arranca else 1
        elif orden[0] in ("pw-play", "paplay"):
            pass
        else:
            raise AssertionError(f"orden no esperada: {orden}")
        return r

    def pactl(self, *args, **k):
        self.ordenes.append(["pactl", *args])
        if args == ("list", "short", "sinks"):
            return "1\taltavoces\tPipeWire\n2\tmonitor-hdmi\tPipeWire\n"
        if args == ("get-default-sink",):
            return "altavoces\n"
        if args == ("list", "sink-inputs"):
            return "Sink Input #7\n\tCorked: no\n\tMute: no\n" if self.suena else ""
        raise AssertionError(f"pactl no esperado: {args}")


@pytest.mark.parametrize("estaba", [True, False])
def test_el_servicio_queda_como_estaba(estaba):
    s = Sistema(activo=estaba)
    with PO.Servicio(s.ejecutar, lambda t: None):
        assert not s.activo
    assert s.activo is estaba
    assert (["systemctl", "--user", "stop", "lina.service"] in s.ordenes) is estaba


def test_si_falla_a_medias_el_servicio_vuelve_y_se_dice():
    s, dicho = Sistema(), []
    with pytest.raises(RuntimeError):
        with PO.Servicio(s.ejecutar, dicho.append):
            raise RuntimeError("falla a medias")
    assert s.activo and any("arrancado de nuevo" in d for d in dicho)
    s, dicho = Sistema(arranca=False), []
    with PO.Servicio(s.ejecutar, dicho.append):
        pass
    assert any("systemctl --user start lina.service" in d for d in dicho)   # si no vuelve, se dice cómo arrancarlo


def test_si_no_se_puede_parar_no_se_mide():
    s = Sistema(para=False)
    with pytest.raises(RuntimeError):
        with PO.Servicio(s.ejecutar, lambda t: None):
            raise AssertionError("no debía medir")
    assert ["systemctl", "--user", "start", "lina.service"] not in s.ordenes


class Micro:
    """Un micrófono simulado: no da audio (el modo acústico se prueba por su orden de pasos, no por lo que oye)."""

    def __init__(self, meter):
        self.meter = meter

    def __enter__(self):
        self.meter(np.zeros(PO.BLOQUE, dtype=np.float32))
        return self

    def __exit__(self, *e):
        return False


@pytest.fixture
def acustico(cfg, banco, monkeypatch):
    monkeypatch.setattr(PO, "config_de_medida", lambda c=None: cfg)
    monkeypatch.setattr(PO, "ESPERA_ACUSTICO_S", 0.0)
    monkeypatch.setattr(PO, "VOLUMENES_ACUSTICO", (1.0,))
    monkeypatch.setattr(PO, "TRAMPAS", PO.TRAMPAS[:2])
    monkeypatch.setattr(PO, "RUT", MagicMock(PID=banco / "no-hay.pid"))
    monkeypatch.setattr(PO, "lina_fuera_del_servicio", lambda activo, pid=None: False)
    return banco


def _acustico(s, argv=("--acustico", "--salida", "monitor-hdmi"), **k):
    dicho = []
    r = PO.principal(list(argv), salida=dicho.append, entrada=lambda t: "", cargar_whisper=lambda d: whisper_falso, ejecutar=s.ejecutar,
                     pactl=s.pactl, voces=[("a", None)], decir=decir_falso, abrir_micro=Micro, **k)
    return r, dicho


def test_acustico_para_mide_y_vuelve_a_arrancar(acustico):
    s = Sistema()
    r, dicho = _acustico(s)
    assert r == 0 and s.activo
    reproducidas = [o for o in s.ordenes if o[0] in ("pw-play", "paplay")]
    assert reproducidas and all("monitor-hdmi" in " ".join(o) for o in reproducidas)
    assert not [o for o in s.ordenes if o[0] == "pactl" and o[1] not in ("list", "get-default-sink")]     # nunca cambia nada del audio
    guardado = [p for p in (acustico / "estado").iterdir() if p.suffix == ".txt"][0]
    assert "acustico" in guardado.name and "Es la que más pesa para decidir" in guardado.read_text()


def test_acustico_no_guarda_nada_de_lo_que_oye(acustico):
    _acustico(Sistema())
    escritos = [p for p in acustico.rglob("*") if p.is_file()]
    assert all(p.suffix in (".wav", ".json", ".txt") for p in escritos)
    wavs = [p for p in escritos if p.suffix == ".wav"]
    assert wavs and all("cache" in p.parts for p in wavs)                  # solo las frases sintéticas que se reproducen
    datos = json.loads([p for p in escritos if p.suffix == ".json"][0].read_text())
    assert "texto" not in json.dumps(datos) and set(datos) == {"modo", "detector", "etiqueta", "condiciones", "falsas"}


def test_acustico_si_falla_a_medias_deja_el_servicio_y_lo_dice(acustico, monkeypatch):
    monkeypatch.setattr(PO, "medir_acustico", MagicMock(side_effect=OSError("el micrófono ha desaparecido")))
    s = Sistema()
    r, dicho = _acustico(s)
    assert r == 1 and s.activo and any("ha fallado" in d for d in dicho) and any("arrancado de nuevo" in d for d in dicho)
    assert not list((acustico / "estado").glob("*")) if (acustico / "estado").exists() else True


def test_acustico_interrumpido_tambien_vuelve(acustico, monkeypatch):
    monkeypatch.setattr(PO, "medir_acustico", MagicMock(side_effect=KeyboardInterrupt))
    s = Sistema()
    r, dicho = _acustico(s)
    assert r == 130 and s.activo


@pytest.mark.parametrize("argv, motivo", [(["--acustico", "--salida", "altavoces"], "predeterminada"), (["--acustico"], "--salida"),
                                          (["--acustico", "--salida", "no-existe"], "--salida")])
def test_acustico_sin_una_salida_valida_no_toca_nada(acustico, argv, motivo):
    s = Sistema()
    r, dicho = _acustico(s, argv)
    assert r == 2 and any(motivo in d for d in dicho)
    assert not [o for o in s.ordenes if o[0] == "systemctl"]


def test_acustico_con_lina_fuera_del_servicio_no_la_toca(acustico, monkeypatch):
    monkeypatch.setattr(PO, "lina_fuera_del_servicio", lambda activo, pid=None: True)
    s = Sistema(activo=False)
    r, dicho = _acustico(s)
    assert r == 2 and not [o for o in s.ordenes if o[:3] in (["systemctl", "--user", "stop"], ["systemctl", "--user", "start"])]


def test_lina_fuera_del_servicio_por_su_pid(tmp_path):
    pid = tmp_path / "lina.pid"
    pid.write_text(str(os.getpid()))
    assert PO.lina_fuera_del_servicio(False, pid) and not PO.lina_fuera_del_servicio(True, pid)
    pid.write_text("999999999")
    assert not PO.lina_fuera_del_servicio(False, pid)


def test_salidas_marca_la_predeterminada():
    s, dicho = Sistema(), []
    assert PO.principal(["salidas"], salida=dicho.append, pactl=s.pactl) == 0
    assert "* altavoces" in dicho and "  monitor-hdmi" in dicho


# ---------------------------------------------------------------- mide lo mismo que oye Lina
def test_las_opciones_de_whisper_son_las_del_manos_libres(monkeypatch):
    o = ML.opciones_whisper("marta", "vocabulario", 40)
    assert o["vad_filter"] is True and o["beam_size"] == 1 and o["initial_prompt"] == "Oye Marta. Escucha Marta. vocabulario"[:40]
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    a = A.Asistente.__new__(A.Asistente)
    a.manos_libres = MagicMock()
    a.manos_libres.cfg.nombre = "marta"
    a.cerrojo_whisper = MagicMock(__enter__=lambda s: None, __exit__=lambda *x: None)
    visto = {}
    a._whisper_texto = lambda audio, **op: visto.update(op) or "hola"
    monkeypatch.setattr(A, "prompt_whisper", lambda: "vocabulario")
    assert a.transcribir_activacion(np.zeros(10)) == "hola" and visto == ML.opciones_whisper("marta", "vocabulario", A.PROMPT_WHISPER_CARACTERES)
