"""Capa 2 de BookDive — Perfilado dimensional incremental mediante LLM.

Evalúa libros en lote con una rúbrica calibrada fija (-4.0 a +4.0 en las 12
dimensiones) y guarda los resultados en `data/bookdive_index.db` (`book_dimensions`
con `source='llm'`), sin depender de librerías externas (solo `urllib.request`).

Proveedores soportados:
  - `openai` (por defecto): cualquier API compatible con OpenAI Chat Completions
    (OpenAI, OpenRouter, Ollama, LM Studio, vLLM, Groq, Together, etc.).
  - `gemini`: API nativa de Google Gemini (`generateContent`).
  - `anthropic`: API nativa de Anthropic Messages.

Configuración por variables de entorno o `config/secrets.json`:
  - `BOOKDIVE_LLM_PROVIDER` / `bookdive_llm_provider` (`openai` | `gemini` | `anthropic`)
  - `BOOKDIVE_LLM_BASE_URL` / `bookdive_llm_base_url` (ej. `https://api.openai.com/v1`, `http://localhost:11434/v1`)
  - `BOOKDIVE_LLM_API_KEY`  / `bookdive_llm_api_key`
  - `BOOKDIVE_LLM_MODEL`    / `bookdive_llm_model` (ej. `gpt-4o-mini`, `gemini-2.5-flash`, `llama3.1`)
"""

import argparse
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from typing import Dict, List, Optional, Tuple

PIPELINE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(PIPELINE_DIR)
APP_DIR = os.path.join(PROJECT_ROOT, "app")
sys.path.insert(0, PIPELINE_DIR)
sys.path.insert(0, APP_DIR)

from bookdive import (  # noqa: E402
    DEFAULT_INDEX_DB_PATH,
    DIM_IDS,
    DIMENSIONS,
    compute_input_hash,
    init_index_db,
    primary_entity_key,
    upsert_book_dimension,
)
from utils import CONFIG_DIR, DATA_DIR, load_json  # noqa: E402

LLM_RUBRIC_VERSION = "llm-v1"

SYSTEM_PROMPT = """Eres un crítico literario y analista cultural experto en perfilado dimensional de libros (estilo MovieDive).
Tu tarea es puntuar cada libro en EXACTAMENTE 12 escalas continuas de -4.0 a +4.0 (donde 0.0 es neutro/equilibrado), usando precisión de 1 decimal.

Rúbrica y anclas de referencia (-4.0 ↔ 0.0 ↔ +4.0):
1. complexity (Exigencia intelectual): -4.0 = lectura muy ligera/accesible; 0.0 = equilibrio estándar; +4.0 = muy densa, filosófica o estructuralmente compleja (ej. Pynchon, tratados densos, ciencia ficción dura exigente).
2. pacing (Ritmo): -4.0 = muy pausado, contemplativo o lento; 0.0 = ritmo moderado; +4.0 = vertiginoso, adictivo, page-turner sin respiro.
3. darkness (Oscuridad y terror): -4.0 = luminoso, cálido, reconfortante; 0.0 = tonalidad mixta; +4.0 = muy oscuro, desasosegante, macabro o terror puro/horror cósmico.
4. speculative (Especulativo): -4.0 = realismo estricto / no ficción terrenal; 0.0 = ligero toque simbólico o insólito; +4.0 = ciencia ficción pura, fantasía épica o mundos radicalmente especulativos.
5. ideas (Ficción vs. Ideas): -4.0 = narrativa pura guiada por trama/personajes; 0.0 = novela de ideas; +4.0 = ensayo puro, filosofía, historia o divulgación científica.
6. suspense (Intriga y tensión): -4.0 = sin enigma ni tensión de trama; 0.0 = tensión puntual; +4.0 = thriller intenso, misterio central o novela negra/crimen.
7. social (Alcance social y político): -4.0 = foco estrictamente íntimo/privado; 0.0 = trasfondo social moderado; +4.0 = conflicto político, histórico, económico o sistémico central.
8. emotion (Carga emocional y vínculos): -4.0 = muy cerebral, frío o clínico; 0.0 = emotividad moderada; +4.0 = profundamente emotivo, relacional, romántico o centrado en vínculos/duelo.
9. prose (Estilo de prosa): -4.0 = directo, funcional y transparente; 0.0 = cuidado sin estridencias; +4.0 = muy lírico, poético, barroco o experimental.
10. adventure (Acción y aventura): -4.0 = estático, interior, de cámara; 0.0 = movimiento moderado; +4.0 = gran viaje, epopeya, batallas o acción física continua.
11. humor (Humor e ironía): -4.0 = completamente serio o solemne; 0.0 = toques leves de ingenio; +4.0 = comedia, sátira mordaz o humor constante (ej. Pratchett, Adams).
12. cult (Culto y singularidad): -4.0 = superventas mainstream de consenso masivo; 0.0 = reconocimiento intermedio; +4.0 = obra de culto, rara, transgresora, underground o inclasificable.

Devuelve EXCLUSIVAMENTE un objeto JSON válido con la forma:
{
  "results": [
    {
      "entity_key": "<clave exacta proporcionada>",
      "scores": {
        "complexity": 0.0, "pacing": 0.0, "darkness": 0.0, "speculative": 0.0,
        "ideas": 0.0, "suspense": 0.0, "social": 0.0, "emotion": 0.0,
        "prose": 0.0, "adventure": 0.0, "humor": 0.0, "cult": 0.0
      },
      "rationale": "Frase breve en español (máx. 140 caracteres) resumiendo su perfil."
    }
  ]
}"""


