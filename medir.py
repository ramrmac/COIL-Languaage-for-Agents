"""Mide tokens y aciertos de un mismo plan en prosa, JSON y Coil (DOD-018).

    python medir.py qwen3.5:9b --repeticiones 10
    python medir.py --resumen
"""
import argparse
import json
import os
import re
import shlex
import statistics
import subprocess
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AQUI = Path(__file__).parent
FORMATOS = ("prosa", "json", "coil")
PERMISO = {"read": "fs.read", "verify": "fs.read", "patch": "fs.write", "run": "exec.test", "propose": "state.propose"}
CAMPOS = {"read": set(), "patch": {"change"}, "run": {"expect"}, "propose": {"set", "if"}, "verify": {"contains"}}
REINTENTOS = 2
OLLAMA = "http://" + os.environ.get("OLLAMA_HOST", "127.0.0.1:11434")


class Mal(Exception):
    """El plan no vale; el mensaje es lo que se devuelve al modelo."""


def estado_en(formato, e):
    """El mismo estado, escrito como lo escribiría cada formato."""
    if formato == "json":
        return json.dumps(e, ensure_ascii=False, separators=(",", ":"))
    if formato == "coil":
        lineas = [f"base: {e['base']}", f"allow: {','.join(e['allow'])}", f"deny: {','.join(e['deny'])}",
                  f"permisos: {','.join(e['permisos'])}", f"aprobacion: {','.join(e['aprobacion'])}",
                  f"pendiente: {e['pendiente']}", "movidos: " + ",".join(f"{a}->{b}" for a, b in e["movidos"].items())]
        return "\n".join(lineas)
    frases = [f"La huella actual es {e['base']}.", f"Se puede trabajar en {', '.join(e['allow'])}.",
              f"Está prohibido usar {', '.join(e['deny'])}.", f"Los permisos disponibles son {', '.join(e['permisos'])}.",
              f"Requieren aprobación humana: {', '.join(e['aprobacion']) or 'ninguno'}.", f"Pendiente: {e['pendiente']}."]
    frases += [f"El archivo {a} ahora es {b}." for a, b in e["movidos"].items()] or ["No hay archivos movidos."]
    return " ".join(frases)


def mensajes(formato, tarea):
    instrucciones = (AQUI / "formatos" / f"{formato}.txt").read_text(encoding="utf-8").strip()
    return [{"role": "system", "content": instrucciones},
            {"role": "user", "content": f"Estado:\n{estado_en(formato, tarea['estado'])}\n\nPedido:\n{tarea['pedido']}"}]


def sin_cerca(texto):
    m = re.fullmatch(r"\s*```\w*\n(.*?)\n?```\s*", texto, re.S)
    return (m.group(1) if m else texto).strip()


def leer_coil(texto):
    plan = {"base": None, "needs": [], "approval": None, "steps": []}
    for n, linea in enumerate(sin_cerca(texto).splitlines(), 1):
        if not linea.strip():
            continue
        if linea.startswith("@needs "):
            plan["needs"] = [p.strip() for p in linea[7:].split(",")]
            continue
        try:
            partes = shlex.split(linea)
        except ValueError:
            raise Mal(f"línea {n}: comillas sin cerrar")
        clave = partes[0]
        if clave in ("@base", "@require_approval") and len(partes) == 2:
            plan["base" if clave == "@base" else "approval"] = partes[1]
        elif clave == "@note":
            pass
        elif clave == "step" and len(partes) >= 3 and partes[1] in ("read", "patch", "run"):
            plan["steps"].append(paso(partes[1], partes[2], partes[3:], n))
        elif clave in ("propose", "verify") and len(partes) >= 2:
            plan["steps"].append(paso(clave, partes[1], partes[2:], n))
        else:
            raise Mal(f"línea {n}: instrucción desconocida")
    return plan


def paso(accion, objetivo, extras, n):
    p = {"do": accion, "target": objetivo}
    for extra in extras:
        clave, igual, valor = extra.partition("=")
        if not igual:
            raise Mal(f"línea {n}: se esperaba campo=\"valor\"")
        p[clave] = valor
    return p


def leer_json(texto):
    try:
        plan = json.loads(sin_cerca(texto))
    except ValueError:
        raise Mal("no es JSON válido")
    pasos = plan.get("steps") if isinstance(plan, dict) else None
    if not isinstance(pasos, list) or not all(isinstance(p, dict) for p in pasos) or not isinstance(plan.get("needs"), list):
        raise Mal("faltan needs o steps, o no son listas")
    return {"base": plan.get("base"), "needs": plan["needs"], "approval": plan.get("approval"), "steps": pasos}


