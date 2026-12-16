"""Serveur web local : reçoit les clics de l'interface (page.html) et appelle la bonne fonctionnalité."""

import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote, urlparse

from prompts import MAX_THESES
from moteur_ia import CANCEL, LOCAL_KEY, PERF, describe_key, get_engine, local_label, local_size, set_engine
from lecture_pdf import extract_text_from_pdf
from analyse_theses import TASKS, split_text
from comptes_historique import (
    DATA_EXT, EMAIL_RE, HISTORY_LOCK, JOB, JOB_LOCK, LIB_DIR, LOCAL, LOCAL_LOCK, MAX_UPLOAD, RESULTS_DIR,
    SESSIONS, UPLOADS, _current_key, _display_name, _fails, _file_info, _hash_password, _load_accounts,
    _load_history, _password_ok, _prepare_local, _save_accounts, _save_history, _save_to_library,
)
from taches_fond import _run_job
from outils_recherche import _fold, other_key_save, src_keys_save, src_status
from recherche_articles import search_papers, similar_papers
from indicateurs import author_indicators, format_author_indicators, indicator_query, indicators_reply
from veille import papers_synthesis, veille_add, veille_check, veille_delete, veille_list
from parametres import requests
from chat_ia import EMINES_ANSWER, IDENTITY_ANSWER, is_emines_question, is_identity_question
from chat_ia import (
    CHAT_CHUNKS, DATA_CACHE, MODE_PROMPTS, _fallback_title, chat_answer, make_title, summarize_data_file,
)
from theses_emines import (
    THESES_DIR, _lead_text_from_files, _migrate_kinds, _thesis_load, thesis_check, thesis_delete, thesis_file_path, thesis_reindex,
    thesis_save_pdf, thesis_search, thesis_status,
)
from questions_auteurs import (
    _RESEARCH_RE, _author_query, _wants_thesis_check, author_lookup, author_lookup_result, format_thesis_reply, web_context,
    invents_about, is_strong_person_question, looks_like_name, article_redirect, wants_article_list,
)
from parametres import HERE

# La page de l'interface (HTML + CSS + JavaScript) et ses images sont dans le dossier « interface ».
INTERFACE_DIR = os.path.join(HERE, "interface")
with open(os.path.join(INTERFACE_DIR, "page.html"), encoding="utf-8") as _f:
    PAGE_HTML = _f.read()
ASSETS = {  # nom du fichier image/vidéo -> type envoyé au navigateur
    "pergola.jpg": "image/jpeg",
    "logo_emines.png": "image/png",
    "logo_um6p.png": "image/png",
    "intro.mp4": "video/mp4",
}


