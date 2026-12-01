# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""Ninguna medida puede escribir en tu estado real: toda medida con la Lina de verdad corre en el entorno aislado (nucleo/entorno_medida.py) y, fuera
de él, se niega a empezar. Pruebas generales, no una por medida:
- el código: quien crea un Asistente para medir comprueba antes el entorno, y toda orden de `lina` que mide pasa por él;
- fuera del entorno, `solo_medida()` y los asistentes de las medidas no arrancan (con cualquiera de los hechos que lo delatan);
- la trampa: dentro de un entorno simulado, con una «casa real» falsa, se intenta tocar todo (volumen, música, abrir, terminal, sudo, instalar, tu
  casa, recetas, config, registro) y la casa falsa queda idéntica;
- el padre: qué pasa al hijo (y qué no), qué copia y qué devuelve, y que se para si algo tuyo cambia.
Sin IA, sin red, sin bwrap de verdad y sin tocar nada fuera de las carpetas temporales de las pruebas."""
import ast
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

import lina
from lina.nucleo import entorno_medida as EM
from lina.nucleo import ia as IA
from lina.nucleo import rutas as RUT

SRC = Path(lina.__file__).parent


# ---------------------------------------------------------------- el código
def _llamadas(funcion):
    """[(línea, nombre)] de las llamadas de una función, en orden."""
    salida = []
    for n in ast.walk(funcion):
        if isinstance(n, ast.Call):
            nombre = getattr(n.func, "attr", None) or getattr(n.func, "id", None)
            salida.append((n.lineno, nombre))
    return sorted(salida, key=lambda x: x[0])


def test_quien_crea_un_asistente_para_medir_comprueba_antes_el_entorno():
    """Fuera de asistente.py (donde arranca tu Lina de verdad), cualquier función que cree un Asistente es una medida: tiene que llamar antes a
    exigir_aislado. Vale para las medidas que se escriban mañana."""
    sin_guarda = []
    for archivo in SRC.rglob("*.py"):
        if archivo.name == "asistente.py":
            continue
        for f in ast.walk(ast.parse(archivo.read_text(encoding="utf-8"))):
            if not isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            llamadas = _llamadas(f)
            crea = [linea for linea, n in llamadas if n == "Asistente"]
            guarda = [linea for linea, n in llamadas if n == "exigir_aislado"]
            if crea and not (guarda and min(guarda) < min(crea)):
                sin_guarda.append(f"{archivo.relative_to(SRC)}:{f.name}")
    assert not sin_guarda, f"crean un Asistente sin comprobar antes el entorno aislado: {sin_guarda}"


def test_toda_orden_de_lina_que_mide_va_al_entorno_aislado():
    """Cada orden de `lina` cuyo módulo mide con la Lina de verdad (usa solo_medida o un asistente de medida) está en es_medida."""
    principal = ast.parse((SRC / "__main__.py").read_text(encoding="utf-8"))
    ordenes = {}
    for n in ast.walk(principal):
        if isinstance(n, ast.If) and isinstance(n.test, ast.Compare) and getattr(n.test.left, "id", "") == "orden" \
                and isinstance(n.test.comparators[0], ast.Constant):
            modulos = [a.name for i in n.body if isinstance(i, ast.ImportFrom) for a in i.names]
            ordenes[n.test.comparators[0].value] = modulos
    miden = []
    for orden, modulos in ordenes.items():
        for m in modulos:
            ruta = SRC / "nucleo" / f"{m}.py"
            if ruta.is_file() and ("solo_medida(" in (t := ruta.read_text(encoding="utf-8")) or "._asistente(" in t):
                miden.append(orden)
    assert set(miden) >= {"probar-ia", "probar-ponme", "probar-busqueda"}
    for orden in miden:
        assert EM.es_medida(orden, []) and EM.es_medida(orden, ["3"]), orden
    assert EM.es_medida("probar-voz", ["oye", "ia", "informe.json"]) and EM.es_medida("probar-entorno", [])
    assert not EM.es_medida("probar-ia", ["--help"]) and not EM.es_medida("probar-ia", ["--comparar", "a", "b"])
    assert not EM.es_medida("probar-voz", ["oye", "--en-vivo"]) and not EM.es_medida("config", ["poner"])


# ---------------------------------------------------------------- fuera del entorno, no arranca
def _como_las_pruebas():
    assert EM.motivo_fuera() == "", EM.motivo_fuera()         # la casa de las pruebas es un entorno aislado (conftest.py)


@pytest.mark.parametrize("estropear", ["sin marca", "casa real", "home fuera", "sesion fuera", "bus", "rutas fuera", "marca en la raiz"])
def test_fuera_del_entorno_ninguna_medida_arranca(monkeypatch, tmp_path, estropear):
    _como_las_pruebas()
    if estropear == "sin marca":
        monkeypatch.delenv(EM.MARCA)
    elif estropear == "casa real":
        monkeypatch.setattr(EM, "casa_real", lambda: os.environ["HOME"])
    elif estropear == "home fuera":
        monkeypatch.setenv("HOME", "/opt/fuera-del-entorno")
    elif estropear == "sesion fuera":
        monkeypatch.setenv("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    elif estropear == "bus":
        monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/1000/bus")
    elif estropear == "rutas fuera":
        monkeypatch.setattr(RUT, "DATOS", Path("/opt/fuera-del-entorno/datos"))
    else:
        monkeypatch.setenv(EM.MARCA, "/")
    assert EM.motivo_fuera()
    with pytest.raises(EM.MedidaSinAislar):
        with IA.solo_medida():
            pass
    from lina.nucleo import probar_busqueda as PB
    from lina.nucleo import probar_ponme as PON
    for crear in (PON._asistente, PB._asistente):
        with pytest.raises(EM.MedidaSinAislar):
            crear()
    assert not IA.en_medida()


# ---------------------------------------------------------------- la trampa: dentro, nada sale
def _foto(carpeta):
    return {str(p.relative_to(carpeta)): (p.stat().st_size, p.read_bytes()) for p in Path(carpeta).rglob("*") if p.is_file()}


@pytest.fixture
def real_falsa(monkeypatch):
    """Una «casa real» falsa con datos de Lina, fuera del entorno de las pruebas (junto a su casa, no dentro): lo que la medida no puede tocar."""
    import shutil
    import tempfile
    real = Path(tempfile.mkdtemp(prefix="real-", dir=os.environ["LINA_PRUEBAS_BASE"]))
    for rel, texto in ((".config/lina/config.toml", "[ia]\n"), (".local/share/lina/recetas.json", "[]"), (".local/state/lina/acciones.log", "")):
        (real / rel).parent.mkdir(parents=True, exist_ok=True)
        (real / rel).write_text(texto)
    monkeypatch.setattr(EM, "casa_real", lambda: str(real))
    yield real
    shutil.rmtree(real, ignore_errors=True)


def test_dentro_del_entorno_nada_toca_tu_casa(monkeypatch, real_falsa):
    from lina.nucleo import aislamiento as AIS
    from lina.nucleo import claves as CL
    from lina.nucleo import herramientas as H
    from lina.nucleo import recetas as REC
    antes = _foto(real_falsa)
    monkeypatch.setenv(EM.PREFIJO_CLAVE + "GEMINI", "clave-de-prueba")
    EM.preparar_hijo(poner=monkeypatch.setattr)
    assert CL.obtener("gemini") == "clave-de-prueba" and CL.obtener("gemini_pago") == ""
    assert not any(k.startswith(EM.PREFIJO_CLAVE) for k in os.environ)                 # ninguna orden hereda la clave
    ej = H.Ejecutor(confirmar=False)
    ejecutadas = []
    monkeypatch.setattr(AIS, "disponible", lambda: (True, ""))
    monkeypatch.setattr(H.subprocess, "Popen", lambda orden, **k: ejecutadas.append(orden) or (_ for _ in ()).throw(OSError("sin ejecutar")))
    assert ej.sistema("audio", {"accion": "bajar"}) == EM.NO_DISPONIBLE                    # el volumen (y las ventanas, la red…) no
    assert "no se ha abierto" in ej.lanzar("xdg-open https://example.org") and "no se ha abierto" in ej.abrir_app("firefox")
    for orden, motivo in ((f"touch {real_falsa}/x", "fuera de la carpeta"), ("ls /home", "fuera de la carpeta"), ("sudo true", "administrador"),
                          ("cat /run/user/1000/bus", "fuera de la carpeta"), ("pkexec true", "administrador")):
        assert motivo in ej.ejecutar(orden), orden
    monkeypatch.setattr(H.PRIV, "adaptar", lambda cmd, instalacion: "pkexec " + cmd if "pacman" in cmd else cmd)
    assert "instala" in ej.ejecutar("pacman -S algo")
    assert not ejecutadas
    ej.ejecutar("wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%-")                                # hasta lo inocuo, en la jaula
    assert ejecutadas and ejecutadas[0][0] == "bwrap"
    orden_bwrap = ejecutadas[0]
    assert "--unshare-net" in orden_bwrap and ["--tmpfs", "/tmp"] == orden_bwrap[orden_bwrap.index("--tmpfs"):orden_bwrap.index("--tmpfs") + 2]
    assert any(orden_bwrap[i:i + 2] == ["--tmpfs", os.environ["XDG_RUNTIME_DIR"]] for i in range(len(orden_bwrap)))   # sin la sesión
    with IA.solo_medida():
        assert REC.aprender_pasos("super volumen", [{"herr": "audio", "args": {"accion": "volumen", "valor": "100"}}]) is None
    from lina.nucleo import asistente as A
    assert A.Asistente._controlar_musica(None, "pausa") == EM.NO_DISPONIBLE
    for nombre in ("CONFIG", "DATOS", "ESTADO", "CACHE", "EJECUCION"):                     # lo que se escriba, en la casa del entorno
        assert not str(getattr(RUT, nombre)).startswith(str(real_falsa))
    assert _foto(real_falsa) == antes


def test_fuera_del_entorno_el_hijo_no_se_prepara(monkeypatch):
    monkeypatch.delenv(EM.MARCA)
    with pytest.raises(EM.MedidaSinAislar):
        EM.preparar_hijo(poner=monkeypatch.setattr)


# ---------------------------------------------------------------- el padre
class Vigia:
    def __init__(self, cambios=()):
        self._cambios = list(cambios)

    def empezar(self, salida=print):
        pass

    def cambios(self):
        return self._cambios


@pytest.fixture
def padre(tmp_path, monkeypatch):
    """Tu Lina «real», falsa: config, recetas, gasto y un informe en vivo."""
    cfg, datos, estado = tmp_path / "cfg", tmp_path / "datos", tmp_path / "estado"
    for d in (cfg, datos, estado / "probar-oye"):
        d.mkdir(parents=True)
    (cfg / "config.toml").write_text("[activacion]\nbajada_provisional = 35\n")
    (datos / "recetas.json").write_text('[{"ajuste": "mía"}]')
    (datos / "gasto.json").write_text(json.dumps({"mes": "2026-12", "usd": 1.0, "medidas_usd": 0.5, "llamadas_medida": 3}))
    (estado / "probar-oye" / "informe.json").write_text("{}")
    monkeypatch.setattr(RUT, "CONFIG", cfg)
    monkeypatch.setattr(RUT, "DATOS", datos)
    monkeypatch.setattr(RUT, "ESTADO", estado)
    monkeypatch.setattr(EM, "casa_real", lambda: str(tmp_path / "real"))
    return SimpleNamespace(cfg=cfg, datos=datos, estado=estado)


def test_el_padre_lanza_el_hijo_aislado_y_devuelve_lo_suyo(padre):
    visto = {}

    def hijo(orden, env, cwd, stdin):
        visto.update(orden=orden, env=dict(env))
        casa = Path(env["HOME"])
        visto["config"] = (casa / ".config/lina/config.toml").read_text()
        visto["recetas"] = (casa / ".local/share/lina/recetas.json").exists()
        g = json.loads((casa / ".local/share/lina/gasto.json").read_text())
        g.update(medidas_usd=0.75, llamadas_medida=8, usd=999)                      # lo que gastó la medida (y algo que no debe pasar)
        (casa / ".local/share/lina/gasto.json").write_text(json.dumps(g))
        entrada = Path(orden[-1])
        assert not str(entrada).startswith(str(padre.estado))                       # el informe, copiado dentro: el hijo no lee tu carpeta
        entrada.with_name(entrada.stem + "-ia.json").write_text('{"ia": 1}')
        entrada.with_name(entrada.stem + "-ia.txt").write_text("columna")
        return SimpleNamespace(returncode=0)
    dicho = []
    r = EM.relanzar("probar-voz", ["oye", "ia", str(padre.estado / "probar-oye" / "informe.json")], salida=dicho.append, ejecutar=hijo,
                    obtener=lambda n: {"gemini": "gratis", "gemini_pago": "PAGO", "tavily": "TAV"}.get(n, ""), vigia=Vigia(), volumen=lambda: "0.66")
    assert r == 0
    env, raiz = visto["env"], visto["env"][EM.MARCA]
    for k in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR"):
        assert env[k].startswith(raiz), k
    assert not ({"DBUS_SESSION_BUS_ADDRESS", "DISPLAY", "WAYLAND_DISPLAY"} & set(env))
    assert env[EM.PREFIJO_CLAVE + "GEMINI"] == "gratis" and EM.PREFIJO_CLAVE + "GEMINI_PAGO" not in env and EM.PREFIJO_CLAVE + "TAVILY" not in env
    assert "bajada_provisional = 35" in visto["config"] and not visto["recetas"]       # tu config, copiada; tus recetas, no
    g = json.loads((padre.datos / "gasto.json").read_text())
    assert g["medidas_usd"] == pytest.approx(0.75) and g["llamadas_medida"] == 8 and g["usd"] == 1.0
    assert (padre.estado / "probar-oye" / "informe-ia.txt").read_text() == "columna"
    assert (padre.datos / "recetas.json").read_text() == '[{"ajuste": "mía"}]'
    assert not Path(raiz).exists()                                                   # la carpeta del entorno se borra
    assert any("siguen como estaban" in t for t in dicho)


@pytest.mark.parametrize("que", ["vigia", "volumen", "datos"])
def test_el_padre_se_para_si_algo_tuyo_cambia(padre, que):
    volumenes = iter(["0.66", "0.76" if que == "volumen" else "0.66"])

    def hijo(orden, env, cwd, stdin):
        if que == "datos":
            (padre.datos / "recetas.json").write_text("[]")
        return SimpleNamespace(returncode=0)
    dicho = []
    vigia = Vigia([("unidad:algo.service", "enabled", "masked")] if que == "vigia" else [])
    r = EM.relanzar("probar-ia", ["--solo-gratis"], salida=dicho.append, ejecutar=hijo, obtener=lambda n: "gratis", vigia=vigia,
                    volumen=lambda: next(volumenes))
    assert r == EM.ERROR_VIGIA and any("ME PARO" in t for t in dicho)


def test_las_claves_de_cada_medida():
    assert EM.claves_de("probar-ia", ["--solo-gratis"]) == ("gemini",) and "gemini_pago" in EM.claves_de("probar-ia", [])
    assert EM.claves_de("probar-ponme", []) == ("gemini",) and "gemini_pago" in EM.claves_de("probar-ponme", ["3", "pago"])
    assert "tavily" in EM.claves_de("probar-busqueda", ["tavily"]) and EM.claves_de("probar-busqueda", []) == ("gemini",)
    assert EM.claves_de("probar-voz", ["oye", "ia", "x"]) == ("gemini",)


def test_sin_la_clave_gratuita_no_empieza(padre):
    dicho = []
    assert EM.relanzar("probar-ia", [], salida=dicho.append, ejecutar=lambda *a, **k: pytest.fail("no debía lanzarse"), obtener=lambda n: "",
                       vigia=Vigia(), volumen=lambda: "") == 2


def test_lina_relanza_las_medidas_en_el_entorno(monkeypatch):
    from lina import __main__ as M
    lanzadas = []
    monkeypatch.setattr(EM, "motivo_fuera", lambda: "fuera")
    monkeypatch.setattr(EM, "relanzar", lambda orden, argv: lanzadas.append((orden, list(argv))) or 0)
    for argv in (["probar-ia", "3"], ["probar-ponme", "0"], ["probar-busqueda", "gratis"], ["probar-voz", "oye", "ia", "a.json"], ["probar-entorno"]):
        assert M.main(argv) == 0
    assert [o for o, _ in lanzadas] == ["probar-ia", "probar-ponme", "probar-busqueda", "probar-voz", "probar-entorno"]


def test_varios_informes_se_paran_en_el_primero_que_falla(monkeypatch):
    from lina.nucleo import probar_oye as PO
    from lina.nucleo import probar_oye_ia as PIA
    vistos = []
    monkeypatch.setattr(PIA, "principal_ia", lambda ruta, salida=print: vistos.append(ruta.name) or (3 if ruta.name == "b.json" else 0))
    dicho = []
    assert PO.principal(["ia", "a.json", "b.json", "c.json"], salida=dicho.append) == 3
    assert vistos == ["a.json", "b.json"] and any("no sigo" in t for t in dicho)


def test_las_carpetas_que_cambia_una_medida_siguen_dentro_del_entorno(monkeypatch):
    """probar-busqueda cambia la config y el estado por unos limpios: tienen que quedar dentro del entorno, aunque el /tmp del sistema esté fuera
    (en el entorno de verdad lo está; en las pruebas, no siempre)."""
    import tempfile

    from lina.nucleo import probar_busqueda as PB
    monkeypatch.setattr(tempfile, "tempdir", "/tmp")
    with PB.usuario_nuevo("gratis", obtener_real=lambda n: "x"):
        assert EM.motivo_fuera() == "", EM.motivo_fuera()
