# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""V6, primer bloque: el banco `lina probar-voz oye`. Las «voces» son tonos (cada frase, una frecuencia) y el «Whisper» reconoce esas frecuencias, así
que se prueba de verdad el camino del manos libres (su detector de frases, el pitido, la orden) sin Piper, sin Whisper, sin micrófono, sin `pactl` y
sin `systemctl` reales. Lo corregido tras la primera medida: la voz a la altura que da `lina manos-libres nivel` (p90) sobre el ruido de la sala, una
voz que sintetiza mal se descarta, en dos tiempos la orden se dice después del pitido, con fondo la frase cae en un momento al azar, y el detalle de
qué se transcribió (solo del audio sintético) para saber por qué falla cada frase y qué trampa activó. El modo acústico para el servicio y lo deja
como estaba también si falla, nunca toca ajustes ni el eco, y no guarda nada de lo que oye el micrófono."""
import json
import os
import sys
from unittest.mock import MagicMock

import numpy as np
import pytest

from lina.nucleo import probar_oye as PO
from lina.voz import manos_libres as ML

F = PO.F
TONOS = {"oye": 440.0, "orden": 550.0, "trampa": 300.0, "linea": 330.0, "tele": 200.0}


def tono(hz, segundos):
    t = np.arange(int(segundos * F)) / F
    return (0.5 * np.sin(2 * np.pi * hz * t)).astype(np.float32)


def decir_falso(texto, modelo, locutor=None, escala=1.0):
    """Piper simulado: «Oye …» es un tono, la orden otro, las trampas otro («línea», uno propio) y la tele otro. La voz «mala» balbucea."""
    silencio = np.zeros(int(0.2 * F), dtype=np.float32)
    if modelo == "mala":
        cuerpo = tono(TONOS["oye"], 4.0)
    elif modelo == "sorda" and texto.startswith("Oye "):
        cuerpo = tono(TONOS["tele"], 0.6)                                     # el nombre le sale tan mal que Whisper no oye nada
    elif texto.startswith("Oye "):
        cuerpo = tono(TONOS["oye"], 0.6 * escala)
    elif texto.rstrip(".").lower() in PO.ORDENES:
        cuerpo = tono(TONOS["orden"], 0.8 * escala)
    elif texto in PO.TRAMPAS:
        cuerpo = tono(TONOS["linea"] if "línea" in texto else TONOS["trampa"], 0.9)
    else:
        cuerpo = tono(TONOS["tele"], 1.5)
    return np.concatenate([silencio, cuerpo, silencio])


def suena(audio, hz):
    espectro = np.abs(np.fft.rfft(audio))
    f = np.fft.rfftfreq(len(audio), 1 / F)
    banda = espectro[(f > hz - 8) & (f < hz + 8)]
    return len(banda) and banda.max() > 0.25 * espectro.max()


def whisper_falso(audio):
    """«Whisper» simulado: dice lo que corresponde a cada tono que oye con claridad (y «línea» lo transcribe tal cual)."""
    partes = []
    if suena(audio, TONOS["oye"]):
        partes.append("Oye Lina,")
    if suena(audio, TONOS["orden"]):
        partes.append("pon música")
    if suena(audio, TONOS["linea"]):
        partes.append("línea dos, por favor")
    if suena(audio, TONOS["trampa"]):
        partes.append("Elena, ven un momento")
    return " ".join(partes)


@pytest.fixture
def cfg(tmp_path):
    ruta = tmp_path / "manos_libres.txt"
    ruta.write_text("nombre = lina\nactivo = no\nfiltrar_alucinaciones = no\n")   # con tonos en vez de voz: el filtro de voz humana no aplica                      # aunque lo tengas apagado, el banco mide (sin escribir nada)
    c = PO.config_de_medida(ML.Config(ruta=ruta))
    c.guardar = MagicMock(side_effect=AssertionError("el banco nunca escribe tus ajustes"))
    return c


@pytest.fixture
def banco(tmp_path, monkeypatch):
    monkeypatch.setattr(PO, "CARPETA", tmp_path / "cache")
    monkeypatch.setattr(PO, "RESULTADOS", tmp_path / "estado")
    monkeypatch.setattr(PO, "ORDENES", ("pon música",))
    monkeypatch.setattr(PO, "POR_CONDICION", 4)
    monkeypatch.setattr(PO, "NIVELES_DB", (20, 0))
    monkeypatch.setattr(PO, "NIVELES_TRAMPA_DB", (10,))
    monkeypatch.setattr(ML, "ARCHIVO_NIVEL", tmp_path / "estado" / "nivel_voz.json")
    return tmp_path


VOCES = [("a", None), ("b", 1)]


# ---------------------------------------------------------------- el audio, a tu altura
def test_mezclar_pone_el_fondo_a_la_altura_pedida():
    voz = tono(440, 1.0) * 0.1
    fondo = PO.ruido("rosa", 5)
    for db in (20, 5, 0, -5):
        m = PO.mezclar(voz, fondo, F, db)
        solo_fondo = m[F:2 * F] - voz
        assert 20 * np.log10(PO.rms(voz) / PO.rms(solo_fondo)) == pytest.approx(db, abs=0.2)
    limpio = PO.mezclar(voz, fondo, F, None)
    assert PO.rms(limpio[:F]) == 0 and np.allclose(limpio[F:2 * F], voz)


def test_la_voz_va_a_la_altura_que_da_lina_manos_libres_nivel():
    for nivel in (0.2, 0.05):
        for e in PO.ensayos("lina", VOCES, decir_falso, nivel):
            assert PO.p90(np.concatenate([e["llamada"], e["resto"]])) == pytest.approx(nivel, rel=0.05)
    baja = PO.bajar(PO.ensayos("lina", VOCES, decir_falso, 0.2), 0.5)
    assert PO.p90(baja[0]["llamada"]) == pytest.approx(0.1, rel=0.1)


def test_el_ruido_de_la_sala_y_el_generado():
    s = PO.sala(10 * F, 0.0075)
    assert np.percentile(PO.niveles(s), 95) == pytest.approx(0.0075, rel=0.02) and not PO.sala(F, 0).any()
    rosa = PO.ruido("rosa", 4)
    assert PO.rms(rosa) == pytest.approx(1.0, rel=1e-3) and np.array_equal(rosa, PO.ruido("rosa", 4))
    e = np.abs(np.fft.rfft(rosa)) ** 2
    f = np.fft.rfftfreq(len(rosa), 1 / F)
    assert e[(f > 50) & (f < 200)].mean() > e[(f > 2000) & (f < 4000)].mean() * 10


def test_el_nivel_sale_de_la_opcion_de_lo_medido_o_de_la_referencia(banco):
    assert PO.alturas([], {})[0::2] == (0.2, 0.0075)
    ML.guardar_nivel(0.213, 0.0076)
    medido = ML.leer_nivel()
    assert medido["voz"] == 0.213 and medido["ruido"] == 0.0076
    v, de_v, r, de_r = PO.alturas([], medido)
    assert (v, r) == (0.213, 0.0076) and "lina manos-libres nivel" in de_v
    assert PO.alturas(["--nivel-voz", "0,3", "--ruido-sala=0.01"], medido)[0::2] == (0.3, 0.01)


def test_una_voz_que_sintetiza_mal_se_descarta():
    buenas, malas = PO.voces_validas("lina", [("a", None), ("mala", None)], decir_falso)
    assert buenas == [("a", None)] and malas[0][0] == "mala" and "Oye Lina" in malas[0][1]


def test_recortar_y_pasar_a_16k():
    x = np.concatenate([np.zeros(F), tono(440, 0.5), np.zeros(F)])
    assert len(PO.recortar(x)) / F == pytest.approx(0.5, abs=0.04)
    assert len(PO.a_16k(np.zeros(22050), 22050)) == F


# ---------------------------------------------------------------- el manos libres en modo medida
def test_sin_fondo_se_detecta_y_se_entiende(cfg, banco):
    import random
    for e in PO.ensayos("lina", VOCES, decir_falso):
        fila = PO.una(e, whisper_falso, cfg, None, None, 0.0075, random.Random(1))
        assert fila["detectado"] and fila["entendida"] and fila["fallo"] is None, (e["forma"], fila)
        assert 0.5 < fila["latencia"] < 3.0


def test_en_dos_tiempos_la_orden_se_dice_despues_del_pitido(cfg):
    e = [x for x in PO.ensayos("lina", VOCES * 3, decir_falso) if x["forma"] == "dos_tiempos"][0]
    audio = np.zeros(int(2 * F) + len(e["llamada"]) + int(16 * F), dtype=np.float32)
    audio[2 * F:2 * F + len(e["llamada"])] += e["llamada"]
    r = PO.pasar(audio, whisper_falso, cfg, orden=e["resto"], fin_nombre=2 + e["fin_nombre"])
    pitido = [t for f, t in r["pitidos"] if f == 1000][0]
    con_orden = [t for t in r["trozos"] if "pon música" in t["texto"]][0]
    assert con_orden["ini"] >= pitido and PO.orden_entendida("pon música", r["ordenes"])   # (antes, la orden empezaba antes de oírse el pitido)


def test_sin_pitido_no_se_da_la_orden(cfg):
    e = [x for x in PO.ensayos("lina", VOCES * 3, decir_falso) if x["forma"] == "dos_tiempos"][0]
    r = PO.pasar(np.zeros(20 * F, dtype=np.float32), whisper_falso, cfg, orden=e["resto"], fin_nombre=2.0)
    assert not r["ordenes"] and not r["trozos"]


def test_con_fondo_la_frase_cae_en_un_momento_al_azar(cfg, banco):
    """Con un fondo que no calla, el detector por volumen cierra el trozo a los 15 s; antes la frase caía siempre en el mismo sitio (12,5 s siempre)."""
    import random
    azar = random.Random(3)
    fondo = PO.ruido("rosa", 120)
    lat = [PO.una(e, whisper_falso, cfg, fondo, 10, 0.0075, azar)["latencia"] for e in PO.ensayos("lina", VOCES * 3, decir_falso) if e["forma"] == "una_frase"]
    lat = [x for x in lat if x is not None]
    assert lat and max(lat) - min(lat) > 3 and max(lat) < 16


def test_por_que_no_se_detecto(cfg):
    fila = {"detectado": False, "trozos": []}
    assert PO.por_que(fila, 2.0, 2.6) == "sin_trozo"
    fila["trozos"] = [{"ini": 1.8, "fin": 3.4, "texto": "oye lena", "activa": False}]
    assert PO.por_que(fila, 2.0, 2.6) == "sin_nombre"
    assert PO.por_que({"detectado": True, "trozos": []}, 2.0, 2.6) is None


def test_el_banco_no_escribe_ajustes_ni_toca_el_volumen(cfg):
    ml, a = PO.oyente(whisper_falso, cfg, lambda: 0.0, [])
    a._bajar_sonido = MagicMock(side_effect=AssertionError("no se toca el volumen"))
    ml.modo = "orden"
    ml._sonido_en_espera_de_orden()
    assert cfg.si("activo") and not cfg.recargar_si_cambio()


def test_orden_entendida_y_resumen():
    assert PO.orden_entendida("qué hora es", ["Que hora es"]) and not PO.orden_entendida("pon música", ["para la música"])
    r = PO.resumen([{"detectado": True, "latencia": x, "entendida": True} for x in (1.0, 2.0, 3.0)] + [{"detectado": False, "latencia": None, "entendida": False}])
    assert r == {"n": 4, "detectados": 3, "pc": 75.0, "mediana": 2.0, "p90": 3.0, "entendidas": 3, "bajada": None}


def test_las_trampas_dicen_cual_activo_y_con_que_texto(cfg, banco):
    import random
    activaciones, puestas, bajadas = PO.trampas_en(whisper_falso, cfg, PO.trampas(VOCES, decir_falso), None, None, 3.0, 0.0075, random.Random(1))
    assert puestas == 12 and activaciones and bajadas == 0                   # sin nada sonando, no se baja el volumen
    assert all(a["frases"] == ["línea dos, por favor"] or a["frases"] == ["oye, la línea está ocupada"] for a in activaciones)
    assert all("línea" in a["texto"] for a in activaciones)


def test_medir_digital_con_referencia_sin_fondo_y_trampas_sin_fondo(cfg, banco):
    frases, tr = PO.ensayos("lina", VOCES, decir_falso), PO.trampas(VOCES, decir_falso)
    datos = PO.medir_digital(whisper_falso, cfg, frases, tr, {"ruido": PO.ruido("rosa", 60)}, minutos_trampa=0.5)
    assert list(datos["condiciones"])[:2] == ["sin fondo", "sin fondo, voz baja"] and "ruido +0 dB" in datos["condiciones"]
    assert datos["condiciones"]["sin fondo"]["detectados"] == 4
    assert list(datos["falsas"]) == ["sin fondo", "ruido +10 dB"]
    d = datos["desglose"]["sin fondo"]
    assert set(d) == {"voz", "velocidad", "forma", "fallos"} and sum(n for _, n in d["voz"].values()) == 4
    solo = PO.medir_digital(whisper_falso, cfg, frases, tr, {"ruido": PO.ruido("rosa", 60)}, minutos_trampa=0.5, solo_sin_fondo=True)
    assert list(solo["condiciones"]) == ["sin fondo", "sin fondo, voz baja"] and list(solo["falsas"]) == ["sin fondo"]


def test_las_frases_son_las_mismas_cada_vez():
    voces = [("a", None), ("b", None), ("c", 0)]
    uno, dos = PO.ensayos("lina", voces, decir_falso), PO.ensayos("lina", voces, decir_falso)
    assert [(e["voz"], e["forma"], e["orden"], e["velocidad"]) for e in uno] == [(e["voz"], e["forma"], e["orden"], e["velocidad"]) for e in dos]


def test_las_frases_usan_tu_nombre():
    dichas = []
    PO.ensayos("marta", [("a", None)], lambda t, *x: dichas.append(t) or decir_falso("Oye x", "a"))
    assert "Oye Marta." in dichas


# ---------------------------------------------------------------- la orden, en digital
def test_principal_digital_guarda_el_detalle_y_dice_de_donde_sale_el_nivel(cfg, banco, monkeypatch):
    monkeypatch.setattr(PO, "config_de_medida", lambda c=None: cfg)
    monkeypatch.setattr(PO, "TRAMPAS_MIN", 0.5)
    monkeypatch.setattr(PO.shutil, "which", lambda x: None)               # sin ffmpeg: sin música, y se dice
    dicho = []
    r = PO.principal(["--etiqueta", "antes", "--musica", "/no/existe.mp3"], salida=dicho.append, cargar_whisper=lambda s: whisper_falso,
                     voces=[("a", None), ("mala", None)], decir=decir_falso, nivel_guardado={})
    assert r == 0 and any("mido sin ella" in d for d in dicho) and any("Voz descartada: mala" in d for d in dicho)
    guardados = sorted((banco / "estado").glob("*digital-antes*"))
    assert [p.suffix for p in guardados] == [".json", ".txt"]
    datos = json.loads(guardados[0].read_text())
    assert datos["contexto"]["nivel_voz"] == 0.2 and "detalle" in datos and datos["contexto"]["voces"] == ["a"]
    texto = guardados[1].read_text()
    assert "Voz a 0.200" in texto and "valor de referencia" in texto and "Desglose de «sin fondo»" in texto and "pesa más la medida acústica" in texto
    assert "Trampas dudosas" in texto and "«línea dos, por favor» → «línea dos, por favor»" in texto and "Trampas reales" in texto
    assert "de trampas reales: 0" in texto and "Criterios aprobados" in texto
    assert datos["contexto"]["trampas"]["línea dos, por favor"]["clase"] == "dudosa"
    assert datos["contexto"]["trampas"]["Elena, ven un momento"]["clase"] == "real"


def test_solo_sin_fondo(cfg, banco, monkeypatch):
    monkeypatch.setattr(PO, "config_de_medida", lambda c=None: cfg)
    monkeypatch.setattr(PO, "TRAMPAS_MIN", 0.5)
    assert PO.principal(["--solo", "sin-fondo", "--nivel-voz", "0.21"], salida=lambda t: None, cargar_whisper=lambda s: whisper_falso, voces=VOCES,
                        decir=decir_falso, nivel_guardado={}) == 0
    datos = json.loads(next((banco / "estado").glob("*.json")).read_text())
    assert list(datos["condiciones"]) == ["sin fondo", "sin fondo, voz baja"] and datos["contexto"]["nivel_voz"] == 0.21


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
    assert any("systemctl --user start lina.service" in d for d in dicho)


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
    monkeypatch.setattr(PO, "ESPERA_PITIDO_S", 0.05)
    monkeypatch.setattr(PO, "VOLUMENES_ACUSTICO", (1.0,))
    monkeypatch.setattr(PO, "TRAMPAS", PO.TRAMPAS[:2])
    monkeypatch.setattr(PO, "lina_fuera_del_servicio", lambda activo, pid=None: False)
    return banco


def _acustico(s, argv=("--acustico", "--salida", "monitor-hdmi"), **k):
    dicho = []
    r = PO.principal(list(argv), salida=dicho.append, entrada=lambda t: "", cargar_whisper=lambda d: whisper_falso, ejecutar=s.ejecutar,
                     pactl=s.pactl, voces=VOCES, decir=decir_falso, abrir_micro=Micro, nivel_guardado={}, **k)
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


def test_acustico_en_dos_tiempos_la_orden_espera_al_pitido(acustico):
    s = Sistema()
    _acustico(s)
    n_frases = len(PO.ensayos("lina", VOCES, decir_falso)) + 2             # el micrófono simulado no oye nada: nunca hay pitido…
    assert len([o for o in s.ordenes if o[0] in ("pw-play", "paplay")]) == n_frases          # …y la orden de dos tiempos no se reproduce


def test_acustico_no_guarda_nada_de_lo_que_oye(acustico):
    _acustico(Sistema())
    escritos = [p for p in acustico.rglob("*") if p.is_file()]
    assert all(p.suffix in (".wav", ".json", ".txt") for p in escritos)
    assert all("cache" in p.parts for p in escritos if p.suffix == ".wav")
    datos = json.loads([p for p in escritos if p.suffix == ".json"][0].read_text())
    assert "detalle" not in datos and '"texto"' not in json.dumps(datos) and '"trozos"' not in json.dumps(datos)


def test_acustico_si_falla_a_medias_deja_el_servicio_y_lo_dice(acustico, monkeypatch):
    monkeypatch.setattr(PO, "medir_acustico", MagicMock(side_effect=OSError("el micrófono ha desaparecido")))
    s = Sistema()
    r, dicho = _acustico(s)
    assert r == 1 and s.activo and any("ha fallado" in d for d in dicho) and any("arrancado de nuevo" in d for d in dicho)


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
    a.manos_libres.cfg.si = lambda clave: clave == "filtrar_alucinaciones"
    a.cerrojo_whisper = MagicMock(__enter__=lambda s: None, __exit__=lambda *x: None)
    visto = {}
    a._whisper_segmentos = lambda audio, **op: visto.update(op) or [MagicMock(text="hola", no_speech_prob=0.1, avg_logprob=-0.3, compression_ratio=1.2)]
    monkeypatch.setattr(A, "prompt_whisper", lambda: "vocabulario")
    assert a.transcribir_activacion(np.zeros(10)) == "hola" and visto == ML.opciones_whisper("marta", "vocabulario", A.PROMPT_WHISPER_CARACTERES)
    assert a.manos_libres.pista_en_uso == visto["initial_prompt"]                  # el manos libres sabe qué pista se usó (para reconocer su eco)


def test_lina_manos_libres_nivel_guarda_solo_dos_numeros(tmp_path, monkeypatch):
    monkeypatch.setattr(ML, "ARCHIVO_NIVEL", tmp_path / "nivel_voz.json")
    ML.guardar_nivel(0.2134, 0.00761)
    assert set(json.loads((tmp_path / "nivel_voz.json").read_text())) == {"dia", "voz", "ruido"}
    (tmp_path / "nivel_voz.json").write_text("roto")
    assert ML.leer_nivel() is None


# ---------------------------------------------------------------- lo que Whisper entiende sin fondo, y las variantes
def test_una_voz_cuyo_nombre_no_entiende_whisper_se_descarta_salvo_que_se_pidan_todas(cfg):
    buenas, malas = PO.voces_entendidas("lina", [("a", None), ("sorda", None)], decir_falso, whisper_falso, cfg)
    assert buenas == [("a", None)] and malas[0][0] == "sorda" and "ni sin fondo" in malas[0][1]


def test_las_trampas_se_separan_en_dudosas_y_reales(cfg):
    clases = PO.clasificar_trampas(PO.trampas(VOCES, decir_falso), whisper_falso, cfg)
    assert {t for t, c in clases.items() if c["clase"] == "dudosa"} == {"oye, la línea está ocupada", "línea dos, por favor"}
    cuentas = PO.por_frase({"sin fondo": [{"frases": ["línea dos, por favor"], "texto": "x"}] * 3, "ruido +0 dB": [{"frases": ["línea dos, por favor"], "texto": "x"}]}, clases)
    assert cuentas["línea dos, por favor"] == {"sin fondo": 3, "ruido +0 dB": 1} and cuentas["Elena, ven un momento"] == {}


def test_las_variantes(monkeypatch):
    assert PO._variantes([]) == [("volumen", False)]
    assert PO._variantes(["--detector", "los-dos"]) == [("volumen", False), ("silero", False)]
    assert PO._variantes(["--detector", "silero", "--pista", "las-dos"]) == [("silero", False), ("silero", True)]
    assert PO._variantes(["--detector", "otro"]) is None


class SileroFalso:
    """Un detector de voz simulado: «voz» es todo lo que suena por encima de 0,02, sea el tono que sea (los tonos de este banco)."""
    def __init__(self, *a, **k):
        self.ultima = 0.0

    def reiniciar(self):
        self.ultima = 0.0

    def prob(self, bloque):
        self.ultima = 0.9 if PO.rms(bloque) > 0.02 else 0.05
        return self.ultima


def test_con_los_dos_detectores_mismas_entradas_y_una_tabla(cfg, banco, monkeypatch):
    monkeypatch.setattr(PO, "config_de_medida", lambda c=None: cfg)
    monkeypatch.setattr(PO, "TRAMPAS_MIN", 0.5)
    monkeypatch.setattr(ML, "DetectorSilero", SileroFalso)
    dicho = []
    assert PO.principal(["--detector", "los-dos", "--bajada", "si", "--etiqueta", "despues"], salida=dicho.append, cargar_whisper=lambda s: whisper_falso, voces=VOCES,
                        decir=decir_falso, nivel_guardado={}) == 0
    nombres = sorted(p.name for p in (banco / "estado").glob("*.json"))
    assert any("despues-volumen" in n for n in nombres) and any("despues-silero" in n for n in nombres)
    assert any("Comparación, con las mismas entradas" in d for d in dicho)
    silero = json.loads(next((banco / "estado").glob("*despues-silero.json")).read_text())
    assert silero["detector"] == "silero" and silero["condiciones"]["sin fondo"]["detectados"] == 4
    assert silero["condiciones"]["ruido +0 dB"]["bajada"] is not None             # con --bajada si y algo sonando, la bajada se apunta
    assert cfg.valores["detector_voz"] == "silero"                                  # solo en memoria: cfg.guardar revienta si se llama


def test_con_silero_el_trozo_dura_lo_que_la_frase(cfg, banco, monkeypatch):
    import random
    monkeypatch.setattr(ML, "DetectorSilero", SileroFalso)
    PO.con_detector(cfg, "silero")
    fondo = PO.ruido("rosa", 120) * 0.0                                             # el silero simulado solo ve energía: fondo callado
    e = [x for x in PO.ensayos("lina", VOCES * 3, decir_falso) if x["forma"] == "una_frase"][0]
    fila = PO.una(e, whisper_falso, cfg, fondo, 10, 0.0075, random.Random(2))
    assert fila["detectado"] and fila["latencia"] < 2.0
