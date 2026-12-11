# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""Bloque D1: la fecha de hoy junto a cualquier búsqueda (también Tavily y wikis), lo «próximo» que ya pasó, el aviso de fallo escrito por el código solo
para datos actuales, y las wikis con tus palabras y un título que nombre lo buscado. Sin red ni llavero."""
import datetime as dt
import sys
import time
from unittest.mock import MagicMock

import pytest

from lina.nucleo import busqueda as BUS
from lina.nucleo import ia as IA

HOY = dt.date(2026, 11, 13)


def respuesta(codigo=200, cuerpo=None):
    r = MagicMock(ok=codigo < 400, status_code=codigo)
    r.json.return_value = cuerpo if cuerpo is not None else {}
    return r


# ---------------------------------------------------------------- 1. la fecha de hoy con cualquier escalón
def test_los_resultados_de_tavily_y_de_las_wikis_llevan_la_fecha_de_hoy():
    """El caso: en tavily, «el próximo eclipse visible en España» salió «12 de agosto de 2026» en noviembre de 2026."""
    texto = IA._resultados_como_texto([{"title": "Eclipse", "url": "https://www.ign.es/eclipse", "content": "El próximo eclipse, el 12 de agosto de 2026."}])
    assert f"HOY ES {time.strftime('%Y-%m-%d')}." in texto and "descarta lo que ya haya pasado" in texto
    wiki = BUS.como_texto(BUS.Resultado(resultados=[{"title": "T", "url": "https://es.wikipedia.org/wiki/T", "dominio": "es.wikipedia.org", "content": "x"}], escalon="wiki"))
    assert "HOY ES " in wiki


@pytest.mark.parametrize("peticion, respuesta_ia, pasada", [
    ("cuándo es el próximo eclipse visible en España", "Según ign.es, será el 12 de agosto de 2026.", dt.date(2026, 8, 12)),
    ("when is the next eclipse", "According to ign.es, on August 12, 2026.", dt.date(2026, 8, 12)),
    ("cuándo es el próximo eclipse visible en España", "Según ign.es, será el 2 de agosto de 2027.", None),             # futura: bien
    ("cuándo sale la próxima actualización de No Man's Sky", "No hay una fecha anunciada; el 2 de noviembre de 2026 salió la 7.13.", None),
    ("cuándo fue el último eclipse", "Fue el 12 de agosto de 2026.", None),                                               # no pedía lo próximo
    ("cuándo es el próximo eclipse", "Será en agosto.", None),                                                            # sin fecha completa
])
def test_lo_proximo_que_ya_ha_pasado(peticion, respuesta_ia, pasada):
    assert BUS.proximo_ya_pasado(peticion, respuesta_ia, HOY) == pasada


# ---------------------------------------------------------------- 2. el aviso de fallo, escrito por el código
NADA_SIN_TAVILY = BUS.Resultado(motivos=["no tienes clave de Tavily", "Wikipedia y las wikis no sirven para datos del momento como precios, noticias, el tiempo o resultados"],
                                sin_tavily=True)
NADA_TAVILY_LIMITE = BUS.Resultado(motivos=["Tavily ha llegado a su límite"])


def test_el_aviso_es_una_frase_breve_sin_hablar_de_claves():
    """P10 (lo pidió el mantenedor): un fallo se dice una vez y breve; lo que falta por configurar se avisa aparte, una vez (aviso_busqueda)."""
    t = BUS.aviso_de_fallo([NADA_SIN_TAVILY])
    assert t == "No he podido buscarlo: Wikipedia y las wikis no sirven para datos del momento como precios, noticias, el tiempo o resultados."
    assert "Tavily" not in t and "lina bienvenida" not in t and "clave" not in t


def test_un_fallo_de_tavily_se_dice_sin_mandar_a_ninguna_parte():
    assert BUS.aviso_de_fallo([NADA_TAVILY_LIMITE]) == "No he podido buscarlo: Tavily ha llegado a su límite."


def test_si_solo_hay_motivos_de_configuracion_se_dice_sin_motivo():
    assert BUS.aviso_de_fallo([BUS.Resultado(motivos=["no tienes clave de Tavily"], sin_tavily=True)]) == "No he podido buscarlo."


@pytest.fixture
def lina(monkeypatch):
    for m in ("sounddevice", "faster_whisper"):
        sys.modules.setdefault(m, MagicMock())
    from lina.nucleo import asistente as A
    a = A.Asistente.__new__(A.Asistente)
    a.ejecutor = MagicMock(pendientes=[])
    a.busquedas_hechas, a.acciones_turno, a.fuente_turno = [NADA_SIN_TAVILY], [("buscar_web", {}, "NO SE HA PODIDO BUSCAR: …")], None
    monkeypatch.setattr(BUS.CL, "obtener", lambda n, *a, **k: "")
    return a


@pytest.mark.parametrize("dice", ["No tengo forma de saberlo ahora.", "Creo que hoy hará sol en Sevilla, unos 24 grados.", ""])
def test_si_nada_dio_resultados_y_no_lo_dice_se_anade_el_motivo(lina, dice):
    """A13: contesta la IA; el código solo comprueba el hecho de que no se encontró nada y, si la respuesta lo calla, añade el motivo real."""
    lina.pregunta_pura = "qué tiempo hará mañana en Sevilla"
    assert lina._aviso_de_fallo_de_busqueda(dice) == (dice + " " + BUS.aviso_de_fallo([NADA_SIN_TAVILY])).strip()


def test_si_buscar_fue_un_rodeo_su_fallo_no_se_anade(lina):
    """P10, caso de la medida de P9: pidió música, se buscó en la web de rodeo y falló; la respuesta ya habla de la música: no se añade el fallo."""
    lina.pregunta_pura = "con una canción de Zarandoy"
    lina.acciones_turno.append(("ejecutar_comando", {"comando": "lina musica poner Zarandoy"}, "código de salida: 3"))
    assert lina._aviso_de_fallo_de_busqueda("No encuentro esa canción.") == "No encuentro esa canción."


@pytest.mark.parametrize("dice", ["No he podido buscarlo: no tienes clave de Tavily.", "No lo he encontrado en ninguna web.", "No puedo confirmarlo ahora mismo."])
def test_si_ya_reconoce_que_no_encontro_nada_no_se_toca(lina, dice):
    lina.pregunta_pura = "qué tiempo hará mañana en Sevilla"
    assert lina._aviso_de_fallo_de_busqueda(dice) == dice


def test_si_no_pedia_nada_actual_la_respuesta_de_la_ia_se_queda(lina):
    """La IA buscó algo que sabía de memoria, la búsqueda falló y lo dice: no se le tapa la respuesta."""
    lina.pregunta_pura = "cuánto mide la torre Eiffel"
    assert lina._aviso_de_fallo_de_busqueda("Mide unos 330 metros (no lo he podido comprobar).") == "Mide unos 330 metros (no lo he podido comprobar)."


def test_si_algo_dio_resultados_no_se_toca(lina):
    lina.pregunta_pura = "qué tiempo hará mañana en Sevilla"
    lina.acciones_turno.append(("leer_web", {"url": "https://aemet.es"}, "CONTENIDO DE LA PÁGINA «x» (aemet.es)."))
    assert lina._aviso_de_fallo_de_busqueda("Según aemet.es, sol.") == "Según aemet.es, sol."


def test_la_fecha_pasada_se_avisa_al_final(lina, monkeypatch):
    lina.pregunta_pura = "cuándo es el próximo eclipse visible en España"
    monkeypatch.setattr(BUS, "proximo_ya_pasado", lambda p, r, hoy=None: dt.date(2026, 8, 12))
    assert lina._avisar_fecha_pasada("Será el 12 de agosto de 2026.").endswith("Ojo: esa fecha ya ha pasado, así que puede que no sea lo próximo.")


# ---------------------------------------------------------------- 3. wikis: tus palabras y un título que lo nombre
def test_la_wikipedia_de_tu_idioma_busca_con_tus_palabras_y_no_con_la_consulta_inglesa():
    pedidas = []

    def get(url, params, headers, timeout):
        pedidas.append((url, params["srsearch"]))
        return respuesta(200, {"query": {"search": [{"title": "Torre Eiffel", "snippet": ""}]}})
    r, _ = BUS.resultados_wiki("Eiffel Tower height", "es", get=get, peticion="cuánto mide la torre Eiffel")
    assert pedidas[0] == ("https://es.wikipedia.org/w/api.php", "mide torre Eiffel") and r[0]["title"] == "Torre Eiffel"


def test_un_titulo_que_no_nombra_lo_buscado_no_vale_aunque_lo_nombre_el_extracto():
    """El caso: «Eiffel Tower height» en la Wikipedia en español dio «Torre de Watkin» y «Torre de Tokio», que mencionan la Eiffel en el extracto."""
    def get(url, params, headers, timeout):
        if "es.wikipedia" in url:
            return respuesta(200, {"query": {"search": [{"title": "Torre de Watkin", "snippet": "más alta que la torre Eiffel"},
                                                        {"title": "Torre de Tokio", "snippet": "inspirada en la torre Eiffel"}]}})
        return respuesta(200, {"query": {"search": [{"title": "Eiffel Tower", "snippet": "330 m"}]}})
    r, _ = BUS.resultados_wiki("Eiffel Tower height", "es", get=get)
    assert [x["title"] for x in r] == ["Eiffel Tower"] and r[0]["dominio"] == "en.wikipedia.org"


def test_la_wiki_del_juego_se_elige_tambien_por_la_peticion():
    assert BUS.wikis_para("creeper", "es", peticion="qué es un creeper en Minecraft")[0]["api"] == "es.minecraft.wiki"


@pytest.mark.parametrize("respuesta_ia, resultados, sin", [
    ("Cuesta 569 euros.", ["Te lo cuenta aquí."], ["569"]),
    ("Cuesta 569 euros y 679 la grande.", ["Desde 569 €."], []),                 # una sale: vale
    ("El euro está a 1,12 dólares.", ["EUR/USD 1.12"], []),                      # separadores distintos
    ("Mide 330 metros.", ["La torre mide 330 m con antenas."], []),
    ("Ganó Verstappen.", ["Ganó Verstappen"], []),                               # sin cifras
])
def test_cifras_sin_respaldo(respuesta_ia, resultados, sin):
    assert BUS.cifras_sin_respaldo(respuesta_ia, resultados) == sin


def test_la_tienda_oficial_de_steam_es_una_atribucion():
    assert BUS.atribuciones_inventadas("Según la tienda oficial de Steam, cuesta 569 euros.", ["movistarplus.es"]) == ["la tienda oficial de Steam"]
    assert BUS.atribuciones_inventadas("Según la tienda oficial de Steam, cuesta 569 euros.", ["store.steampowered.com"]) == []


def test_la_fecha_de_hoy_y_las_cifras_de_la_pregunta_no_cuentan():
    """Banco de pruebas, D3: «¿A qué hora juega hoy el Betis?» contestado con «hoy, 13 de noviembre de 2026» se reintentó por esas cifras, que da Lina."""
    hoy = time.mktime((2026, 11, 13, 1, 30, 0, 0, 0, -1))
    assert BUS.cifras_sin_respaldo("Hoy, 13 de noviembre de 2026, no juega.", ["El Betis descansa esta jornada."], ahora=hoy) == []
    assert BUS.cifras_sin_respaldo("Son las 01:30.", ["x"], ahora=hoy) == []
    assert BUS.cifras_sin_respaldo("La RTX 5070 cuesta 549 dólares.", ["Sin precios."], pregunta="cuál es el precio de la RTX 5070", ahora=hoy) == ["549"]
    assert BUS.cifras_sin_respaldo("La RTX 5070 es de la serie 50.", ["Sin precios."], pregunta="qué es la RTX 5070", ahora=hoy) == ["50"]

