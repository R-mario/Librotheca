import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from build_outputs import build_all_outputs
from enrich_metadata import classify_book_taxonomy, detect_reading_language, enrich_books
from enrich_ratings import enrich_multi_ratings
from ingest_calibre import ingest_calibre
from ingest_goodreads import _parse_export_mmyy, ingest_goodreads
from ingest_goodreads_gdpr import ingest_goodreads_gdpr, merge_gdpr_into_books
from ingest_gpb import ingest_gpb
from ingest_kobo import ingest_kobo
from match_books import _build_aliases, match_and_merge
from utils import CONFIG_DIR, LECTURAS_DIR, ensure_dirs, load_json


def main():
    parser = argparse.ArgumentParser(description="Pipeline completo de Biblioteca_App (estrictamente solo lectura sobre Lecturas/)")
    parser.add_argument("--skip-drive", action="store_true", help="No intentar sincronizar con gdrive; usar solo cache/gpb_html/")
    parser.add_argument("--skip-enrich", action="store_true", help="No hacer llamadas de red a APIs externas; usar solo caché local")
    parser.add_argument("--no-covers", action="store_true", help="No descargar portadas faltantes desde APIs")
    args = parser.parse_args()

    ensure_dirs()
    manual_cfg = load_json(os.path.join(CONFIG_DIR, "manual_matches.json"), {})
    aliases = _build_aliases()

    print("1/8 Ingestando Goodreads CSV (ground truth más reciente)...")
    gr_books, gr_path = ingest_goodreads(LECTURAS_DIR)
    yy, mm = _parse_export_mmyy(gr_path)
    gr_cutoff = f"{yy:04d}-{mm:02d}-31" if yy else "2026-01-05"
    print(f"    -> {len(gr_books)} libros desde {os.path.basename(gr_path)} (corte: {gr_cutoff})")

    print("2/8 Ingestando Kobo (kobo_bbdd)...")
    kobo_books, kobo_path = ingest_kobo(LECTURAS_DIR)
    kobo_hl = sum(len(b["highlights"]) for b in kobo_books)
    kobo_notes = sum(sum(1 for h in b["highlights"] if h["note"]) for b in kobo_books)
    print(f"    -> {len(kobo_books)} libros activos, {kobo_hl} subrayados, {kobo_notes} notas desde {os.path.basename(kobo_path or '')}")

    print("3/8 Ingestando Google Play Libros (Notas de Play Libros)...")
    gpb_books, gpb_status = ingest_gpb(sync_drive=not args.skip_drive, ignore_titles=manual_cfg.get("ignore_gpb_titles"))
    gpb_hl = sum(len(b["highlights"]) for b in gpb_books)
    gpb_notes = sum(sum(1 for h in b["highlights"] if h["note"]) for b in gpb_books)
    print(f"    -> {gpb_status}")
    print(f"    -> {len(gpb_books)} libros parseados, {gpb_hl} subrayados, {gpb_notes} notas")

    print("4/8 Ingestando Calibre (Libros_calibre/metadata.db)...")
    calibre_books = ingest_calibre(LECTURAS_DIR)
    print(f"    -> {len(calibre_books)} libros con metadatos/portadas locales")

    print("5/8 Cruzando entidades (Goodreads + Kobo + Play Libros + Calibre)...")
    books, match_report = match_and_merge(gr_books, kobo_books, gpb_books, calibre_books, gr_export_cutoff=gr_cutoff)

    print("6/8 Incorporando Goodreads GDPR (solo aditivo: progress updates y fechas de inicio)...")
    gdpr_data, gdpr_zips = ingest_goodreads_gdpr(LECTURAS_DIR)
    gdpr_report = merge_gdpr_into_books(books, gdpr_data, aliases)
    print(f"    -> Zips GDPR: {gdpr_zips}")
    print(f"    -> Progress updates emparejados: {gdpr_report['matched_updates']}/{gdpr_report['total_gdpr_updates']} ({gdpr_report['notes_with_text']} con comentario) · Fechas inicio completadas: {gdpr_report['start_dates_filled']}")

    print("7/8 Enriqueciendo metadatos y puntuaciones multi-plataforma (Hardcover + Open Library + Google Books + Wikidata)...")
    enrich_stats = enrich_books(books, skip_network=args.skip_enrich, download_covers=not args.no_covers)
    ratings_stats = enrich_multi_ratings(books, aliases, skip_network=args.skip_enrich)
    taxonomy = load_json(os.path.join(CONFIG_DIR, "taxonomy.json"), {})
    for b in books:
        classify_book_taxonomy(b, taxonomy)
        detect_reading_language(b)
    print(f"    -> Goodreads: {ratings_stats.get('gr_rated', 0)} notas | Hardcover (@{ratings_stats['hc_username']}): {ratings_stats['hc_matched']} libros emparejados | Open Library: {ratings_stats['ol_rated']} | Google Books: {ratings_stats['gb_rated']}")

    print("8/8 Generando SQLite (FTS5 + progress_updates), JSON y Vault Markdown...")
    meta = {
        "source_of_truth": "goodreads",
        "goodreads_source": os.path.basename(gr_path),
        "kobo_source": os.path.basename(kobo_path or ""),
        "gdpr_sources": gdpr_zips,
        "gpb_status": gpb_status,
        "match_report": match_report,
        "gdpr_report": gdpr_report,
        "enrich_stats": enrich_stats,
        "ratings_stats": ratings_stats,
    }
    final_books = build_all_outputs(books, meta)
    rec = meta.get("reconcile_report") or {}

    total_hl = sum(b["highlight_count"] for b in final_books)
    total_notes = sum(b["note_count"] for b in final_books)
    total_prog = sum(b["progress_count"] for b in final_books)
    read_cnt = sum(1 for b in final_books if b["shelf"] == "read")
    print("\n=== RESUMEN FINAL ===")
    print(f"  Total libros en biblioteca: {len(final_books)} ({read_cnt} leídos) · Fuente principal: Goodreads")
    print(f"  Kobo emparejados: {match_report['kobo_matched']} | Nuevos: {match_report['kobo_added_new']}")
    print(f"  Google Play Libros emparejados: {match_report['gpb_matched']} | Nuevos: {len(match_report['gpb_added_new'])}")
    print(f"  Goodreads GDPR progress updates: {total_prog} (sin sobreescribir el CSV {os.path.basename(gr_path)})")
    print(f"  Goodreads: {ratings_stats.get('gr_rated', 0)} | Hardcover: {ratings_stats['hc_matched']} | Open Library: {ratings_stats['ol_rated']} | Google Books: {ratings_stats['gb_rated']}")
    print(f"  Total subrayados: {total_hl} | Apuntes personales: {total_notes}")
    print(f"  Portadas locales disponibles: {enrich_stats['covers_present']} / {len(final_books)}")
    if rec.get("manual_books_merged"):
        print(f"  Reconciliación: {len(rec['manual_books_merged'])} libro(s) manuales fusionados en Goodreads (sin duplicados)")
    if rec.get("id_aliases_applied"):
        print(f"  Reconciliación: {len(rec['id_aliases_applied'])} override(s) migrados de IDs temporales (manual/gpb/kobo) -> Goodreads")
    if rec.get("gr_prevailed"):
        print(f"  Reconciliación: Goodreads prevaleció en {len(rec['gr_prevailed'])} diferencia(s) frente a ediciones web:")
        for c in rec["gr_prevailed"][:10]:
            print(f"    - {c['title']} [{c['field']}]: web={c['web_value']!r} -> Goodreads={c['goodreads_value']!r}")
    if match_report.get("gpb_shelf_mismatches"):
        print(f"  Aviso Play Libros: {len(match_report['gpb_shelf_mismatches'])} libro(s) figuran como 'to-read' en Goodreads pero tienen subrayados en Play Libros:")
        for mm in match_report["gpb_shelf_mismatches"][:10]:
            print(f"    - {mm['title']} ({mm['gpb_highlights']} subrayados)")


if __name__ == "__main__":
    main()
