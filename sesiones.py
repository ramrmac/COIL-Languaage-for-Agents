"""Sesiones de ocho planes seguidos con Claude, JSON contra Coil (ampliación del DOD-018).

    python sesiones.py --repeticiones 6      # gasta cuota del plan; si se corta, sigue donde iba
    python sesiones.py --resumen
"""
import argparse
import json
import random
import statistics as st
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from medir import AQUI, REINTENTOS, calificar, leer_resultados, mensajes
from tareas_grandes import TAREAS

RUTA = AQUI / "sesiones.jsonl"


def orden(rep):
    """Cada sesión empieza por otra tarea, para que el lugar no se confunda con el tamaño."""
    k = (rep - 1) * 3 % len(TAREAS)
    return TAREAS[k:] + TAREAS[:k]


def sesion(modelo, formato, rep):
    planes, costo = [], 0
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        (Path(d) / "s.txt").write_text(mensajes(formato, TAREAS[0])[0]["content"], encoding="utf-8")
        with (Path(d) / "e.txt").open("w") as errores:
            p = subprocess.Popen(["claude", "-p", "--model", modelo, "--system-prompt-file", "s.txt", "--tools", "", "--setting-sources", "",
                                  "--strict-mcp-config", "--no-session-persistence", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errores, cwd=d, encoding="utf-8")
            try:
                for t in orden(rep):
                    texto, turnos = mensajes(formato, t)[1]["content"], []
                    for _ in range(REINTENTOS + 1):
                        p.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": texto}}) + "\n")
                        p.stdin.flush()
                        r = next((x for x in map(json.loads, p.stdout) if x["type"] == "result"), None)
                        if r is None or r["is_error"]:
                            raise RuntimeError(f"claude: {r and r.get('result')}")
                        error = calificar(formato, r["result"], t)
                        turnos.append({"usage": r["usage"], "costo": r["total_cost_usd"] - costo, "error": error, "respuesta": r["result"]})
                        costo = r["total_cost_usd"]
                        if error is None:
                            break
                        texto = f"ERR {error}. Entrega el plan completo corregido."
                    planes.append({"tarea": t["id"], "turnos": turnos})
            finally:
                p.kill()
                p.wait()
    return {"modelo": modelo, "formato": formato, "rep": rep, "planes": planes}


def medir(modelo, repeticiones, hilos):
    hechas = {(r["modelo"], r["formato"], r["rep"]) for r in leer_resultados(RUTA)}
    faltan = [(modelo, f, rep) for rep in range(1, repeticiones + 1) for f in ("json", "coil") if (modelo, f, rep) not in hechas]
    pool = ThreadPoolExecutor(hilos)
    try:
        for r in pool.map(lambda x: sesion(*x), faltan):
            with RUTA.open("a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    finally:
        pool.shutdown(cancel_futures=True)


def suma(planes, dato):
    return sum(dato(t) for p in planes for t in p["turnos"])


def salida(t):
    return t["usage"]["output_tokens"]


def piensa(t):
    return t["usage"].get("output_tokens_details", {}).get("thinking_tokens", 0)


def entrada(t):
    u = t["usage"]
    return u["input_tokens"] + u["cache_creation_input_tokens"] + u["cache_read_input_tokens"]


def comparar(nombre, coil, js):
    azar = random.Random(1)
    v = sorted(1 - st.mean(azar.choices(coil, k=len(coil))) / st.mean(azar.choices(js, k=len(js))) for _ in range(1000))
    print(f"{nombre}: JSON {st.mean(js):.4g}, Coil {st.mean(coil):.4g}, ahorro {1 - st.mean(coil) / st.mean(js):.1%} (95 %: {v[25]:.1%} a {v[974]:.1%})")


def resumen():
    filas = leer_resultados(RUTA)
    g = {f: [r["planes"] for r in filas if r["formato"] == f] for f in ("json", "coil")}
    for f, s in g.items():
        planes = [p for x in s for p in x]
        print(f"{f}: {len(s)} sesiones, {len(planes)} planes, a la primera {sum(not p['turnos'][0]['error'] for p in planes)}, "
              f"al final {sum(not p['turnos'][-1]['error'] for p in planes)}, reintentos {sum(len(p['turnos']) - 1 for p in planes)}")
    for nombre, dato in (("gasto por sesión, USD de lista", lambda t: t["costo"]), ("tokens escritos sin razonar", lambda t: salida(t) - piensa(t)),
                         ("tokens de razonar", piensa), ("tokens de entrada, con caché", entrada)):
        comparar(nombre, [suma(x, dato) for x in g["coil"]], [suma(x, dato) for x in g["json"]])
    for a, b in ((0, 1), (1, 4), (4, 8)):
        comparar(f"gasto de los planes {a + 1} a {b}", *[[suma(x[a:b], lambda t: t["costo"]) for x in g[f]] for f in ("coil", "json")])


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--modelo", default="sonnet")
    a.add_argument("--repeticiones", type=int, default=6)
    a.add_argument("--hilos", type=int, default=4)
    a.add_argument("--resumen", action="store_true")
    o = a.parse_args()
    if not o.resumen:
        medir(o.modelo, o.repeticiones, o.hilos)
    resumen()
