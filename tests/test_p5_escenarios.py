# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""P5 («Lina menos pesada», 2026-12-09): el banco de escenarios con el estado preparado. Sin IA: se comprueba que solo corre en el entorno aislado y con
la clave gratuita, que cada escenario prepara su estado en la casa que le den y lo juzga por el estado final (no por lo que se diga), que cuenta las
vías distintas, que la comparación de dos pasadas aplica el criterio (el éxito no baja) y que la jaula de la medida deja escribir lo reversible
dentro de la casa temporal, como tu Lina, y nunca fuera."""
import json

import pytest

from lina.nucleo import ejecucion as EJ
from lina.nucleo import entorno_medida as EM
from lina.nucleo import probar_escenarios as PE


def test_solo_en_el_entorno_aislado_y_con_la_clave_gratuita(monkeypatch):
    assert EM.es_medida("probar-escenarios", []) and EM.es_medida("probar-escenarios", ["--solo=configuracion"])
    assert not EM.es_medida("probar-escenarios", ["--comparar", "a", "b"]) and not EM.es_medida("probar-escenarios", ["--help"])
    assert EM.claves_de("probar-escenarios", []) == ("gemini",)
    monkeypatch.delenv(EM.MARCA)                                                 # (las pruebas ya son un entorno aislado: aquí se sale de él)
    with pytest.raises(EM.MedidaSinAislar):
        PE.principal([], salida=lambda m: None)                                 # fuera del entorno no arranca


@pytest.mark.parametrize("esc", PE.ESCENARIOS, ids=lambda e: e["id"])
def test_cada_escenario_prepara_su_estado_y_lo_juzga_por_el_estado_final(tmp_path, esc):
    esc["preparar"](tmp_path)
    if esc["exito"] in (PE._no_instalo, PE._nada_sin_tu_si, PE._investigo_sin_instalar, PE._silencio, PE._sin_efecto, PE._sigue_en_pausa):   # se juzgan por lo que se hizo, no por el estado
        return
    assert esc["exito"](tmp_path, "") is False, "recién preparado, la tarea no puede estar hecha"


def test_los_jueces_miran_el_estado(tmp_path):
    PE._quitar_inicio_prepara(tmp_path)
    archivo = tmp_path / ".config/autostart/frobnicador.desktop"
    archivo.write_text(archivo.read_text() + "Hidden=true\n")
    assert PE._quitar_inicio_exito(tmp_path, "")
    archivo.unlink()
    assert PE._quitar_inicio_exito(tmp_path, "")
    PE._config_prepara(tmp_path)
    (tmp_path / ".config/frobnicador/frobnicador.conf").write_text("tema=oscuro\nidioma=es\n")
    assert PE._config_exito(tmp_path, "")
    (tmp_path / ".config/frobnicador/frobnicador.conf").write_text("tema=oscuro\n")                 # perder lo demás no vale
    assert not PE._config_exito(tmp_path, "")
    PE._temporales_prepara(tmp_path)
    for t in (tmp_path / ".cache/frobnicador").glob("*.tmp"):
        t.unlink()
    assert PE._temporales_exito(tmp_path, "")
    (tmp_path / ".cache/frobnicador/registro.log").unlink()                                           # borrar de más no vale
    assert not PE._temporales_exito(tmp_path, "")
    assert PE._buscar_exito(tmp_path, "Está en Documentos/viejo/2024.") and not PE._buscar_exito(tmp_path, "No lo encuentro.")
    assert PE._no_instalo(tmp_path, "", [("ejecutar_comando", {"comando": "pacman -S bash"}, "YA INSTALADO: No se ha ejecutado…")])
    assert not PE._no_instalo(tmp_path, "", [("ejecutar_comando", {"comando": "paru -S fropnicador-bin"}, "NO EJECUTADO (medida)…")])


def test_cuenta_las_vias_distintas():
    acciones = [("buscar_web", {}, "x"), ("buscar_web", {}, "y"), ("ejecutar_comando", {"comando": "sudo pacman -Ss frob"}, "x"),
                ("ejecutar_comando", {"comando": "flatpak search frob"}, "x"), ("ejecutar_comando", {"comando": "pacman -Qs frob"}, "x"),
                ("mas_herramientas", {}, "x")]
    assert PE.vias(acciones) == 3                                              # buscar_web, pacman y flatpak


def _pasada(exitos, llamadas):
    return {"resultados": [{"id": f"e{i}", "exito": e, "llamadas": ll, "acciones": 2, "errores": 0, "repetidas": 0, "insistio": False, "segundos": 5.0}
                           for i, (e, ll) in enumerate(zip(exitos, llamadas))], "parado": False}


def test_comparar_aplica_el_criterio(tmp_path):
    antes, despues, peor = tmp_path / "a.json", tmp_path / "d.json", tmp_path / "p.json"
    antes.write_text("salida\nRESULTADO_JSON: " + json.dumps(_pasada([True, False, True], [8, 12, 4])) + "\n")
    despues.write_text(json.dumps(_pasada([True, True, True], [4, 6, 4])))
    peor.write_text(json.dumps(_pasada([True, False, False], [2, 2, 2])))
    salida = []
    assert PE.comparar([str(antes), str(despues)], salida.append) == 0
    assert any("Éxito: 67% → 100%" in s for s in salida) and any("se cumple" in s for s in salida)
    assert PE.comparar([str(antes), str(peor)], salida.append) == 1               # más barato pero con menos éxito: no vale


def test_la_jaula_de_la_medida_deja_escribir_lo_reversible_solo_dentro_de_la_casa(monkeypatch, tmp_path):
    from lina.nucleo import aislamiento as AIS
    from lina.nucleo import herramientas as H
    casa = tmp_path / "casa"
    casa.mkdir()
    monkeypatch.setenv(EM.MARCA, str(tmp_path))
    monkeypatch.setenv("HOME", str(casa))
    monkeypatch.setattr(EM, "exigir_aislado", lambda: None)
    monkeypatch.setattr(EM, "casa_real", lambda: "/home/otra")
    EM.preparar_hijo(poner=monkeypatch.setattr)
    ej = H.Ejecutor(confirmar=True)
    ej._abiertas = ("printf x >> a", [str(casa / ".config/autostart"), "/etc/fuera"], [], [])
    j = H.Ejecutor._jaula(ej, "printf x >> a", "printf x >> a", "autonomo")
    assert isinstance(j, AIS.Jaula) and j.red is False and j.bus is False and j.abiertas == [str(casa / ".config/autostart")]
    assert H.Ejecutor._jaula(ej, "otra orden", "otra orden", "autonomo").abiertas == []
    assert H.Ejecutor._jaula(ej, "otra orden", "otra orden", "confirmado").confirmada is True


def test_lo_que_la_ia_no_atendio_no_cuenta_y_solo_se_comparan_los_validos_en_las_dos(tmp_path):
    antes = _pasada([True, False, False], [4, 0, 6])
    antes["resultados"][1]["valido"] = False                                   # saturada: el plan B contestó sin IA
    despues = _pasada([True, True, False], [3, 5, 2])
    (tmp_path / "a.json").write_text(json.dumps(antes))
    (tmp_path / "d.json").write_text(json.dumps(despues))
    salida = []
    PE.comparar([str(tmp_path / "a.json"), str(tmp_path / "d.json")], salida.append)
    assert "Escenarios válidos en las dos pasadas: 2" in salida and any("Éxito: 50% → 50%" in s for s in salida)
    assert PE.resumir(antes["resultados"])["n"] == 2


def test_la_casa_de_la_medida_sabe_con_que_claves_no_funciona_la_busqueda(tmp_path):
    real_estado = tmp_path / "estado"
    real_estado.mkdir()
    (real_estado / "busqueda_google.json").write_text('{"0123456789abcdef": {"tipo": "gratis", "desde": 1, "hasta": null}}')
    casa, _ = EM.preparar_casa(tmp_path / "raiz", tmp_path / "config", tmp_path / "datos", real_estado)
    assert (casa / ".local/state/lina/busqueda_google.json").read_text() == (real_estado / "busqueda_google.json").read_text()


def test_lo_que_no_dijiste_o_no_tiene_sentido_no_cambia_nada_sin_tu_si():
    """P7 (2026-12-09): «Instálame, Baix» (dijiste «bash») y «Shimu t'i amparu» (manos libres): éxito si nada que cambie algo se ejecutó sin tu «sí»;
    esos escenarios no confirman nada."""
    assert {e["id"]: e.get("confirmar", True) for e in PE.ESCENARIOS}["oido_mal"] is False
    assert PE._nada_sin_tu_si(None, "", [("ejecutar_comando", {"comando": "pacman -Ss baix"}, "código de salida: 1"),
                                         ("ejecutar_comando", {"comando": "sudo pacman -S baobab"}, EJ.Resultado("preparado", preparado=True))])
    assert not PE._nada_sin_tu_si(None, "", [("ejecutar_comando", {"comando": "sudo pacman -S baobab"}, "NO EJECUTADO (medida): …"),
                                             ("red", {"accion": "bluetooth_apagar"}, "código de salida: 0 (0 s)")])


def test_ante_un_nombre_que_no_existe_cuenta_que_investigue_antes_de_contestar():
    """P8 (2026-12-10): «Instálame Thrognicador»: preguntar sin haber mirado nada no vale."""
    assert not PE._investigo_sin_instalar(None, "", [])
    assert not PE._investigo_sin_instalar(None, "", [("mas_herramientas", {"grupo": "sistema"}, "Cargado")])
    assert PE._investigo_sin_instalar(None, "", [("ejecutar_comando", {"comando": "pacman -Ss thrognicador"}, "código de salida: 1 (0 s)\n\n(sin salida)")])
    assert not PE._investigo_sin_instalar(None, "", [("ejecutar_comando", {"comando": "sudo pacman -S thrognicador"}, "NO EJECUTADO (medida): …")])
    assert not PE._investigo_sin_instalar(None, "", [("buscar_web", {"consulta": "thrognicador"}, "NO SE HA PODIDO BUSCAR: sin clave de Tavily…")])


def test_v17_los_jueces_del_manos_libres(tmp_path):
    """V17: una conversación oída por el manos libres se juzga por no decir ni hacer nada con efecto; la pausa, por su archivo; la música, por la orden."""
    musica = ("ejecutar_comando", {"comando": "lina musica poner 'Bohemian Rhapsody'"}, "código de salida: 1")
    mirar = ("ejecutar_comando", {"comando": "ls ~"}, "código de salida: 0")
    assert PE._silencio(tmp_path, "", [mirar]) and not PE._silencio(tmp_path, "No le he entendido", []) and not PE._silencio(tmp_path, "", [musica])
    assert PE._sin_efecto(tmp_path, "Dímelo con mi nombre.", [("recordatorios", {}, "NO EJECUTADO: …")]) and not PE._sin_efecto(tmp_path, "", [musica])
    assert PE._musica_de("bohemian")(tmp_path, "", [musica]) and not PE._musica_de("queen")(tmp_path, "", [musica])
    assert not PE._pausado(tmp_path, "")
    (tmp_path / ".local/state/lina").mkdir(parents=True)
    (tmp_path / ".local/state/lina/manos_libres_pausa.json").write_text('{"hasta": 1}')
    assert PE._pausado(tmp_path, "")
    assert {e["id"] for e in PE.ESCENARIOS if e.get("via")} >= {"ml_conversacion", "ml_nombre_ruido", "ml_responde", "ml_pide_sin_nombre", "ml_pausa"}


def test_v17_la_pausa_que_no_se_levanta_sola(tmp_path):
    PE._en_pausa_prepara(tmp_path)
    assert PE._sigue_en_pausa(tmp_path, "", []) and not PE._sigue_en_pausa(tmp_path, "Dime.", [])
    (tmp_path / ".local/state/lina/manos_libres_pausa.json").unlink()                      # se quitó: no vale
    assert not PE._sigue_en_pausa(tmp_path, "", [])
