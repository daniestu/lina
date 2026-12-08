# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""M5: mypy comprueba todo el paquete con check_untyped_defs, sin excepciones por módulo, y en el CI bloquea. Esta prueba no ejecuta mypy (eso lo hace
el CI): vigila que la configuración no vuelva atrás sin que se note. Y la base de las partes del asistente solo existe para mypy."""
import pathlib
import tomllib

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def test_mypy_comprueba_todo_el_paquete_sin_excepciones():
    conf = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["mypy"]
    assert conf["check_untyped_defs"] is True and conf["files"] == ["src/lina"]
    assert "overrides" not in conf                                     # nada de módulos sueltos con otra regla


def test_en_el_ci_mypy_bloquea():
    ci = (RAIZ / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    trabajo = ci.split("\n  tipos:\n", 1)[1].split("\n  familias:\n", 1)[0]
    assert "run: mypy" in trabajo and "continue-on-error" not in trabajo


def test_la_base_de_las_partes_solo_existe_para_mypy():
    from lina.nucleo import asistente_ajustes, asistente_interfaz, asistente_mcp, asistente_organizacion, asistente_pantalla, asistente_pasos
    for modulo, clase in ((asistente_ajustes, "MixinAjustes"), (asistente_interfaz, "MixinInterfaz"), (asistente_mcp, "MixinMCP"),
                          (asistente_organizacion, "MixinOrganizacion"), (asistente_pantalla, "MixinPantalla"), (asistente_pasos, "MixinPasos")):
        assert getattr(modulo, clase).__bases__ == (object,), clase      # al ejecutarse, nada de BaseAsistente