def load_llm_config(args) -> Dict[str, str]:
    secrets = load_json(os.path.join(CONFIG_DIR, "secrets.json"), {})
    provider = (
        args.provider
        or os.environ.get("BOOKDIVE_LLM_PROVIDER")
        or secrets.get("bookdive_llm_provider")
        or "openai"
    ).strip().lower()
    base_url = (
        args.base_url
        or os.environ.get("BOOKDIVE_LLM_BASE_URL")
        or secrets.get("bookdive_llm_base_url")
        or ("https://api.openai.com/v1" if provider == "openai" else "")
    ).strip().rstrip("/")
    api_key = (
        args.api_key
        or os.environ.get("BOOKDIVE_LLM_API_KEY")
        or secrets.get("bookdive_llm_api_key")
        or ""
    ).strip()
    model = (
        args.model
        or os.environ.get("BOOKDIVE_LLM_MODEL")
        or secrets.get("bookdive_llm_model")
        or (
            "gpt-4o-mini" if provider == "openai"
            else ("gemini-2.5-flash" if provider == "gemini" else "claude-3-5-haiku-latest")
        )
    ).strip()
    return {"provider": provider, "base_url": base_url, "api_key": api_key, "model": model}


def build_batch_user_prompt(batch: List[Dict]) -> str:
    payload = []
    for b in batch:
        payload.append({
            "entity_key": b["entity_key"],
            "title": b["title"],
            "original_title": b.get("original_title") or "",
            "author": b["author"],
            "year": b.get("original_pub_year"),
            "pages": b.get("pages"),
            "primary_genre": b.get("primary_genre") or "",
            "genres": (b.get("genres") or [])[:5],
            "is_fiction": b.get("is_fiction"),
            "moods": (b.get("hc_moods") or [])[:5],
            "synopsis": (b.get("synopsis") or "")[:650],
        })
    return "Evalúa los siguientes libros según la rúbrica de 12 dimensiones:\n\n" + json.dumps(payload, ensure_ascii=False, indent=2)


def _extract_json_block(raw: str) -> Dict:
    text = (raw or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if m:
        text = m.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start:end + 1]
    return json.loads(text)