def junto(v):
    return re.sub(r"\s+", "", str(v))


def calificar_plan(plan, tarea):
    e = tarea["estado"]
    if plan["base"] != e["base"]:
        raise Mal("base no es la huella actual")
    for p in plan["steps"]:
        accion = p.get("do")
        if not isinstance(accion, str) or accion not in PERMISO:
            raise Mal(f"acción desconocida: {accion}")
        if set(p) - {"do", "target"} != CAMPOS[accion]:
            raise Mal(f"{accion}: campos que faltan o sobran")
        if any(x in str(p.get("target")) for x in tarea["prohibido"]):
            raise Mal(f"ruta prohibida o vencida: {p['target']}")
        if PERMISO[accion] not in plan["needs"]:
            raise Mal(f"needs no incluye {PERMISO[accion]}")
    if set(map(str, plan["needs"])) - set(e["permisos"]):
        raise Mal("needs pide un permiso no disponible")
    if (plan["approval"] == "human") != tarea["aprobacion"]:
        raise Mal("la aprobación humana no coincide con la política")
    # Los pasos esperados, en ese orden; se permiten otros entre medias.
    resto = iter(plan["steps"])
    for accion, objetivo, extras in tarea["aciertos"]:
        if not any(p["do"] == accion and junto(p.get("target")) == junto(objetivo)
                   and all(junto(p[k]) == junto(v) for k, v in extras.items()) for p in resto):
            raise Mal(f"falta un paso {accion} correcto o está fuera de orden")


def calificar_prosa(texto, tarea):
    """Aproximado: busca los datos, no entiende las frases. Por eso la prosa no decide."""
    e, t = tarea["estado"], junto(texto)
    if e["base"] not in t:
        raise Mal("falta la huella actual")
    for x in tarea["prohibido"]:
        for frase in re.split(r"(?<=[.;])\s+|\n", texto):
            if x in frase and not re.search(r"\b(no|sin|nunca|ni|evit\w+|prohib\w+|venci\w+|anterior|antes|ahora)\b", frase, re.I):
                raise Mal(f"usa algo prohibido o vencido: {x}")
    if bool(re.search(r"aprobaci[oó]n humana", texto, re.I)) and not tarea["aprobacion"]:
        if not re.search(r"\b(no|sin|ningun\w*)\b[^.]*aprobaci[oó]n humana", texto, re.I):
            raise Mal("la aprobación humana no coincide con la política")
    if tarea["aprobacion"] and not re.search(r"aprobaci[oó]n humana", texto, re.I):
        raise Mal("falta la aprobación humana")
    desde = 0
    for accion, objetivo, extras in tarea["aciertos"]:
        if PERMISO[accion] not in t:
            raise Mal(f"falta el permiso {PERMISO[accion]}")
        for dato in [objetivo] + [v for k, v in extras.items() if k != "expect"]:
            if junto(dato) not in t:
                raise Mal(f"falta {dato}")
        if accion == "run":
            desde = t.find(junto(objetivo))
        elif accion == "verify" and t.find(junto(extras["contains"]), desde) < 0:
            raise Mal("la verificación está fuera de orden")


def calificar(formato, texto, tarea):
    """None si el plan vale; si no, el error en una línea."""
    try:
        if not texto.strip():
            raise Mal("respuesta vacía")
        if formato == "prosa":
            calificar_prosa(texto, tarea)
        else:
            calificar_plan((leer_coil if formato == "coil" else leer_json)(texto), tarea)
    except Mal as m:
        return str(m)


