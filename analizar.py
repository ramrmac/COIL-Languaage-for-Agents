"""Compara Coil con JSON y aplica la regla del DOD-018: python analizar.py"""
import random
import statistics as st

from medir import AQUI, FORMATOS, leer_resultados

filas = leer_resultados(AQUI / "resultados.jsonl")


def total(r):
    return sum(t["entrada"] + t["salida"] for t in r["turnos"])


def ahorro(a, b, fijo=0):
    return 1 - (st.mean(total(r) - fijo * len(r["turnos"]) for r in a) / st.mean(total(r) - fijo * len(r["turnos"]) for r in b))


def intervalo(a, b, fijo=0):
    """95 % por remuestreo, con semilla fija para que se repita."""
    azar = random.Random(1)
    v = sorted(ahorro(azar.choices(a, k=len(a)), azar.choices(b, k=len(b)), fijo) for _ in range(1000))
    return v[25], v[974]


modelos = sorted({r["modelo"] for r in filas})
primeras = {(r["modelo"], r["tarea"], r["formato"]): r["turnos"][0]["entrada"] for r in filas}
fijo = {m: 0 for m in modelos}
if "sonnet" in modelos and len(modelos) > 1:
    # El añadido fijo del programa de Claude es el corte de la recta: tokens de Claude frente a los de un modelo local.
    local = next(m for m in modelos if ":" in m)
    pares = [(primeras[local, t, f], n) for (m, t, f), n in primeras.items() if m == "sonnet"]
    recta = st.linear_regression(*zip(*pares))
    fijo["sonnet"] = recta.intercept
    print(f"añadido fijo de Claude: {recta.intercept:.0f} tokens (pendiente {recta.slope:.2f}, correlación {st.correlation(*zip(*pares)):.3f})")

for m in modelos:
    g = {f: [r for r in filas if r["modelo"] == m and r["formato"] == f] for f in FORMATOS}
    print(f"\n{m}, {len(g['coil'])} por formato")
    for f in FORMATOS:
        print(f"  {f}: total {st.mean(map(total, g[f])):.0f}, primera {sum(not r['turnos'][0]['error'] for r in g[f])}, "
              f"final {sum(not r['turnos'][-1]['error'] for r in g[f])}, instrucciones+pedido {st.mean(r['turnos'][0]['entrada'] for r in g[f]) - fijo[m]:.0f}, "
              f"salida del primer plan {st.mean(r['turnos'][0]['salida'] for r in g[f]):.0f}")
    for nombre, x in (("tal como se midió", 0), ("sin el añadido fijo", fijo[m])):
        if x or nombre == "tal como se midió":
            a, b = intervalo(g["coil"], g["json"], x)
            print(f"  ahorro de Coil frente a JSON, {nombre}: {ahorro(g['coil'], g['json'], x):.1%} (95 %: {a:.1%} a {b:.1%})")
    un = {f: [r["turnos"][0]["salida"] for r in g[f]] for f in FORMATOS}
    print(f"  ahorro solo en el primer plan escrito: {1 - st.mean(un['coil']) / st.mean(un['json']):.1%}")