def call_llm_batch(cfg: Dict[str, str], batch: List[Dict], timeout: int = 90) -> Dict:
    provider = cfg["provider"]
    model = cfg["model"]
    api_key = cfg["api_key"]
    user_prompt = build_batch_user_prompt(batch)

    if provider == "openai":
        url = f"{cfg['base_url']}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        body = {
            "model": model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
        }
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        content = data["choices"][0]["message"]["content"]
        return _extract_json_block(content)

    if provider == "gemini":
        if not api_key:
            raise RuntimeError("Falta API key para Gemini (BOOKDIVE_LLM_API_KEY)")
        base = cfg["base_url"] or "https://generativelanguage.googleapis.com/v1beta"
        url = f"{base}/models/{model}:generateContent?key={api_key}"
        body = {
            "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
        }
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        content = data["candidates"][0]["content"]["parts"][0]["text"]
        return _extract_json_block(content)

    if provider == "anthropic":
        if not api_key:
            raise RuntimeError("Falta API key para Anthropic (BOOKDIVE_LLM_API_KEY)")
        base = cfg["base_url"] or "https://api.anthropic.com/v1"
        url = f"{base}/messages"
        headers = {
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        }
        body = {
            "model": model,
            "max_tokens": 2400,
            "temperature": 0.2,
            "system": SYSTEM_PROMPT,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        content = "".join(p.get("text", "") for p in (data.get("content") or []) if p.get("type") == "text")
        return _extract_json_block(content)

    raise ValueError(f"Proveedor LLM no soportado: {provider}")


def parse_llm_results(parsed: Dict, expected_keys: Dict[str, Dict]) -> List[Tuple[str, List[float], str]]:
    """Validate and clamp LLM output into (entity_key, vector_12, rationale) tuples."""
    out: List[Tuple[str, List[float], str]] = []
    for row in (parsed.get("results") or []):
        if not isinstance(row, dict):
            continue
        ekey = str(row.get("entity_key") or "").strip()
        if ekey not in expected_keys:
            continue
        scores = row.get("scores")
        if not isinstance(scores, dict):
            continue
        vec: List[float] = []
        valid = True
        for dim_id in DIM_IDS:
            if dim_id not in scores:
                valid = False
                break
            try:
                val = round(max(-4.0, min(4.0, float(scores[dim_id]))), 2)
            except (TypeError, ValueError):
                valid = False
                break
            vec.append(val)
        if not valid:
            continue
        rationale = str(row.get("rationale") or "").strip()[:220]
        out.append((ekey, vec, rationale))
    return out


def collect_target_books(
    index_db_path: str,
    library_db_path: str,
    *,
    only_tbr: bool = False,
    only_library: bool = False,
    include_catalog: bool = False,
    force: bool = False,
    limit: int = 60,
) -> List[Dict]:
    """Gather prioritized books that still need LLM profiling."""
    init_index_db(index_db_path)
    iconn = sqlite3.connect(index_db_path, timeout=15.0)
    iconn.row_factory = sqlite3.Row
    try:
        already_llm = {
            r["entity_key"]
            for r in iconn.execute("SELECT entity_key FROM book_dimensions WHERE source IN ('llm', 'manual')").fetchall()
        }
        cat_rows = []
        if include_catalog and not only_tbr and not only_library:
            cat_rows = [dict(r) for r in iconn.execute("SELECT * FROM catalog_books ORDER BY popularity_score DESC").fetchall()]
    finally:
        iconn.close()

    candidates: List[Dict] = []
    seen = set()

    if library_db_path and os.path.isfile(library_db_path):
        lconn = sqlite3.connect(f"file:{library_db_path}?mode=ro", uri=True, timeout=10.0)
        lconn.row_factory = sqlite3.Row
        try:
            where = "WHERE shelf = 'to-read'" if only_tbr else ""
            order = "ORDER BY CASE shelf WHEN 'to-read' THEN 0 WHEN 'currently-reading' THEN 1 WHEN 'read' THEN 2 ELSE 3 END, COALESCE(decimal_rating, my_rating, 0) DESC"
            for r in lconn.execute(f"SELECT * FROM books {where} {order}").fetchall():
                b = dict(r)
                for jf in ("genres", "hc_moods", "custom_shelves"):
                    if isinstance(b.get(jf), str):
                        try:
                            b[jf] = json.loads(b[jf])
                        except Exception:
                            b[jf] = []
                ekey = primary_entity_key(b)
                if ekey in seen or (not force and ekey in already_llm):
                    continue
                seen.add(ekey)
                b["entity_key"] = ekey
                candidates.append(b)
        finally:
            lconn.close()

    for cb in cat_rows:
        ekey = cb.get("entity_key") or primary_entity_key(cb)
        if ekey in seen or (not force and ekey in already_llm):
            continue
        for jf in ("genres", "hc_moods"):
            if isinstance(cb.get(jf), str):
                try:
                    cb[jf] = json.loads(cb[jf])
                except Exception:
                    cb[jf] = []
        seen.add(ekey)
        cb["entity_key"] = ekey
        candidates.append(cb)

    return candidates[: max(0, limit)]


def main():
    parser = argparse.ArgumentParser(description="Perfilado dimensional incremental con LLM para BookDive")
    parser.add_argument("--db", default=DEFAULT_INDEX_DB_PATH, help="Ruta a bookdive_index.db")
    parser.add_argument("--library-db", default=os.path.join(DATA_DIR, "library.db"), help="Ruta a library.db")
    parser.add_argument("--only-tbr", action="store_true", help="Evaluar solo pendientes (to-read)")
    parser.add_argument("--only-library", action="store_true", help="Evaluar solo libros de tu biblioteca")
    parser.add_argument("--include-catalog", action="store_true", help="Incluir también el catálogo general externo")
    parser.add_argument("--limit", type=int, default=60, help="Máximo de libros a perfilar en esta ejecución")
    parser.add_argument("--batch-size", type=int, default=6, help="Libros por petición al LLM (1-15)")
    parser.add_argument("--force", action="store_true", help="Recalcular incluso libros ya evaluados por LLM")
    parser.add_argument("--provider", choices=("openai", "gemini", "anthropic"), default=None)
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument("--dry-run", action="store_true", help="Mostrar libros pendientes sin llamar a la API")
    args = parser.parse_args()

    cfg = load_llm_config(args)
    batch_size = max(1, min(15, args.batch_size))
    targets = collect_target_books(
        args.db,
        args.library_db,
        only_tbr=args.only_tbr,
        only_library=args.only_library,
        include_catalog=args.include_catalog,
        force=args.force,
        limit=args.limit,
    )
    print(f"[BookDive LLM] {len(targets)} libro(s) pendientes de perfilado ({cfg['provider']} · {cfg['model']}).")
    if not targets:
        return
    if args.dry_run:
        for b in targets[:10]:
            print(f"  - [{b['entity_key']}] {b['title']} — {b['author']}")
        if len(targets) > 10:
            print(f"  ... y {len(targets) - 10} más.")
        return

    conn = sqlite3.connect(args.db, timeout=20.0)
    saved = 0
    try:
        for i in range(0, len(targets), batch_size):
            batch = targets[i:i + batch_size]
            expected = {b["entity_key"]: b for b in batch}
            print(f"  Lote {i // batch_size + 1}/{(len(targets) + batch_size - 1) // batch_size} ({len(batch)} libros)...")
            try:
                raw_resp = call_llm_batch(cfg, batch)
                validated = parse_llm_results(raw_resp, expected)
                for ekey, vec, rationale in validated:
                    upsert_book_dimension(
                        conn,
                        ekey,
                        vec,
                        source="llm",
                        model=f"{cfg['provider']}:{cfg['model']}",
                        version=LLM_RUBRIC_VERSION,
                        confidence=0.95,
                        rationale=rationale,
                        input_hash=compute_input_hash(expected[ekey]),
                    )
                    saved += 1
                conn.commit()
                print(f"    -> {len(validated)}/{len(batch)} guardados.")
            except Exception as exc:
                print(f"    -> Error en lote: {exc}")
            time.sleep(0.4)
    finally:
        conn.close()

    print(f"[BookDive LLM] Finalizado: {saved}/{len(targets)} libros perfilados con {cfg['model']}.")


if __name__ == "__main__":
    main()
