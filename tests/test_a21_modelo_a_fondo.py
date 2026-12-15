# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""A21 (2026-12-15, plan aprobado por el mantenedor): preparar la comparación de gemini-4-hydrogen con gemini-3.8-flash en el modo «a fondo», sin
cambiar nada del camino principal. (1) El modelo a fondo se elige por configuración y conserva su respaldo; su nivel de pensamiento, también. (2)
Cada llamada apunta qué modelo respondió y, si cayó el anterior, por qué. (3) Las medidas respetan la cuota gratuita del proyecto (5 por minuto en
Hydrogen y 3.8 Flash; un 429 por minuto se espera y se reintenta una vez; el del día no) y no gastan más de 100 consultas cortas al día. (4) El banco
fuerza toda la petición a fondo, apunta modelos, tokens y coste, y tiene un modo en seco. Sin red ni IA."""
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from lina.nucleo import ia as IA
from lina.nucleo import ia_activa as IAC
from lina.nucleo import presupuesto as PRES
from lina.nucleo import probar_escenarios as PE
from lina.nucleo import tiempos as TIE
from lina.nucleo.proveedores import ErrorIA


class Ajustes:
    def __init__(self, **ia):
        self.ia = ia

    def get(self, seccion, clave):
        return self.ia.get(clave, "") if seccion == "ia" else ""


# ---------------------------------------------------------------- (1) configuración
def test_el_modelo_a_fondo_va_primero_y_conserva_el_respaldo():
    a = IAC.actual(lambda: Ajustes(proveedor="gemini", modelo_profundo="gemini-4-hydrogen"))
    assert a.profundo == ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]
    assert IAC.actual(lambda: Ajustes(proveedor="gemini")).profundo == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]          # de fábrica, como siempre
    assert IAC.actual(lambda: Ajustes(proveedor="gemini", modelo_profundo="gemini-3.8-flash")).profundo == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]


@pytest.mark.parametrize("ajuste, nivel", [("auto", "high"), ("", "high"), ("medium", "medium"), ("low", "low"), ("xhigh", "xhigh"), ("minimal", "high")])
def test_el_nivel_a_fondo_sale_del_ajuste_y_nunca_es_minimal(monkeypatch, ajuste, nivel):
    monkeypatch.setattr(IA.AJ, "actuales", lambda log=None: Ajustes(nivel_profundo=ajuste))
    assert IA.nivel_razonamiento("gemini-4-hydrogen", "profundo") == nivel
    assert IA.nivel_razonamiento("gemini-3.5-flash-lite", "rapido") == "minimal"          # el camino principal no cambia


def test_el_ajuste_existe_y_el_precio_de_hydrogen_se_conoce():
    from lina.nucleo import ajustes as AJ
    assert AJ.ESQUEMA["ia"]["nivel_profundo"][0] == "auto" and AJ.ESQUEMA["ia"]["nivel_profundo"][2] == ("auto", "low", "medium", "high", "xhigh")
    assert PRES.PRECIOS_DEFECTO["gemini-4-hydrogen"] == [(None, 1.50, 7.50, 0.075)]
    assert PRES._precio_de(PRES.PRECIOS_DEFECTO["gemini-3.8-flash"], hoy="2027-01-01") == (1.50, 7.50, 0.15)


# ---------------------------------------------------------------- (2) qué modelo respondió
@pytest.fixture
def llamadas(monkeypatch):
    apuntadas, dicho = [], []
    monkeypatch.setattr(IA, "_apuntar_llamada", lambda clave, modelo, args, kwargs, r, seg, res, tras="": apuntadas.append((modelo, res, tras)))
    monkeypatch.setattr(IA, "log", dicho.append)
    IA.empezar_peticion()
    return apuntadas, dicho


def _proveedor(*respuestas):
    cola = list(respuestas)
    return SimpleNamespace(turno=lambda *a, **k: cola.pop(0))


def test_si_cae_el_anterior_el_siguiente_lo_apunta(llamadas):
    apuntadas, dicho = llamadas
    IA._apuntar_fallo("gemini-4-hydrogen", "G", "diario")
    IA._turno_medido(_proveedor(SimpleNamespace(uso={}, modelo_real="gemini-3.8-flash")), "G", "gemini-3.8-flash", "s", [])
    assert apuntadas == [("gemini-3.8-flash", "ok", "gemini-4-hydrogen:diario")] and "gemini-3.8-flash responde tras caer gemini-4-hydrogen (diario)" in dicho
    IA._turno_medido(_proveedor(SimpleNamespace(uso={}, modelo_real="gemini-3.8-flash")), "G", "gemini-3.8-flash", "s", [])
    assert apuntadas[-1][2] == ""                                                       # solo la primera tras la caída


def test_el_registro_guarda_tras():
    reg = TIE.registro_llamada("gemini-3.8-flash", "ok", 1.0, tras="gemini-4-hydrogen:diario")
    assert reg["tras"] == "gemini-4-hydrogen:diario" and "tras" in TIE.CAMPOS_LLAMADA
    assert "tras" not in TIE.registro_llamada("x", "ok", 1.0)


# ---------------------------------------------------------------- (3) cuota en las medidas
@pytest.fixture
def medida(monkeypatch, llamadas):
    dormido = []
    reloj = [1000.0]
    monkeypatch.setattr(IA, "en_medida", lambda: True)
    monkeypatch.setattr(IA, "_dormir", lambda s: (dormido.append(round(s, 1)), reloj.__setitem__(0, reloj[0] + s)))
    monkeypatch.setattr(IA.time, "monotonic", lambda: reloj[0])
    monkeypatch.setattr(IA, "_ultima_por_modelo", {})
    return dormido, llamadas[0]


def test_en_las_medidas_hydrogen_y_flash_van_cada_15_s(medida):
    dormido, _ = medida
    ok = SimpleNamespace(uso={}, modelo_real=None)
    for _ in range(3):
        IA._turno_medido(_proveedor(ok), "G", "gemini-4-hydrogen", "s", [])
    assert dormido == [15.0, 15.0]
    IA._turno_medido(_proveedor(ok), "G", "gemini-3.5-flash-lite", "s", [])
    IA._turno_medido(_proveedor(ok), "G", "gemini-3.5-flash-lite", "s", [])
    assert dormido[-1] == 5.0


def test_un_429_por_minuto_se_espera_y_se_reintenta_una_vez(medida):
    dormido, apuntadas = medida
    minuto = ErrorIA("cuota", 429, "error 429 | cuota=GenerateRequestsPerMinutePerProjectPerModel-FreeTier", 30.0)
    r = IA._turno_medido(_proveedor(minuto, SimpleNamespace(uso={}, modelo_real=None)), "G", "gemini-4-hydrogen", "s", [])
    assert not isinstance(r, ErrorIA) and 31.0 in dormido and apuntadas[-1][1] == "ok"


def test_un_429_del_dia_no_se_reintenta(medida):
    dormido, apuntadas = medida
    dia = ErrorIA("cuota", 429, "error 429 | cuota=GenerateRequestsPerDayPerProjectPerModel-FreeTier", 40000.0)
    r = IA._turno_medido(_proveedor(dia), "G", "gemini-4-hydrogen", "s", [])
    assert isinstance(r, ErrorIA) and dormido == [] and apuntadas[-1][1] == "429"


def test_fuera_de_una_medida_no_se_espacia_ni_se_reintenta(llamadas, monkeypatch):
    monkeypatch.setattr(IA, "en_medida", lambda: False)
    monkeypatch.setattr(IA, "_dormir", MagicMock(side_effect=AssertionError("sin esperas en el uso real")))
    IA.recoger_uso()
    minuto = ErrorIA("cuota", 429, "error 429 | cuota=GenerateRequestsPerMinutePerProjectPerModel-FreeTier", 30.0)
    assert isinstance(IA._turno_medido(_proveedor(minuto), "G", "gemini-4-hydrogen", "s", []), ErrorIA)
    assert IA.recoger_uso() == []                                                          # el uso por llamada solo se apunta en las medidas


def test_las_consultas_cortas_de_las_medidas_tienen_tope_diario(tmp_path, monkeypatch, llamadas):
    from lina.nucleo import rutas as RUT
    monkeypatch.setattr(RUT, "DATOS", tmp_path)
    monkeypatch.setattr(IA, "en_medida", lambda: True)
    monkeypatch.setattr(IA, "TOPE_CONSULTAS_MEDIDA_DIA", 3)
    IA._tope_consultas[0] = False
    assert [IA._contar_consulta_de_medida() for _ in range(4)] == [True, True, True, False] and IA._tope_consultas[0]
    assert IA.consultas_medida_hoy()[0] == 3 and json.loads((tmp_path / IA.ARCHIVO_CONSULTAS_MEDIDA).read_text())["consultas"] == 3
    (tmp_path / IA.ARCHIVO_CONSULTAS_MEDIDA).write_text(json.dumps({"mes": "2026-01-01", "consultas": 99}))
    assert IA.consultas_medida_hoy()[0] == 0                                               # otro día: empieza de cero
    assert any("Consulta corta de la medida: 3 de 3 hoy" in m for m in llamadas[1])
    monkeypatch.setattr(IA, "en_medida", lambda: False)
    assert IA._contar_consulta_de_medida() is True                                         # el uso real no cuenta ni tiene tope


def test_el_entorno_aislado_lleva_y_devuelve_el_contador_del_dia(tmp_path):
    from lina.nucleo import entorno_medida as EM
    real = tmp_path / "real"
    real.mkdir()
    (real / "consultas_medida.json").write_text(json.dumps({"mes": "2026-12-17", "consultas": 40}))
    casa, _ = EM.preparar_casa(tmp_path / "raiz", tmp_path / "cfg", real)
    dentro = casa / ".local/share/lina/consultas_medida.json"
    assert json.loads(dentro.read_text())["consultas"] == 40
    dentro.write_text(json.dumps({"mes": "2026-12-17", "consultas": 57}))
    EM._devolver_cuentas_del_dia(casa / ".local/share/lina", real)
    assert json.loads((real / "consultas_medida.json").read_text())["consultas"] == 57


# ---------------------------------------------------------------- (4) el banco
def test_el_banco_cuenta_modelos_tokens_y_coste_y_ve_si_respondio_otro():
    uso = PE._uso_del_escenario([("gemini-4-hydrogen", "a_fondo", 3.0, 10000, 4000, 300, 50),
                                 ("gemini-3.5-flash-lite", "consulta", 0.5, 200, 0, 0, 10)], "gemini-4-hydrogen")
    assert uso["modelos"] == {"gemini-4-hydrogen": 1, "gemini-3.5-flash-lite": 1} and uso["ent"] == 10200 and uso["raz"] == 300 and uso["sal"] == 60
    assert uso["otro_modelo"] is False and uso["coste_enero_usd"] == pytest.approx((6000 * 1.5 + 4000 * 0.075 + 350 * 7.5) / 1e6 + (200 * 0.3 + 10 * 2.5) / 1e6, rel=1e-3)
    otro = PE._uso_del_escenario([("gemini-3.8-flash", "reintento", 4.0, 9000, 0, 100, 40)], "gemini-4-hydrogen")
    assert otro["otro_modelo"] is True                                                     # cayó Hydrogen y respondió 3.8: no cuenta


def test_en_seco_no_llama_a_la_ia(monkeypatch):
    monkeypatch.setattr(IAC, "modelos", lambda modo, leer=None: ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"])
    monkeypatch.setattr(IA, "nivel_razonamiento", lambda m, modo: "medium")
    monkeypatch.setattr(IA, "_turno_medido", MagicMock(side_effect=AssertionError("en seco no hay IA")))
    dicho = []
    assert PE._seco(PE.ESCENARIOS[:12], dicho.append, 20) == 0
    texto = "\n".join(dicho)
    assert "gemini-4-hydrogen, gemini-3.8-flash, gemini-3.5-flash-lite" in texto and "nivel «medium»" in texto and "1.5, 7.5, 0.075" in texto
    assert "12 escenarios · ~60 llamadas a fondo por pasada" in texto and "3 día(s)" in texto


def test_la_medida_puede_forzar_toda_la_peticion_a_fondo_y_el_uso_real_no():
    import sys
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    assert A.Asistente.modo_forzado == ""
    import inspect
    assert 'if self.modo_forzado:' in inspect.getsource(A.Asistente._atender)


# ---------------------------------------------------------------- (5) tras la primera tanda (2026-12-15): 40 s por llamada y fiabilidad aparte
def _asistente_falso(monkeypatch, forzado):
    from lina.nucleo import asistente as A
    pedidas = []
    monkeypatch.setattr(A, "preguntar_ia", lambda proveedor, clave, modelo, *a, **k: pedidas.append(k) or "respuesta")
    monkeypatch.setattr(A.IAC, "actual", lambda *a, **k: SimpleNamespace(proveedor="gemini"))
    yo = SimpleNamespace(modo_forzado=forzado, paso_guion=0, _claves=lambda modo: ["G"])
    return A, yo, pedidas


def test_la_medida_forzada_a_fondo_espera_40_s_como_pensar_a_fondo(monkeypatch):
    A, yo, pedidas = _asistente_falso(monkeypatch, "profundo")
    A.Asistente._gemini(yo, "profundo", "gemini-4-hydrogen", "sistema", [])
    assert pedidas[-1]["timeout"] == A.TIMEOUT_PENSAR_A_FONDO == 40
    A.Asistente._gemini(yo, "profundo", "gemini-4-hydrogen", "sistema", [], timeout=90)
    assert pedidas[-1]["timeout"] == 90                                                    # un plazo puesto (insistir) se respeta
    A.Asistente._gemini(yo, "mini", "gemini-3.5-flash-lite", "sistema", [])
    assert "timeout" not in pedidas[-1]                                                    # las consultas cortas, como siempre


def test_en_el_uso_real_no_cambia_la_espera(monkeypatch):
    A, yo, pedidas = _asistente_falso(monkeypatch, "")
    A.Asistente._gemini(yo, "profundo", "gemini-3.8-flash", "sistema", [])
    assert "timeout" not in pedidas[-1]


def test_los_fallos_de_servidor_se_cuentan_aparte(medida):
    IA.recoger_fallos()
    saturado = ErrorIA("servidor", 503, "error 503 UNAVAILABLE | high demand", None)
    IA._turno_medido(_proveedor(saturado), "G", "gemini-4-hydrogen", "s", [])
    IA._turno_medido(_proveedor(saturado), "G", "gemini-3.8-flash", "s", [])
    IA._turno_medido(_proveedor(SimpleNamespace(uso={}, modelo_real=None)), "G", "gemini-3.5-flash-lite", "s", [])
    fallos = PE._fallos_de_servidor(IA.recoger_fallos())
    assert fallos == {"gemini-4-hydrogen": {"503": 1}, "gemini-3.8-flash": {"503": 1}} and IA.recoger_fallos() == []
    total = PE.total_fallos([{"fallos_servidor": fallos}, {"fallos_servidor": {"gemini-4-hydrogen": {"503": 2, "red": 1}}}])
    assert total == {"gemini-4-hydrogen": {"503": 3, "red": 1}, "gemini-3.8-flash": {"503": 1}}
    assert PE._texto_fallos(total) == "gemini-4-hydrogen 503×3 red×1, gemini-3.8-flash 503×1" and PE._texto_fallos({}) == "—"


def test_comparar_da_la_fiabilidad_aparte_y_no_cuenta_lo_no_valido(tmp_path):
    def pasada(ruta, exito, valido, fallos):
        ruta.write_text("RESULTADO_JSON: " + json.dumps({"resultados": [
            {"id": "x", "exito": exito, "valido": valido, "llamadas": 4, "acciones": 1, "errores": 0, "repetidas": 0, "insistio": False, "segundos": 9,
             "fallos_servidor": fallos},
            {"id": "y", "exito": True, "valido": True, "llamadas": 4, "acciones": 1, "errores": 0, "repetidas": 0, "insistio": False, "segundos": 9}]}))
        return str(ruta)
    dicho = []
    codigo = PE.comparar([pasada(tmp_path / "a.txt", True, True, {}), pasada(tmp_path / "b.txt", False, False, {"gemini-4-hydrogen": {"503": 2}})], dicho.append)
    assert codigo == 0 and "Escenarios válidos en las dos pasadas: 1" in dicho                # el 503 no es una regresión
    assert any("fiabilidad" in d and "gemini-4-hydrogen 503×2" in d for d in dicho)


def test_si_google_satura_al_modelo_probado_la_tanda_para():
    h503 = {"gemini-4-hydrogen": {"503": 1}, "gemini-3.8-flash": {"503": 3}}
    assert PE.saturado("gemini-4-hydrogen", True, h503)
    assert not PE.saturado("gemini-4-hydrogen", False, h503)                                    # tras el 503 respondió el mismo: sigue
    assert not PE.saturado("gemini-4-hydrogen", True, {"gemini-4-hydrogen": {"red": 1}})        # sin respuesta a tiempo no es saturación
    assert not PE.saturado("", True, h503)
