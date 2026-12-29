# Coil 0.0: lo mínimo que se mide

Sale de los documentos de diciembre de 2026. Es solo lo que hace falta para la medición del DOD-018; no hay programa que lo ejecute.

| Línea | Para qué |
|---|---|
| `@base <huella>` | Estado sobre el que se hizo el plan. Obligatoria |
| `@needs <permiso>, …` | Permisos que usa. Obligatoria |
| `@require_approval human` | Pide aprobación de una persona |
| `@note "<por qué>"` | Lo que no cabe en una regla |
| `step read "<ruta>"` | Leer un archivo |
| `step patch "<ruta>" change="<qué>"` | Cambiar un archivo y decir qué |
| `step run "<orden>" expect="exit==0"` | Ejecutar y decir qué se espera |
| `propose "<ruta>" set="<cambio>" if="<condición>"` | Proponer un cambio de estado |
| `verify "<ruta>" contains="<texto>"` | Comprobar el resultado |

Permiso de cada acción: `read` y `verify`, `fs.read`; `patch`, `fs.write`; `run`, `exec.test`; `propose`, `state.propose`.

Lo que recibe el modelo está en `formatos/`: un archivo por formato, con la misma información y el mismo ejemplo.
