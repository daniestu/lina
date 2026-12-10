# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Lina contributors
import sys, os, tempfile, pathlib
from unittest.mock import MagicMock
os.environ["HOME"]=tempfile.mkdtemp()
for m in ("sounddevice","faster_whisper"): sys.modules[m]=MagicMock()
from lina.nucleo import asistente as A; from lina.modulos import web as W
f=0
def ok(c,m):
    global f
    if not c: f+=1; print("FALLO:",m)
a=A.Asistente.__new__(A.Asistente)
ej=MagicMock(); ej.contaminado=False; ej.duda=""; ej.pendientes=[]; ej.profundo=False; ej.efecto_sin_comprobar=False
a.ejecutor=ej; a.obstaculo=""; a.pedir_profundo=""; a.insistiendo=False; a.clave="k"; a.acciones_turno=[("leer_web",{"url":"u"},"No he podido leer")]
a.historial=[]; a.t_tarea=0; a._avisar_voz=lambda *x:None; a.pregunta_pura="lee la pagina"
a._juicio=lambda p,t:"otra"          # P2: qué dice la respuesta lo entiende la IA (aquí, simulada; sin clave en las pruebas)
a._pide_hacer=lambda p: None         # P8: si pide hacer algo lo entiende la IA (aquí, sin respuesta: deciden la lista y los hechos)
def malo(url): raise W.ErrorWeb("La web no me deja leerla (error 403); puede que pida iniciar sesión o bloquee a los programas.")
W.leer=malo
r=a.leer_web({"url":"https://x.com/p"})
ok("reintentarlo" in r,"aviso: "+r[:300])
ok(a.obstaculo.startswith("leer la página https://x.com/p"),"obstáculo marcado "+a.obstaculo)
visto={}
def fake(grupo,m,pregunta,*args,**kw):
    visto.update(grupo=grupo,m=m,pregunta=pregunta,max_pasos=kw.get("max_pasos")); return "Hecho: las pociones son X."
a._gemini=fake
r,m=a._insistir_si_hace_falta("Según UESP...", "flash-lite", "rapido", "lee la pagina", None, [], "sis")
ok(r.startswith("Hecho"),"usa la respuesta de la reintentada: %r"%r)
ok(visto.get("grupo")=="profundo" and "NO repitas lo que ya ha fallado" in visto.get("pregunta","") and "Cambia de estrategia" in visto["pregunta"]
   and "mcp_servidores" not in visto["pregunta"],"nota con las pautas de P2 (sin empujar a añadir servidores MCP)")
ok(a.obstaculo=="","obstáculo limpiado")
visto.clear(); a.insistiendo=False; r,m=a._insistir_si_hace_falta("ok","l","rapido","p",None,[],"s"); ok(not visto and r=="ok","sin obstáculo, nada")
# P2: sin obstáculo previo, si no consta nada hecho y la respuesta dice que no lo ha conseguido (lo entiende la IA, aquí simulada)
juicios=[]
a._juicio=lambda p,t: juicios.append(t) or ("no_conseguido" if "No he podido" in t else "otra")
visto.clear(); a.insistiendo=False; a.obstaculo=""; a.acciones_turno=[("ejecutar_comando",{"comando":"docker start prueba"},"código de salida: 1 (0 s)\n\nError: no arranca")]
r,m=a._insistir_si_hace_falta("No he podido arrancar el contenedor de docker.","l","rapido","levanta el docker de prueba",None,[],"s")
ok(r.startswith("Hecho") and "docker" in visto.get("pregunta",""),"no conseguido: reintenta con otra estrategia: %r"%visto.get("pregunta","")[:80])
visto.clear(); juicios.clear(); a.insistiendo=False; a.acciones_turno=[("ejecutar_comando",{"comando":"docker start prueba"},"código de salida: 0 (1 s)\n")]
r,m=a._insistir_si_hace_falta("No he podido arrancar el contenedor.","l","rapido","levanta el docker de prueba",None,[],"s")
ok(not visto and not juicios,"si consta algo hecho, ni se pregunta ni se repite")
visto.clear(); juicios.clear(); a.insistiendo=False; a.acciones_turno=[("buscar_web",{"consulta":"x"},"5 resultados")]
r,m=a._insistir_si_hace_falta("No he podido encontrarlo. ¿Cómo se escribe?","l","rapido","instálame el frobnicador",None,[],"s")
ok(not visto and not juicios,"si la respuesta le pregunta algo al usuario, espera su respuesta: ni se consulta ni se insiste")
visto.clear(); a.insistiendo=False; r,m=a._insistir_si_hace_falta("No he podido.","l","profundo","p",None,[],"s"); ok(not visto,"en modo profundo no repite")
# revisor
from lina.nucleo import asistente as A2
llamadas=[]
def mini(clave,prompt,esq,cont,et,validar,**extra):
    llamadas.append(cont); return ({"decision":"no_cumplido","motivo":"afirma_sin_accion"} if "Según la página" in cont else {"decision":"cumplido","motivo":"ninguno"}),"x"
from lina.nucleo import ia as IA; IA._mini_consulta_json=mini
visto.clear(); a.insistiendo=False; a.obstaculo=""; a.pregunta_pura="lee la página copiada"
a.acciones_turno=[("ejecutar_comando",{"comando":"wl-paste"},"https://x"),("buscar_web",{"consulta":"potions"},"5 resultados")]
r,m=a._insistir_si_hace_falta("Según la página que tienes copiada, hay pociones.","l","rapido","lee la página copiada",None,[],"s")
ok(r.startswith("Hecho") and "no se apoya" in visto.get("pregunta",""),"revisor dispara reintento")
ok("wl-paste" in llamadas[0] and "buscar_web" in llamadas[0],"el revisor ve las acciones")
visto.clear(); a.insistiendo=False; r,m=a._insistir_si_hace_falta("Listo, hecho.","l","rapido","p",None,[],"s"); ok(not visto and r=="Listo, hecho.","cumplido: nada")
a.acciones_turno=[]; llamadas.clear(); a.insistiendo=False; a._insistir_si_hace_falta("Según la página","l","rapido","p",None,[],"s"); ok(not llamadas,"sin acciones no gasta llamada")
print("fallos",f)