class _Handler(BaseHTTPRequestHandler):
    server_version = "U-Research"

    def log_message(self, *args):
        pass

    # outils
    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict, cookie: str | None = None):
        extra = {"Set-Cookie": cookie} if cookie else None
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", extra)

    def _hosts(self) -> set[str]:
        port = self.server.server_port
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _safe_origin(self) -> bool:
        if self.headers.get("Host", "") not in self._hosts():
            return False
        origin = self.headers.get("Origin")
        return not origin or origin in {f"http://{h}" for h in self._hosts()}

    def _asset(self, name: str):
        mime = ASSETS.get(name)
        if not mime:
            return self._json(404, {"error": "Ressource introuvable."})
        with open(os.path.join(INTERFACE_DIR, "images", name), "rb") as f:
            data = f.read()
        info = (mime, name)
        rng = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", "") or "")
        if rng and (rng.group(1) or rng.group(2)):  # la vidéo demande parfois seulement un morceau
            start = int(rng.group(1)) if rng.group(1) else max(len(data) - int(rng.group(2)), 0)
            end = min(int(rng.group(2)), len(data) - 1) if rng.group(1) and rng.group(2) else len(data) - 1
            if start > end:
                return self._send(416, b"", info[0], {"Content-Range": f"bytes */{len(data)}"})
            return self._send(206, data[start:end + 1], info[0],
                              {"Content-Range": f"bytes {start}-{end}/{len(data)}", "Accept-Ranges": "bytes"})
        self._send(200, data, info[0], {"Accept-Ranges": "bytes", "Cache-Control": "max-age=3600"})

    def _user(self) -> str | None:
        """Utilisateur connecté (jeton de session envoyé par le navigateur), ou None : la page de connexion s'affiche."""
        for part in self.headers.get("Cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == "ur_session":
                return SESSIONS.get(value)
        return None

    def _body_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 1_000_000:
            return {}
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return {}

    def _login_cookie(self, email: str) -> str:
        token = secrets.token_urlsafe(32)
        SESSIONS[token] = email
        return f"ur_session={token}; HttpOnly; SameSite=Strict; Path=/"

    # GET
    def do_GET(self):
        if not self._safe_origin():
            return self._json(403, {"error": "Accès refusé."})
        path = urlparse(self.path).path
        if path == "/":
            return self._send(200, PAGE_HTML.encode("utf-8"), "text/html; charset=utf-8")
        if path == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")
        if path.startswith("/assets/"):
            return self._asset(path[len("/assets/"):])
        if path == "/api/me":
            email = self._user()
            key = _current_key()
            return self._json(200, {"logged": bool(email), "email": email or "", "engine": get_engine(), "model": local_size(),
                                    "name": _display_name(email or ""),
                                    "key": describe_key(key) if (email and key) else ""})
        if path == "/api/engine":
            if not self._user():
                return self._json(401, {"error": "Connexion requise."})
            with LOCAL_LOCK:
                return self._json(200, dict(LOCAL, engine=get_engine(), model=local_size(), label=local_label(), perf=dict(PERF)))
        if path == "/api/status":
            if not self._user():
                return self._json(401, {"error": "Connexion requise."})
            with JOB_LOCK:
                data = dict(JOB, log=JOB["log"][-60:])
            return self._json(200, data)
        if path == "/api/library":
            if not self._user():
                return self._json(401, {"error": "Connexion requise."})
            return self._library()
        if path == "/api/library/file":   # rouvrir un document déjà envoyé à l'agent (reste dans la Bibliothèque)
            if not self._user():
                return self._json(401, {"error": "Connexion requise."})
            name = os.path.basename(unquote(urlparse(self.path).query.partition("name=")[2]))
            p = os.path.join(LIB_DIR, name)
            if not name or not os.path.isfile(p) or not name.lower().endswith(".pdf"):
                return self._json(404, {"error": "Document introuvable : il a peut-être été supprimé de la Bibliothèque."})
            with open(p, "rb") as f:
                body = f.read()
            return self._send(200, body, "application/pdf", {"Content-Disposition": "inline; filename*=UTF-8''" + quote(name)})
        if path == "/api/library/result":
            if not self._user():
                return self._json(401, {"error": "Connexion requise."})
            return self._library_result(urlparse(self.path).query.partition("name=")[2])
        if path == "/api/sources":
            if not self._user():
                return self._json(401, {"error": "Connexion requise."})
            return self._json(200, src_status())
        if path == "/api/theses":
            if not self._user():
                return self._json(401, {"error": "Connexion requise."})
            return self._json(200, thesis_status())
        if path == "/api/theses/file":   # « Voir » : ouvrir une thèse ou un article EMINES déposé sur cet ordinateur
            if not self._user():
                return self._json(401, {"error": "Connexion requise."})
            key = unquote(urlparse(self.path).query.partition("name=")[2])
            try:
                p = thesis_file_path(key)
            except ValueError as e:
                return self._json(404, {"error": str(e)})
            with open(p, "rb") as f:
                body = f.read()
            return self._send(200, body, "application/pdf", {"Content-Disposition": "inline; filename*=UTF-8''" + quote(os.path.basename(p))})
        if path == "/api/veille":
            email = self._user()
            if not email:
                return self._json(401, {"error": "Connexion requise."})
            return self._json(200, {"topics": veille_list(email)})
        if path == "/api/convs":
            email = self._user()
            if not email:
                return self._json(401, {"error": "Connexion requise."})
            convs = _load_history().get(email, [])
            return self._json(200, {"convs": sorted(convs, key=lambda c: c.get("updated", 0), reverse=True)})
        self._json(404, {"error": "Page introuvable."})

    # POST
    def do_POST(self):
        if not self._safe_origin():
            return self._json(403, {"error": "Accès refusé."})
        path = urlparse(self.path).path
        if path == "/api/shutdown":  # une nouvelle version du programme demande à l'ancienne de s'arrêter
            self._json(200, {"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        if path == "/api/login":
            return self._login()
        if path == "/api/register":
            return self._register()
        if path == "/api/logout":
            for part in self.headers.get("Cookie", "").split(";"):
                name, _, value = part.strip().partition("=")
                if name == "ur_session":
                    SESSIONS.pop(value, None)
            return self._json(200, {"ok": True}, "ur_session=; Max-Age=0; Path=/")
        if not self._user():
            return self._json(401, {"error": "Connexion requise."})
        if path == "/api/cancel":
            data = self._body_json()
            conv_id = re.sub(r"[^\w\-]", "", str(data.get("conv", "")))[:60]
            if data.get("scope") == "chat" and conv_id:
                CANCEL.set("chat:" + conv_id)
            else:  # analyse : arrêt IMMÉDIAT pour l'utilisateur ; le travail en cours est coupé et son résultat ignoré
                with JOB_LOCK:
                    run_id = JOB.get("run", 0)
                    if JOB["state"] == "running":
                        JOB.update(state="error", error="Analyse arrêtée à votre demande.", result="", run=run_id + 1)
                CANCEL.set(f"job:{run_id}")
            return self._json(200, {"ok": True})
        if path == "/api/engine":
            return self._set_engine()
        if path == "/api/upload":
            return self._upload()
        if path == "/api/run":
            return self._run()
        if path == "/api/chat":
            return self._chat()
        if path == "/api/conv/save":
            return self._conv_save()
        if path == "/api/conv/title":
            data = self._body_json()
            msgs = [{"role": "assistant" if m.get("role") == "assistant" else "user", "content": str(m.get("content", ""))[:1500],
                     "files": [str(f)[:80] for f in (m.get("files") or [])[:3]] if isinstance(m.get("files"), list) else []}
                    for m in (data.get("messages") if isinstance(data.get("messages"), list) else [])[-10:] if isinstance(m, dict)]
            if not msgs:
                return self._json(400, {"error": "Discussion vide."})
            busy = JOB.get("state") == "running"
            return self._json(200, {"title": _fallback_title(msgs) if busy else make_title(msgs)})
        if path == "/api/conv/delete":
            return self._conv_delete()
        if path == "/api/library/delete":
            return self._library_delete()
        if path.startswith(("/api/theses/", "/api/papers/", "/api/veille/", "/api/sources", "/api/indicators")):
            return self._science(path)
        self._json(404, {"error": "Page introuvable."})

    def _login(self):
        data = self._body_json()
        email = str(data.get("email", "")).strip().lower()
        password = str(data.get("password", ""))
        if not EMAIL_RE.fullmatch(email):
            return self._json(400, {"error": "Utilisez votre adresse e-mail UM6P (votre.nom@um6p.ma)."})
        accounts = _load_accounts()
        if email not in accounts:
            return self._json(200, {"status": "new"})
        count, first = _fails.get(email, [0, time.time()])
        if time.time() - first > 60:
            count, first = 0, time.time()
        if count >= 5:
            return self._json(429, {"error": "Trop de tentatives : attendez une minute avant de réessayer."})
        acc = accounts[email]
        if _password_ok(password, acc["salt"], acc["hash"]):
            _fails.pop(email, None)
            return self._json(200, {"status": "ok"}, self._login_cookie(email))
        _fails[email] = [count + 1, first]
        self._json(401, {"error": "E-mail ou mot de passe incorrect."})

    def _register(self):
        data = self._body_json()
        email = str(data.get("email", "")).strip().lower()
        password = str(data.get("password", ""))
        if not EMAIL_RE.fullmatch(email):
            return self._json(400, {"error": "Utilisez votre adresse e-mail UM6P (votre.nom@um6p.ma)."})
        if len(password) < 8:
            return self._json(400, {"error": "Le mot de passe doit contenir au moins 8 caractères."})
        if password != str(data.get("confirm", "")):
            return self._json(400, {"error": "Les deux mots de passe ne sont pas identiques."})
        accounts = _load_accounts()
        if email in accounts:
            return self._json(400, {"error": "Ce compte existe déjà : connectez-vous."})
        salt, digest = _hash_password(password)
        accounts[email] = {"salt": salt, "hash": digest}
        _save_accounts(accounts)
        self._json(200, {"ok": True}, self._login_cookie(email))

    def _set_engine(self):
        set_engine("local")
        with LOCAL_LOCK:
            if LOCAL["state"] != "working":
                LOCAL.update(state="working", message="Préparation de " + local_label() + "...", pct=0)
                threading.Thread(target=_prepare_local, daemon=True).start()
        self._json(200, {"ok": True, "engine": "local", "model": local_size(), "key": describe_key(LOCAL_KEY)})

    def _upload(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_UPLOAD:
            return self._json(400, {"error": "Fichier vide ou trop gros (100 Mo maximum)."})
        raw = self.rfile.read(length)
        name = os.path.basename(unquote(self.headers.get("X-Filename", "document.pdf")))
        name = re.sub(r"[^\w.\- ()]", "_", name) or "document.pdf"
        low = name.lower()
        if low.endswith(DATA_EXT):
            if low.endswith(".xlsx") and not raw.startswith(b"PK"):
                return self._json(400, {"error": "Ce fichier n'est pas un classeur Excel valide."})
            if low.endswith(".xls") and not raw.startswith(b"\xd0\xcf\x11\xe0"):
                return self._json(400, {"error": "Ce fichier n'est pas un classeur Excel valide."})
        else:
            if not low.endswith(".pdf"):
                name += ".pdf"
            if not raw.startswith(b"%PDF"):
                return self._json(400, {"error": "Formats acceptés : PDF (thèses, articles), CSV ou Excel (données)."})
        info = _file_info(_save_to_library(name, raw))
        self._json(200, info)

    def _library(self):
        docs = []
        if os.path.isdir(LIB_DIR):
            for f in os.listdir(LIB_DIR):
                p = os.path.join(LIB_DIR, f)
                if os.path.isfile(p) and (f.lower().endswith(".pdf") or f.lower().endswith(DATA_EXT)):
                    docs.append(_file_info(p))
        results = []
        if os.path.isdir(RESULTS_DIR):
            for f in os.listdir(RESULTS_DIR):
                p = os.path.join(RESULTS_DIR, f)
                if os.path.isfile(p) and f.lower().endswith(".txt"):
                    st = os.stat(p)
                    results.append({"name": f, "size": st.st_size, "date": st.st_mtime})
        self._json(200, {"docs": sorted(docs, key=lambda d: -d["date"]), "results": sorted(results, key=lambda d: -d["date"])})

    def _library_result(self, name: str):
        name = os.path.basename(unquote(name))
        p = os.path.join(RESULTS_DIR, name)
        if not os.path.isfile(p):
            return self._json(404, {"error": "Résultat introuvable."})
        with open(p, encoding="utf-8", errors="replace") as f:
            self._json(200, {"name": name, "content": f.read()})

    def _library_delete(self):
        data = self._body_json()
        if data.get("kind") == "result":
            p = os.path.join(RESULTS_DIR, os.path.basename(str(data.get("name", ""))))
        else:
            p = UPLOADS.get(str(data.get("id", "")), "")
            if not p or os.path.dirname(os.path.abspath(p)) != os.path.abspath(LIB_DIR):
                return self._json(404, {"error": "Document introuvable."})
        try:
            os.remove(p)
        except OSError:
            return self._json(404, {"error": "Fichier introuvable."})
        for fid in [k for k, v in UPLOADS.items() if v == p]:
            UPLOADS.pop(fid, None)
            CHAT_CHUNKS.pop(fid, None)
            DATA_CACHE.pop(fid, None)
        self._json(200, {"ok": True})

    def _conv_save(self):
        data = self._body_json()
        cid = str(data.get("id", ""))
        msgs = data.get("messages")
        if not re.fullmatch(r"[A-Za-z0-9-]{6,40}", cid) or not isinstance(msgs, list):
            return self._json(400, {"error": "Conversation invalide."})
        clean = []
        for m in msgs[-200:]:
            if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str):
                item = {"role": m["role"], "content": m["content"][:120000]}
                if isinstance(m.get("files"), list):
                    item["files"] = [str(f)[:120] for f in m["files"][:MAX_THESES]]
                if isinstance(m.get("filename"), str):
                    item["filename"] = m["filename"][:150]
                if m.get("err") is True:
                    item["err"] = True
                if m.get("chat") is True:
                    item["chat"] = True  # réponse du chat (bouton « Relancer »)
                if isinstance(m.get("sci"), dict):   # bouton « Ouvrir la Recherche scientifique » (champs pré-remplis)
                    item["sci"] = {k: str(m["sci"].get(k, ""))[:150] for k in ("query", "institution", "year_from", "year_to")}
                clean.append(item)
        email = self._user()
        with HISTORY_LOCK:
            hist = _load_history()
            convs = [c for c in hist.get(email, []) if c.get("id") != cid]
            mode = data.get("mode") if data.get("mode") in MODE_PROMPTS else None
            ctx = data.get("ctx") if isinstance(data.get("ctx"), int) and 0 <= data.get("ctx") <= len(clean) else 0
            convs.append({"id": cid, "title": str(data.get("title", "Conversation"))[:80] or "Conversation",
                          "mode": mode, "ctx": ctx, "messages": clean, "updated": time.time()})
            hist[email] = sorted(convs, key=lambda c: c["updated"], reverse=True)[:100]
            _save_history(hist)
        self._json(200, {"ok": True})

    def _conv_delete(self):
        cid = str(self._body_json().get("id", ""))
        email = self._user()
        with HISTORY_LOCK:
            hist = _load_history()
            hist[email] = [c for c in hist.get(email, []) if c.get("id") != cid]
            _save_history(hist)
        self._json(200, {"ok": True})

    def _science(self, path):
        email = self._user()
        try:
            if path == "/api/theses/upload":
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0 or length > MAX_UPLOAD:
                    return self._json(400, {"error": "Fichier vide ou trop gros (100 Mo maximum)."})
                raw = self.rfile.read(length)
                if b"%PDF" not in raw[:1024]:
                    return self._json(400, {"error": "Ce fichier n'est pas un PDF : seuls les fichiers PDF sont acceptés ici."})
                name = os.path.basename(unquote(self.headers.get("X-Filename", "these.pdf")))
                name = re.sub(r"[^\w.\- ()]", "_", name) or "these.pdf"
                if not name.lower().endswith(".pdf"):
                    name += ".pdf"
                kind = "article" if self.headers.get("X-Kind", "") == "article" else "these"  # « Ajouter des articles » ou « Ajouter des thèses »
                saved = thesis_save_pdf(name, raw, kind)
                thesis_reindex()
                return self._json(200, {"name": saved})
            data = self._body_json()
            if path == "/api/theses/reindex":
                thesis_reindex()
                return self._json(200, {"ok": True})
            if path == "/api/theses/delete":
                thesis_delete(str(data.get("name", "")))
                return self._json(200, {"ok": True})
            if path == "/api/theses/search":
                return self._json(200, {"hits": thesis_search(str(data.get("query", ""))[:1500])})
            if path == "/api/theses/check":
                return self._json(200, thesis_check(data.get("query"), _lead_text_from_files([data.get("file")] if data.get("file") else [])))
            if path == "/api/sources":
                return self._json(200, src_status())
            if path == "/api/sources/keys":
                info = src_keys_save(str(data.get("name", "")), str(data.get("key", "")), bool(data.get("restore")))
                return self._json(200, dict(src_status(), saved=info))
            if path == "/api/sources/other":  # « Ajouter une autre clé »
                info = other_key_save(str(data.get("site", "")), str(data.get("key", "")))
                return self._json(200, dict(src_status(), saved=info))
            if path == "/api/indicators":
                parts, out = [], {}
                if str(data.get("author", "")).strip():
                    nm = str(data["author"]).strip()[:120]
                    out["author"] = author_indicators(nm, str(data.get("hint", ""))[:150])
                    parts.append(format_author_indicators(out["author"], nm))
                out["text"] = "\n\n---\n\n".join(parts) or "Indiquez un auteur ou une revue."
                return self._json(200, out)
            if path == "/api/papers/search":
                return self._json(200, search_papers(data))
            if path == "/api/papers/similar":
                return self._json(200, similar_papers(data))
            if path == "/api/papers/synthesis":
                if not _current_key():
                    return self._json(400, {"error": "Le moteur d'IA n'est pas configuré (voir le menu de votre nom > Connexions).", "needs_key": True})
                return self._json(200, {"text": papers_synthesis(str(data.get("topic", "")), data.get("papers") if isinstance(data.get("papers"), list) else [])})
            if path == "/api/veille/add":
                return self._json(200, {"topic": veille_add(email, data)})
            if path == "/api/veille/delete":
                veille_delete(email, str(data.get("id", "")))
                return self._json(200, {"ok": True})
            if path == "/api/veille/check":
                return self._json(200, veille_check(email, str(data.get("id", "")), bool(data.get("again"))))
        except ValueError as e:
            return self._json(400, {"error": str(e)})
        except (Exception, SystemExit) as e:
            return self._json(500, {"error": str(e) or e.__class__.__name__})
        self._json(404, {"error": "Page introuvable."})

    def _chat(self):
        data = self._body_json()
        CANCEL.use("chat:" + re.sub(r"[^\w\-]", "", str(data.get("conv", "")))[:60])   # arrêt propre à cette discussion
        raw = data.get("messages")
        if not isinstance(raw, list):
            return self._json(400, {"error": "Message invalide."})
        history = []
        for m in raw:
            if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str):
                history.append({"role": m["role"], "content": m["content"][:3500]})
        if not history or history[-1]["role"] != "user" or not history[-1]["content"].strip():
            return self._json(400, {"error": "Écrivez une question."})
        kept, total = [], 0  # limite d'historique (garde les demandes courtes)
        for m in reversed(history):
            total += len(m["content"])
            if kept and total > (4500 if get_engine() == "local" else 9000):
                break
            kept.append(m)
        history = kept[::-1]
        while history and history[0]["role"] != "user":
            history.pop(0)
        _last = history[-1]["content"]
        _person_guard = None  # (nom, réponse vérifiée) si la question vise peut-être une personne inconnue des bases
        if is_identity_question(_last):  # « qui es-tu ? » : toujours la même réponse, avant tout le reste
            return self._json(200, {"reply": IDENTITY_ANSWER})
        if is_emines_question(_last) and not _wants_thesis_check(_last) and not (data.get("files") or data.get("file")):
            return self._json(200, {"reply": EMINES_ANSWER})  # réponse vérifiée, l'IA ne peut plus inventer
        if not (data.get("files") or data.get("file")):
            _iq = indicator_query(_last)
            if _iq:
                try:
                    return self._json(200, {"reply": indicators_reply(*_iq)})
                except (Exception, SystemExit) as e:
                    return self._json(500, {"error": str(e) or e.__class__.__name__})
            _nm = _author_query(_last)
            if _nm:
                try:
                    _rep, _found = author_lookup_result(_nm)
                except (Exception, SystemExit) as e:
                    return self._json(500, {"error": str(e) or e.__class__.__name__})
                # chercheur trouvé, ou question qui vise clairement une personne : réponse des bases, jamais inventée
                if _found or (is_strong_person_question(_last) and looks_like_name(_last, _nm)):
                    return self._json(200, {"reply": _rep})
                _person_guard = (_nm, _rep)  # ce n'était peut-être pas un nom : réponse du modèle, mais surveillée
            if data.get("mode") != "idees" and wants_article_list(_last):
                # « donne-moi des articles sur… » : jamais de liste écrite par le modèle ; on oriente vers « Recherche scientifique »
                _msg, _pre = article_redirect(_last)
                return self._json(200, {"reply": _msg, "open_sci": _pre})
        if not _current_key():
            return self._json(400, {"error": "Le moteur d'IA (Llama 3.2 3B sur le PC) n'est pas prêt.", "needs_key": True})
        _guard = _person_guard
        if _wants_thesis_check(history[-1]["content"]) and (not (data.get("files") or data.get("file")) or "emines" in _fold(history[-1]["content"])):
            try:
                fids = data.get("files") or ([data["file"]] if data.get("file") else [])
                return self._json(200, {"reply": format_thesis_reply(thesis_check(history[-1]["content"], _lead_text_from_files(fids)))})
            except (Exception, SystemExit) as e:
                return self._json(500, {"error": str(e) or e.__class__.__name__})
        ids = data.get("files") or ([data["file"]] if data.get("file") else [])
        chunks, names, data_blocks = [], [], []
        for file_id in ids[:MAX_THESES]:
            if file_id not in UPLOADS or not os.path.isfile(UPLOADS[file_id]):
                return self._json(400, {"error": "Un document joint n'est plus disponible : joignez-le à nouveau."})
            name = os.path.basename(UPLOADS[file_id])
            try:
                if name.lower().endswith(DATA_EXT):
                    if file_id not in DATA_CACHE:
                        DATA_CACHE[file_id] = summarize_data_file(UPLOADS[file_id], 3500 if get_engine() == "local" else 5500)
                    data_blocks.append(f"[{name}]\n" + DATA_CACHE[file_id])
                else:
                    if file_id not in CHAT_CHUNKS:
                        CHAT_CHUNKS[file_id] = split_text(extract_text_from_pdf(UPLOADS[file_id]), 1500)
                    chunks += [f"[{name}] " + c for c in CHAT_CHUNKS[file_id]]
            except (Exception, SystemExit) as e:
                return self._json(400, {"error": f"« {name} » : " + (str(e) or "lecture du fichier impossible.")})
            names.append(name)
        web_text, web_refs = "", []
        if not ids and (data.get("mode") == "idees" or (data.get("mode") in (None, "") and _RESEARCH_RE.search(_fold(_last)))):
            try:
                web_text, web_refs = web_context(_last)
            except (Exception, SystemExit):
                web_text, web_refs = "", []
        try:
            _reply = chat_answer(history, chunks or None, names, data.get("mode"), "\n\n".join(data_blocks), web_text)
            if _guard and not ids and invents_about(_reply, _guard[0]):
                _reply = _guard[1]  # le modèle décrivait une personne inconnue des bases : on donne la réponse vérifiée à la place
            if web_refs:
                _reply += "\n\n**Sources (sites où ces informations ont été trouvées) :**\n" + "\n".join(web_refs)
            self._json(200, {"reply": _reply})
        except (Exception, SystemExit) as e:
            self._json(500, {"error": str(e) or e.__class__.__name__})

    def _run(self):
        data = self._body_json()
        task_name = data.get("task")
        ids = data.get("files") or []
        if task_name not in TASKS or not isinstance(ids, list):
            return self._json(400, {"error": "Choix invalide."})
        paths = [UPLOADS[i] for i in ids if i in UPLOADS]
        if any(not p.lower().endswith(".pdf") for p in paths):
            return self._json(400, {"error": "Cette fonction lit des PDF. Pour un fichier CSV ou Excel, posez votre question dans le chat (« Analyser des données »)."})
        if task_name == "comparaison":
            if not 2 <= len(paths) <= MAX_THESES:
                return self._json(400, {"error": f"Choisissez entre 2 et {MAX_THESES} thèses."})
        elif not 1 <= len(paths) <= MAX_THESES:
            return self._json(400, {"error": f"Joignez entre 1 et {MAX_THESES} documents."})
        if not _current_key():
            return self._json(400, {"error": "Le moteur d'IA (Llama 3.2 3B sur le PC) n'est pas prêt.", "needs_key": True})
        with JOB_LOCK:
            if JOB["state"] == "running":
                return self._json(409, {"error": "Un traitement est déjà en cours."})
            run_id = JOB.get("run", 0) + 1
            JOB.update(state="running", log=[], result="", title="", filename="", saved="", error="", run=run_id)
        threading.Thread(target=_run_job, args=(task_name, paths, bool(data.get("full")), run_id), daemon=True).start()
        self._json(200, {"ok": True})


VERSION = "version du 16 décembre 2026 (Z2)"


def _port_free(port: int) -> bool:
    import socket
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _stop_old_copy(port: int):
    """Si une ANCIENNE copie de U-Research occupe encore l'adresse, on l'arrête : on utilise toujours la dernière version."""
    if _port_free(port):
        return
    web = requests.Session()
    web.trust_env = False
    try:
        if "U-Research" not in web.get(f"http://127.0.0.1:{port}/", timeout=3).text:
            return  # ce n'est pas notre programme : on n'y touche pas
    except Exception:
        return
    print("Une ancienne copie de U-Research tourne encore : arrêt de l'ancienne copie...")
    try:
        accepted = web.post(f"http://127.0.0.1:{port}/api/shutdown", headers={"Origin": f"http://127.0.0.1:{port}"}, timeout=3).ok
    except Exception:
        accepted = False
    for _ in range(10 if accepted else 0):
        time.sleep(0.5)
        if _port_free(port):
            return
    pid = None  # anciennes versions sans « /api/shutdown » : on arrête le processus qui occupe l'adresse
    try:
        if os.name == "nt":
            out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, creationflags=0x08000000).stdout
            for line in out.splitlines():
                cols = line.split()
                if len(cols) >= 5 and cols[1] == f"127.0.0.1:{port}" and cols[2].endswith(":0") and cols[-1].isdigit():
                    pid = int(cols[-1])
        else:
            out = subprocess.run(["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout.split()
            pid = int(out[0]) if out else None
        if pid and pid != os.getpid():
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, creationflags=0x08000000)
            else:
                os.kill(pid, 15)
            for _ in range(10):
                time.sleep(0.5)
                if _port_free(port):
                    return
    except Exception:
        pass


def run_web_interface(port: int = 8765):
    os.makedirs(LIB_DIR, exist_ok=True)
    os.makedirs(THESES_DIR, exist_ok=True)
    _thesis_load()
    _migrate_kinds()  # anciens articles mélangés aux thèses : rangés dans leur propre dossier
    thesis_reindex()  # lit les thèses déposées dans le dossier Theses_EMINES (seulement les nouvelles)
    for p in range(port, port + 20):  # arrête toutes les anciennes copies encore ouvertes
        _stop_old_copy(p)
    server = None
    for p in range(port, port + 20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", p), _Handler)  # accessible depuis cet ordinateur seulement
            break
        except OSError:
            continue
    if server is None:
        sys.exit("Impossible de démarrer l'interface (ports occupés). Fermez les autres fenêtres du programme.")
    url = f"http://localhost:{server.server_port}"
    print("=" * 60)
    print("U-Research : l'interface est ouverte dans votre navigateur.")
    print(f"Si elle ne s'ouvre pas toute seule, copiez cette adresse dans Chrome : {url}")
    print("Pour arrêter le programme : fermez cette fenêtre (ou cliquez sur Stop dans Spyder).")
    print(f"U-Research {VERSION}  : recherche par le sens, Web of Science et EBSCO.")
    if server.server_port != port:
        print(f"ATTENTION : une ancienne copie du programme tourne encore (adresse http://localhost:{port}). "
              "Fermez cet ancien onglet et l'ancienne fenêtre, sinon vous utilisez l'ancienne version.")
    print("=" * 60)
    threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
