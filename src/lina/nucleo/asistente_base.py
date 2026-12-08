# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
"""M5: lo que las partes del asistente (asistente_ajustes, _interfaz, _mcp, _organizacion, _pantalla, _pasos) usan del Asistente completo, declarado
en un solo sitio para que mypy pueda comprobarlas. Solo existe para mypy: cada parte hereda de BaseAsistente bajo TYPE_CHECKING y de `object` al
ejecutarse, así que no cambia nada de lo que hace Lina. Lo de verdad (valores, código) está en asistente.py y en cada parte."""
import re
from typing import Any, ClassVar

from lina.nucleo import herramientas as H


class BaseAsistente:
    # --- estado (lo crea Asistente.__init__ o lo pone cada petición; TareaActual da los valores de partida)
    ejecutor: H.Ejecutor
    historial: list[dict]
    contexto: dict
    titulo: str
    pregunta_pura: str
    modo_privado: bool
    origen_voz_libre: bool
    acciones_turno: Any
    busquedas_turno: int
    fuentes_turno: dict
    max_busquedas: int
    insistiendo: bool
    turno_aceptado: bool
    mcp: Any

    # --- constantes de clase de Asistente
    _NO_AJUSTE: ClassVar[re.Pattern]
    _VERBO_INICIAL_POR_IDIOMA: ClassVar[dict]

    # --- métodos de Asistente
    def avisar(self, texto) -> Any: ...
    def en_juego(self) -> Any: ...
    def nueva_tarea(self) -> Any: ...
    def _claves(self, modo) -> Any: ...
    def _gemini(self, modo_claves, modelo, *args, **kwargs) -> Any: ...
    def _hablar(self, texto, voz=None, tipo="normal", vigente=None, al_empezar=None) -> Any: ...
    def _continuar_peticion(self, peticion, motivo, profundidad, reiniciar=False, origen=None) -> Any: ...
    def _frase_sin_comprobar(self) -> Any: ...
    def _generalizar_receta(self, peticion, orden) -> Any: ...
    def ejecutar_herramienta(self, nombre, args) -> Any: ...
    def revisar_respuesta(self, texto) -> Any: ...

    # --- métodos de una parte que usa otra
    def _cumplida_por_hechos(self) -> Any: ...                                     # asistente_interfaz
    def _peticion_de_receta(self) -> Any: ...                                      # asistente_interfaz
    def _permiso_de_capturas(self) -> Any: ...                                     # asistente_pantalla
    def _motivo_sin_pantalla(self, titulo=None, clase=None) -> Any: ...            # asistente_pantalla
