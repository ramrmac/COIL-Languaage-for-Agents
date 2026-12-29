# coil-01: medición

Compara tokens y aciertos de un mismo plan en prosa, JSON y Coil. El porqué y la regla de decisión están en el DOD-018, en la bóveda.

```powershell
python probar.py                                   # pruebas, sin modelos
python medir.py qwen3.5:9b --repeticiones 10       # mide un modelo de Ollama
python medir.py sonnet --repeticiones 5            # mide Claude; gasta cuota del plan
python analizar.py                                 # aplica la regla
python sesiones.py                                 # planes largos en sesiones, con Claude; gasta cuota
python sesiones.py --resumen                       # solo muestra lo ya medido
```

Si se corta, la misma orden sigue donde iba. Para medir desde cero, guarda antes `resultados.jsonl` con otro nombre.

**Ollama:** con `OLLAMA_KV_CACHE_TYPE=q4_0`, `qwen2.5-coder:7b` contesta sin sentido. Se midió con un servidor aparte: `OLLAMA_HOST=127.0.0.1:11500`, `OLLAMA_KV_CACHE_TYPE=f16`, `OLLAMA_NUM_PARALLEL=3`, y `--hilos 3` al medir.

Ajustes: Ollama 0.40.26, temperatura 0.7, semilla igual al número de repetición, sin razonamiento, contexto de 4096. Claude: `sonnet` (claude-sonnet-5-6), sin herramientas, con su razonamiento por defecto.
