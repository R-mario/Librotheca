"""Optional Chromium walkthrough, with a temporary server and no external requests."""
import os
import struct

from http_fixture import TestServer
from playwright.sync_api import expect, sync_playwright

CSV = """Book Id,Title,Author,My Rating,Number of Pages,Date Read,Exclusive Shelf,My Review,Private Notes
101,Dune,Frank Herbert,5,600,2025/03/15,read,El desierto como protagonista,Nota confidencial
102,Fundación,Isaac Asimov,4,272,2024/11/01,read,,
103,La mano izquierda de la oscuridad,Ursula K. Le Guin,0,320,,to-read,,
"""
PASSWORD = "solo-para-pruebas"


def check_screen(page):
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    assert page.evaluate(r"!/\b(?:undefined|NaN|Infinity)\b/.test(document.body.innerText)")


def create_account(page, username):
    form = page.locator("#form-auth-gate")
    form.locator("[name=username]").fill(username)
    form.locator("[name=password]").fill(PASSWORD)
    form.locator("[name=confirm]").fill(PASSWORD)
    form.locator("[type=submit]").click()
    expect(page.locator("#library-welcome")).to_be_visible()
    check_screen(page)


def upload(page, selector, text):
    page.locator(selector).set_input_files({"name": "export.csv", "mimeType": "text/csv", "buffer": text.encode()})


def import_books(page, reviews):
    page.locator("#welcome-import").click()
    page.locator("#import-reviews").set_checked(reviews)
    expect(page.locator("#import-notes")).not_to_be_checked()
    upload(page, "#goodreads-file", CSV)
    expect(page.locator("#goodreads-form .import-report")).to_contain_text("3 libros nuevos")
    page.locator("#goodreads-form button").click()
    expect(page.locator("#library-grid .book-card")).to_have_count(3)
    expect(page.locator("[data-view=quotes]")).to_be_hidden()
    check_screen(page)


