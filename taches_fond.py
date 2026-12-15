"""Exécution d'une analyse en arrière-plan, pour que l'interface reste utilisable pendant le travail de l'IA."""

import os
import sys

import analyse_theses
from moteur_ia import CANCEL, _check_cancel
from analyse_theses import TASKS, compare_theses
from comptes_historique import JOB, JOB_LOCK, RESULTS_DIR


# ---- exécution d'une tâche en arrière-plan ----------------------------------
class _LogStream:
    """Récupère les messages de progression (« morceau 3/11 », pauses...) pour les afficher."""

    def write(self, text):
        for line in str(text).splitlines():
            if line.strip():
                with JOB_LOCK:
                    JOB["log"].append(line.strip())
        try:
            sys.__stderr__.write(text)
        except Exception:
            pass
        return len(text)

    def flush(self):
        pass


def _run_job(task_name: str, paths: list[str], full: bool = False, run_id: int = 0):
    analyse_theses.FULL_MODE = bool(full)  # lecture complète ou rapide (réglage partagé avec analyse_theses.py)
    CANCEL.use(f"job:{run_id}")   # l'arrêt ne touche que CETTE analyse (pas les discussions, pas l'analyse suivante)
    old_stderr = sys.stderr
    sys.stderr = _LogStream()
    try:
        task = TASKS[task_name]
        if task_name == "comparaison":
            result = compare_theses(paths)
            names = "_".join(os.path.splitext(os.path.basename(p))[0][:20] for p in paths[:3])
            filename = "comparaison_" + names + ".txt"
        elif len(paths) == 1:
            result = task["function"](pdf_path=paths[0])
            filename = os.path.splitext(os.path.basename(paths[0]))[0] + task["suffix"]
        else:  # plusieurs documents : on les traite l'un après l'autre
            parts = []
            for k, p in enumerate(paths, 1):
                _check_cancel()
                print(f"Document {k}/{len(paths)} : {os.path.basename(p)}", file=sys.stderr)
                parts.append("===== " + os.path.basename(p) + " =====\n\n" + task["function"](pdf_path=p))
            result = "\n\n\n".join(parts)
            filename = "plusieurs_documents" + task["suffix"]
        os.makedirs(RESULTS_DIR, exist_ok=True)
        saved = os.path.join(RESULTS_DIR, filename)
        with open(saved, "w", encoding="utf-8") as f:
            f.write(result)
        with JOB_LOCK:
            if JOB.get("run") == run_id:  # pas arrêtée entre-temps
                JOB.update(state="done", result=result, title=task["title"], filename=filename, saved=saved, error="")
    except (Exception, SystemExit) as e:
        with JOB_LOCK:
            if JOB.get("run") == run_id:
                JOB.update(state="error", error=str(e) or e.__class__.__name__, result="")
    finally:
        CANCEL.clear()
        sys.stderr = old_stderr