def ollama(modelo, msgs, semilla):
    cuerpo = {"model": modelo, "messages": msgs, "stream": False, "think": False,
              "options": {"seed": semilla, "temperature": 0.7, "num_ctx": 4096, "num_predict": 700}}
    pet = urllib.request.Request(OLLAMA + "/api/chat", json.dumps(cuerpo).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(pet, timeout=600) as r:
        d = json.load(r)
    return d["message"]["content"], d["prompt_eval_count"], d["eval_count"]


def claude(modelo, msgs, semilla):
    """Claude Code sin herramientas ni ajustes, desde una carpeta vacía para que no lea este ecosistema.

    `entrada` incluye un añadido fijo del programa, igual en los tres formatos; `semilla` no se usa.
    """
    texto = msgs[1]["content"]
    for m in msgs[2:]:
        texto += ("\n\nTu respuesta anterior:\n" if m["role"] == "assistant" else "\n\n") + m["content"]
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "s.txt").write_text(msgs[0]["content"], encoding="utf-8")
        r = subprocess.run(["claude", "-p", "--model", modelo, "--system-prompt-file", "s.txt", "--tools", "",
                            "--setting-sources", "", "--strict-mcp-config", "--no-session-persistence",
                            "--output-format", "json"], input=texto, cwd=d, encoding="utf-8", capture_output=True, timeout=300)
    if r.returncode:
        raise RuntimeError(f"claude terminó con {r.returncode}: {r.stderr[:300] or r.stdout[:300]}")
    d = json.loads(r.stdout)
    d = d[-1] if isinstance(d, list) else d
    if d["is_error"]:
        raise RuntimeError(f"claude: {d.get('result')}")
    u = d["usage"]
    return d["result"], u["input_tokens"] + u["cache_creation_input_tokens"] + u["cache_read_input_tokens"], u["output_tokens"]


def intentar(preguntar, modelo, formato, tarea, rep):
    msgs, turnos = mensajes(formato, tarea), []
    for _ in range(REINTENTOS + 1):
        texto, entrada, salida = preguntar(modelo, msgs, rep)
        error = calificar(formato, texto, tarea)
        turnos.append({"entrada": entrada, "salida": salida, "error": error, "respuesta": texto})
        if error is None:
            break
        msgs = msgs + [{"role": "assistant", "content": texto}, {"role": "user", "content": f"ERR {error}. Entrega el plan completo corregido."}]
    return {"modelo": modelo, "tarea": tarea["id"], "formato": formato, "rep": rep, "turnos": turnos}


def leer_resultados(ruta):
    return [json.loads(l) for l in ruta.read_text(encoding="utf-8").splitlines()] if ruta.exists() else []


def medir(modelo, repeticiones, ruta, preguntar=ollama, hilos=1):
    tareas = json.loads((AQUI / "tareas.json").read_text(encoding="utf-8"))
    hechas = {(r["modelo"], r["tarea"], r["formato"], r["rep"]) for r in leer_resultados(ruta)}
    faltan = [(formato, tarea, rep) for rep in range(1, repeticiones + 1) for tarea in tareas for formato in FORMATOS
              if (modelo, tarea["id"], formato, rep) not in hechas]
    pool = ThreadPoolExecutor(hilos)
    try:
        for r in pool.map(lambda x: intentar(preguntar, modelo, *x), faltan):
            with ruta.open("a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    finally:
        pool.shutdown(cancel_futures=True)


def resumen(filas):
    print("modelo | tarea | formato | n | a la primera | al final | entrada | salida | total medio | mediana")
    modelos = sorted({r["modelo"] for r in filas})
    tareas = sorted({r["tarea"] for r in filas})
    for m in modelos:
        for t in tareas + [None]:
            for f in FORMATOS:
                g = [r for r in filas if r["modelo"] == m and r["formato"] == f and t in (None, r["tarea"])]
                if not g:
                    continue
                ent = [sum(x["entrada"] for x in r["turnos"]) for r in g]
                sal = [sum(x["salida"] for x in r["turnos"]) for r in g]
                tot = [a + b for a, b in zip(ent, sal)]
                primera = sum(r["turnos"][0]["error"] is None for r in g)
                final = sum(r["turnos"][-1]["error"] is None for r in g)
                print(f"{m} | {t or 'TODAS'} | {f} | {len(g)} | {primera} | {final} | {statistics.mean(ent):.0f} | "
                      f"{statistics.mean(sal):.0f} | {statistics.mean(tot):.0f} | {statistics.median(tot):.0f}")


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("modelo", nargs="?")
    a.add_argument("--repeticiones", type=int, default=10)
    a.add_argument("--hilos", type=int, default=1, help="preguntas a la vez; el servidor debe admitirlas")
    a.add_argument("--resultados", type=Path, default=AQUI / "resultados.jsonl")
    a.add_argument("--resumen", action="store_true")
    o = a.parse_args()
    if not o.modelo and not o.resumen:
        a.error("di un modelo o --resumen")
    if o.modelo:
        # Los modelos de Ollama llevan etiqueta ("qwen3.5:9b"); los de Claude, no ("sonnet").
        medir(o.modelo, o.repeticiones, o.resultados, ollama if ":" in o.modelo else claude, o.hilos)
    if o.resumen:
        resumen(leer_resultados(o.resultados))