def check_year(page, reviews):
    page.locator("[data-view=year]").click()
    expect(page.locator("#annual-year")).to_have_value("2025")
    expect(page.locator(".annual-number strong")).to_have_text("1")
    year = page.locator("#annual-content").inner_text()
    assert "Nota confidencial" not in year
    assert ("El desierto como protagonista" in year) == reviews
    page.locator("#annual-year").select_option("2024")
    expect(page.locator("#annual-content")).to_contain_text("272")
    page.locator("#annual-year").select_option("2025")
    check_screen(page)
    page.locator("#annual-play").click()
    page.locator("#wrapped[open]:not(.is-busy)").wait_for()
    first = page.locator("#wrapped-alt").text_content()
    page.locator("#wrapped-next").click()
    expect(page.locator("#wrapped-alt")).not_to_have_text(first)
    page.locator("#wrapped-close").click()
    if not reviews:
        # Simulate the asynchronous encoder never getting an idle frame on mobile.
        page.evaluate("document.getElementById('wrapped-canvas').toBlob = () => {}")
    page.locator("#annual-share").click()
    with page.expect_download() as downloaded:
        page.locator("#wrapped-download").click()
    image = downloaded.value.path().read_bytes()
    assert image[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", image[16:24]) == (1080, 1920)
    # Intercept the phone's share menu without opening or publishing to any social app.
    page.evaluate("""() => {
        Object.defineProperty(navigator, "canShare", {value: () => true});
        Object.defineProperty(navigator, "share", {value: async ({files, text}) => {
            window.outgoing = [files[0].type, files[0].size, text || ""];
        }});
    }""")
    page.locator("#wrapped-instagram").click()
    assert page.evaluate("window.outgoing") == ["image/png", len(image), ""]
    page.locator("#wrapped-twitter").click()
    mime, length, caption = page.evaluate("window.outgoing")
    assert mime == "image/png" and length == len(image) and "2025" in caption and "confidencial" not in caption
    page.locator("#wrapped-format-video").click()
    page.locator("#wrapped.is-video-ready").wait_for(timeout=20000)
    with page.expect_download() as video_download:
        page.locator("#wrapped-download").click()
    video = video_download.value.path().read_bytes()
    assert len(video) > 0
    page.locator("#wrapped-instagram").click()
    v_mime, v_length, v_caption = page.evaluate("window.outgoing")
    assert v_mime in ("video/mp4", "video/webm") and v_length == len(video) and v_caption == ""
    page.locator("#wrapped-twitter").click()
    v_mime, v_length, v_caption = page.evaluate("window.outgoing")
    assert v_mime in ("video/mp4", "video/webm") and v_length == len(video) and "2025" in v_caption and "confidencial" not in v_caption
    page.locator("#wrapped-close").click()


def check_discovery(page):
    page.locator("[data-view=discover]").click()
    expect(page.locator(".pick-lead h2")).to_contain_text("La mano izquierda")
    page.locator(".recommend-tab[data-source=general]").click()
    page.locator("#pick-query").fill("El mesías de Dune")
    expect(page.locator(".pick-lead h2")).to_contain_text("El mesías de Dune")
    check_screen(page)
    page.locator(".pick-lead [data-action=save]").click()
    expect(page.locator("#pick-tbr-count")).to_have_text("2")


def add_quote(page, text):
    page.locator("#btn-mobile-more").click()
    page.locator("#btn-import").click()
    page.locator("#more-imports summary").click()
    page.locator("#annotation-source").select_option("ebook")
    upload(page, "#annotation-file", "Título,Autor,Cita\n" + text)
    page.locator("#annotations-form button:enabled").click()
    expect(page.locator("#import-dialog")).to_be_hidden()


def check_quotes(page):
    add_quote(page, "Dune,Frank Herbert,Una primera cita")
    expect(page.locator("#quotes-list .hl-card")).to_have_count(1)
    expect(page.locator("#serendipity-box")).to_be_hidden()
    expect(page.locator("#quotes-list .btn-hl-ctx")).to_have_count(0)
    expect(page.locator("#quotes-list .btn-hl-rel")).to_have_count(0)
    add_quote(page, "Dune,Frank Herbert,Otra cita")
    page.locator("#quotes-list .btn-hl-ctx").first.click()
    expect(page.locator("#quotes-list .ctx-neighbors")).to_be_visible()
    expect(page.locator("#quotes-list .btn-hl-rel")).to_have_count(0)
    add_quote(page, "Fundación,Isaac Asimov,Cita de otro libro")
    expect(page.locator("#quotes-list .btn-hl-rel")).to_have_count(3)
    check_screen(page)


def verify():
    with TestServer() as server, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get("TEST_CHROMIUM"))
        ctx = browser.new_context(locale="es-ES", reduced_motion="reduce", service_workers="block")
        ctx.set_default_timeout(15000)
        expect.set_options(timeout=15000)
        ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(server.base + "/")
                  else route.fulfill(status=200, body=""))
        errors = []
        ctx.on("page", lambda p: p.on("pageerror", lambda e: errors.append(str(e))))
        page = ctx.new_page()
        page.goto(server.base)
        create_account(page, "principal")
        import_books(page, reviews=True)
        check_year(page, reviews=True)
        check_discovery(page)
        page.locator("#btn-mobile-more").click()
        page.locator("#manage-users").click()
        page.locator("#btn-invite").click()
        invite = page.locator("#invite-list input").input_value()
        page.locator("#users-dialog [data-close]").click()
        other = ctx.new_page()
        other.goto(server.base + "/#year")
        expect(other.locator(".annual-lead")).to_be_visible()
        page.goto(invite)
        page.locator("#access-retry").click()
        expect(other.locator("#form-auth-gate")).to_be_visible()
        page.set_viewport_size({"width": 360, "height": 800})
        create_account(page, "segundo")
        expect(other.locator("#library-welcome")).to_be_visible()
        expect(other.locator("#library-grid .book-card")).to_have_count(0)
        page.locator("#theme-toggle").click()
        import_books(page, reviews=False)
        check_year(page, reviews=False)
        check_quotes(page)
        assert not errors, errors
        browser.close()
        print("OK · Acceso, dos pestañas, importación, BookDive, Tu año, Wrapped y citas en Tinta y Papel.")


if __name__ == "__main__":
    verify()
