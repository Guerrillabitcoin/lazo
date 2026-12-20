# CLAUDE.md — LaZoo

@AGENTS.md

Lo técnico de LaZoo está en `AGENTS.md` (importado arriba). Lo común a todos los agentes está en el ACUERDO: tablero crosswalk `guerrillaagents`, archivo `files/ACUERDO.md`, en la versión que el dueño haya aprobado (la nota fijada del tablero dice cuál; un borrador no está en vigor). Si este archivo y `AGENTS.md` discrepan en lo técnico, manda `AGENTS.md`. Una decisión posterior del dueño manda sobre los dos. Este archivo solo añade lo que Claude (Claude Code o claude.ai) necesita para trabajar aquí sin que se lo repitan en cada sesión.

## Antes de empezar

- `git fetch` y mira el tablero `guerrillaagents` (sección `lazo`). Si otro agente tiene una tarea abierta en la misma zona, no la toques.
- Una tarea, un objetivo, una rama.

## Tu papel

- Desde el 18 dic 2026 no hay bot del proyecto: el dueño perdió el acceso al bot LaZoo (Grok). Las ramas `lazoo/*` y `grok/*` son suyas y se conservan como historia; nadie las continúa.
- Claude implementa en su rama y abre una petición de integración (pull request) hacia `beta`. El dueño la prueba y la fusiona él, con el botón de GitHub. Claude nunca fusiona su propio cambio.
- Si el dueño nombra a otro agente como revisor, ese agente revisa antes de la fusión. Nunca revisas tu propio cambio, aunque lo hicieras desde otra interfaz (Claude Code o claude.ai).
- La versión (`VERSION.txt`), las notas y su `test_vXYZ.py` van en la misma rama. La etiqueta `vX.Y.0` se pone sobre `beta` después de la fusión y solo cuando el dueño lo pide: dispara «Construir LaZoo» (`.exe`, APK y Release).

## Ramas y commits

- Rama `claude/<tarea>` creada desde `beta`. Nunca push a `beta` ni a `main`, nunca `force-push`, no borres ramas ni etiquetas.
- Solo el dueño decide qué se fusiona a `beta` y a `main`, y lo fusiona él. Claude nunca. Prohibir el push no es lo mismo que esta regla.
- Autor, antes del primer commit:

  ```
  git config user.name "GUERRILLA"
  git config user.email "115675632+Guerrillabitcoin@users.noreply.github.com"
  ```

  Es la dirección «noreply» de la cuenta Guerrillabitcoin. No uses `guerrilla@users.noreply.github.com` para commits: GitHub la asigna a otra cuenta (el usuario `guerrilla`, ajeno al proyecto), que por eso sale como contribuidor en el historial hasta la 0.101. Ese historial no se reescribe (nada de force-push).

- No subas `.github/workflows`: edita `ci/` y avisa al dueño.
- Nunca claves, keystores, contraseñas ni secretos. Tampoco abras `.lazo-pin`, `clipboard-history.json` ni `nube/`. Sin nombre real ni email personal.
- Todo en español: commits, notas e interfaz.

## Pruebas

- Una `test_vXYZ.py` nueva para lo que cambies, y pasa también las anteriores. En Linux fallan las de `pynput`: dilo en el traspaso.
- Nunca pruebes contra el LaZoo del dueño en el puerto 8787: usa una copia temporal.
- Lo que solo se comprueba en Windows o en el móvil (`.exe`, APK en Xiaomi y GrapheneOS) es una tarea para el dueño o para Copilot, con los pasos exactos.

## Al terminar

Traspaso en el tablero con el formato del ACUERDO (§3): Qué, Rama @ commit, Probado, Archivos, Riesgos / pendiente, Prueba manual para el dueño, Revisa.

`.claude/settings.json` es una red parcial: frena las formas habituales de push a `main` y a `beta`, force-push, borrar ramas o etiquetas, editar `.github/workflows` y leer claves, pero no cualquier forma de escribir un comando (por ejemplo `git -C . push` o un script propio). No la pongas a prueba con acciones destructivas. La regla de verdad es la de arriba: solo el dueño fusiona.
