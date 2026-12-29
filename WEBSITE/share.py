import re
import subprocess
import webbrowser
from threading import Event, Thread

import cv2
from werkzeug.serving import make_server

PUBLIC_GET = re.compile(r"/(?:public-display|api/board|(?:display|api/ticket)/[A-Za-z0-9_-]{32}|static/(?:style\.css|queue\.js))?")
TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def patient_portal(app):
    def dispatch(environ, start_response):
        path = environ["PATH_INFO"]
        method = environ["REQUEST_METHOD"]
        if (method in ("GET", "HEAD") and PUBLIC_GET.fullmatch(path)) or (method == "POST" and path == "/"):
            def secure_response(status, headers, exc_info=None):
                secured = [(name, value + "; Secure" if name.lower() == "set-cookie" else value)
                           for name, value in headers]
                secured.append(("Referrer-Policy", "no-referrer"))
                return start_response(status, secured, exc_info)

            return app(environ, secure_response)
        start_response("404 Not Found", [("Content-Type", "text/plain; charset=utf-8"), ("Cache-Control", "no-store")])
        return [b"Halaman tidak tersedia."]

    return dispatch


def make_qr(url, qr_file, link_file):
    code = cv2.QRCodeEncoder_create().encode(url)
    code = cv2.copyMakeBorder(code, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
    code = cv2.resize(code, None, fx=12, fy=12, interpolation=cv2.INTER_NEAREST)
    assert cv2.QRCodeDetector().detectAndDecode(code)[0] == url
    if not cv2.imwrite(str(qr_file), code):
        raise OSError(f"QR tidak dapat disimpan di {qr_file}")
    link_file.write_text(url + "\n", encoding="utf-8")


def run(app, root, *, online=True, open_tabs=True):
    app.setup_admin()
    try:
        local = make_server("127.0.0.1", 5000, app, threaded=True)
    except SystemExit:
        print("Jika port 5000 digunakan, hentikan website lama dengan Ctrl+C dan cuba lagi.", flush=True)
        raise

    public = None
    tunnel = None
    url = None
    Thread(target=local.serve_forever, daemon=True).start()
    camera = app.extensions["chair_camera"]
    try:
        camera.start()
        pages = {
            "Pendaftaran": "http://127.0.0.1:5000/",
            "Home Admin": "http://127.0.0.1:5000/admin/home",
            "Paparan TV": "http://127.0.0.1:5000/public-display",
        }
        for label, page in pages.items():
            print(f"{label}: {page}", flush=True)
        if open_tabs:
            for page in pages.values():
                webbrowser.open_new_tab(page)

        if online:
            executable = root / "cloudflared.exe"
            qr_file = root / "QR-pendaftaran.png"
            link_file = root / "pautan-pendaftaran.txt"
            if executable.is_file():
                public = make_server("127.0.0.1", 0, patient_portal(app), threaded=True)
                Thread(target=public.serve_forever, daemon=True).start()
                tunnel = subprocess.Popen(
                    [str(executable), "tunnel", "--no-autoupdate", "--protocol", "http2",
                     "--url", f"http://127.0.0.1:{public.server_port}"],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace",
                )
                for line in tunnel.stdout:
                    print(line, end="", flush=True)
                    found = TUNNEL_URL.search(line)
                    if found and url is None and "Registered tunnel connection" not in line:
                        url = found.group()
                        make_qr(url, qr_file, link_file)
                        print(f"Pautan telefon: {url}", flush=True)
                        print(f"Kod QR: {qr_file}", flush=True)
                print("Pautan internet ditutup. Website tempatan masih berjalan.", flush=True)
            else:
                print("cloudflared.exe tidak dijumpai. Website tempatan masih berjalan.", flush=True)
        Event().wait()
    except KeyboardInterrupt:
        print("\nWebsite dihentikan.", flush=True)
    finally:
        camera.stop()
        if tunnel is not None:
            if tunnel.poll() is None:
                tunnel.terminate()
            tunnel.wait()
            tunnel.stdout.close()
        if public is not None:
            public.shutdown()
            public.server_close()
        local.shutdown()
        local.server_close()


if __name__ == "__main__":
    from app import ROOT, create_app

    run(create_app(), ROOT)
