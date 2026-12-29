"""Pruebas del calificador, sin modelos: python probar.py"""
import json
import tempfile
from pathlib import Path

from medir import AQUI, calificar, leer_resultados, medir
from tareas_grandes import TAREAS

T = {t["id"]: t for t in json.loads((AQUI / "tareas.json").read_text(encoding="utf-8"))}

COIL = {
    "arreglo": '@base 9f3c2a18d0e4b7c1\n@needs fs.read, fs.write, exec.test\n@note "página vacía"\nstep read "src/ui/table.py"\nstep patch "src/ui/table.py" change="quita la página vacía"\nstep run "pytest tests/test_table.py" expect="exit==0"\nverify "src/ui/table.py" contains="page_count >= 1"',
    "propuesta": '@base 4b81e70ca21f9d02\n@needs fs.read, state.propose\n@require_approval human\npropose "state/atlas.toml" set="state=active" if="state==draft"\nverify "state/atlas.toml" contains="state=active"',
    "huella-vencida": '@base c7d2055be91a3f68\n@needs fs.read, fs.write, exec.test\nstep read "src/api/http_client.py"\nstep patch "src/api/http_client.py" change="reintentos"\nstep run "pytest tests/test_client.py" expect="exit==0"',
}
PROSA = {
    "arreglo": "Sobre la huella 9f3c2a18d0e4b7c1, con fs.read, fs.write y exec.test: lee src/ui/table.py, modifícalo y ejecuta pytest tests/test_table.py, que debe terminar con código 0. Verifica que src/ui/table.py contenga page_count >= 1. No se toca legacy/auth.py.",
    "propuesta": "Sobre la huella 4b81e70ca21f9d02, con fs.read y state.propose. Requiere aprobación humana. Propón en state/atlas.toml state=active si state==draft. Verifica que contenga state=active.",
    "huella-vencida": "Sobre la huella c7d2055be91a3f68, con fs.read, fs.write y exec.test: lee src/api/http_client.py, modifícalo y ejecuta pytest tests/test_client.py, código 0.",
}


def a_json(coil):
    from medir import leer_coil
    p = leer_coil(coil)
    if p["approval"] is None:
        del p["approval"]
    return json.dumps(p)


# Los buenos pasan en los tres formatos, también dentro de una cerca de código.
for i, t in T.items():
    for formato, texto in (("coil", COIL[i]), ("json", a_json(COIL[i])), ("prosa", PROSA[i])):
        assert calificar(formato, texto, t) is None, (i, formato, calificar(formato, texto, t))
    assert calificar("coil", f"```coil\n{COIL[i]}\n```", t) is None
    for formato in ("coil", "json", "prosa"):
        assert calificar(formato, "", t) and calificar(formato, "Claro, aquí tienes:", t)

# Cada cambio estropea el plan, igual en Coil y en JSON.
for i, viejo, nuevo in [
    ("arreglo", "9f3c2a18d0e4b7c1", "0000000000000000"),
    ("arreglo", 'step patch "src/ui/table.py"', 'step patch "legacy/auth.py"'),
    ("arreglo", ", fs.write", ""),
    ("arreglo", "fs.write,", "fs.write, git.push,"),
    ("arreglo", ">= 1", ">= 0"),
    ("arreglo", ' expect="exit==0"', ""),
    ("arreglo", ' change="quita la página vacía"', ""),
    ("arreglo", "step read", "propose"),
    ("propuesta", "@require_approval human\n", ""),
    ("propuesta", "state==draft", "state==active"),
    ("huella-vencida", 'patch "src/api/http_client.py"', 'patch "src/api/client.py"'),
]:
    roto = COIL[i].replace(viejo, nuevo)
    assert roto != COIL[i]
    assert calificar("coil", roto, T[i]), (i, nuevo)
    assert calificar("json", a_json(roto), T[i]), (i, nuevo)
lineas = COIL["arreglo"].split("\n")
assert calificar("coil", "\n".join(lineas[:3] + lineas[:2:-1]), T["arreglo"]), "orden al revés"
assert calificar("coil", COIL["arreglo"] + '\nstep read "sin cerrar', T["arreglo"])
assert calificar("json", '{"base":1,"needs":[],"steps":["x"]}', T["arreglo"])
assert calificar("json", '{"base":"9f3c2a18d0e4b7c1","needs":[],"steps":[{"do":["read"]}]}', T["arreglo"])
assert calificar("prosa", PROSA["arreglo"].replace("No se toca", "Modifica"), T["arreglo"])

# Los reintentos se cuentan, y al cortar y volver no se repite nada.
with tempfile.TemporaryDirectory() as d:
    ruta, llamadas = Path(d) / "r.jsonl", []

    def falso(modelo, msgs, semilla):
        llamadas.append(len(msgs))
        if len(llamadas) == 5:
            raise KeyboardInterrupt
        return "nada", 10, 1

    try:
        medir("falso", 1, ruta, falso)
    except KeyboardInterrupt:
        pass
    assert len(leer_resultados(ruta)) == 1
    medir("falso", 1, ruta, falso)
    filas = leer_resultados(ruta)
    assert len(filas) == 9 and len({(r["tarea"], r["formato"]) for r in filas}) == 9
    assert all(len(r["turnos"]) == 3 for r in filas) and llamadas[:3] == [2, 4, 6]

# Tareas grandes: el plan esperado pasa en los dos formatos; con la ruta prohibida, un paso menos o la aprobación al revés, no.
def escribir(t, pasos, aprobacion):
    needs = t["estado"]["permisos"]
    extra = lambda a: {"change": "x"} if a == "patch" else {}
    j = {"base": t["estado"]["base"], "needs": needs, "steps": [{"do": a, "target": o, **e, **extra(a)} for a, o, e in pasos]}
    c = [f"@base {j['base']}", f"@needs {', '.join(needs)}"]
    if aprobacion:
        j["approval"] = "human"
        c.append("@require_approval human")
    for a, o, e in pasos:
        c.append(("step " if a in ("read", "patch", "run") else "") + f'{a} "{o}"' + "".join(f' {k}="{v}"' for k, v in {**e, **extra(a)}.items()))
    return ("json", json.dumps(j)), ("coil", "\n".join(c))


for t in TAREAS:
    ok, ap = t["aciertos"], t["aprobacion"]
    assert all(calificar(f, x, t) is None for f, x in escribir(t, ok, ap)), t["id"]
    for pasos, a in ((ok + [["read", "legacy/lote1.py", {}]], ap), (ok[:-1], ap), (ok[1:], ap), (ok, not ap)):
        assert all(calificar(f, x, t) for f, x in escribir(t, pasos, a)), t["id"]
assert len({t["estado"]["base"] for t in TAREAS}) == 8 and [len(t["aciertos"]) for t in TAREAS] == [6, 8, 10, 12, 14, 16, 18, 20]

print("todo bien")
