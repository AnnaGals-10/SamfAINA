"""Full imprimible per al jurat amb dos QR: 1) connecta't al Wi-Fi, 2) obre la web.

Llegeix WIFI_SSID, WIFI_PASSWORD, WIFI_SECURITY, WIFI_HIDDEN, BOARD_IP i PORT del .env.
El resultat conté la contrasenya del Wi-Fi: per defecte va a tmp/, que és al .gitignore.

    python scripts/qr_sheet.py [--ip 192.168.1.50] [--out tmp/qr_demo.html]
"""

from __future__ import annotations

import argparse
import base64
import io
import ipaddress
import os
import sys
from html import escape
from pathlib import Path

import qrcode
from dotenv import load_dotenv
from qrcode.image.pure import PyPNGImage

BASE_DIR = Path(__file__).resolve().parent.parent

PAGE = """<!DOCTYPE html>
<html lang="ca">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SamfAINA · Connecta't</title>
<style>
  @page {{ size: A4 landscape; margin: 12mm; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; padding: 24px; background: #fff; color: #111;
         font-family: system-ui, "Segoe UI", Roboto, sans-serif; text-align: center; }}
  h1 {{ margin: 0 0 24px; font-size: 34px; }}
  main {{ display: flex; flex-wrap: wrap; justify-content: center; gap: 56px; }}
  section {{ width: 400px; }}
  h2 {{ margin: 0 0 8px; font-size: 26px; }}
  img {{ width: 100%; image-rendering: pixelated; }}
  p {{ margin: 6px 0; font-size: 18px; overflow-wrap: anywhere; }}
  @media print {{ body {{ padding: 0; }} main {{ flex-wrap: nowrap; }} }}
</style>
</head>
<body>
<h1>SamfAINA: segueix la transcripció al mòbil</h1>
<main>
<section>
  <h2>1. Connecta't al Wi-Fi</h2>
  <img src="{wifi_qr}" alt="QR per connectar-se al Wi-Fi">
  <p>Xarxa: <strong>{ssid}</strong></p>
  {password_line}
</section>
<section>
  <h2>2. Obre la transcripció</h2>
  <img src="{web_qr}" alt="QR per obrir la web">
  <p><strong>{url}</strong></p>
</section>
</main>
</body>
</html>
"""


def wifi_payload(ssid: str, password: str, security: str, hidden: bool) -> str:
    """Text estàndard dels QR de Wi-Fi que entenen les càmeres d'iOS i Android."""
    def esc(value: str) -> str:
        return "".join("\\" + c if c in '\\;,:"' else c for c in value)

    payload = f"WIFI:T:{security};S:{esc(ssid)};"
    if security != "nopass":
        payload += f"P:{esc(password)};"
    if hidden:
        payload += "H:true;"
    return payload + ";"


def qr_data_uri(text: str) -> str:
    out = io.BytesIO()
    qrcode.make(text, image_factory=PyPNGImage, box_size=10, border=4).save(out)
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def main() -> None:
    load_dotenv(BASE_DIR / ".env")
    parser = argparse.ArgumentParser(description="Genera el full amb els QR del Wi-Fi i de la web.")
    parser.add_argument("--ip", default=os.getenv("BOARD_IP", ""), help="IP de la placa (o BOARD_IP)")
    parser.add_argument("--out", type=Path, default=BASE_DIR / "tmp" / "qr_demo.html")
    args = parser.parse_args()

    ssid = os.getenv("WIFI_SSID", "")
    password = os.getenv("WIFI_PASSWORD", "")
    security = os.getenv("WIFI_SECURITY", "WPA")
    hidden = os.getenv("WIFI_HIDDEN", "false").strip().lower() in ("1", "true", "yes")

    if not ssid:
        sys.exit("Falta WIFI_SSID al fitxer .env")
    if security not in ("WPA", "WEP", "nopass"):
        sys.exit("WIFI_SECURITY ha de ser WPA (també per a WPA2/WPA3), WEP o nopass")
    if security != "nopass" and not password:
        sys.exit("Falta WIFI_PASSWORD al fitxer .env (o posa WIFI_SECURITY=nopass si és oberta)")
    # No s'autodetecta: si s'executa al portàtil, sortiria la IP del portàtil.
    try:
        ip = ipaddress.IPv4Address(args.ip.strip())
    except ValueError:
        sys.exit("Falta la IP de la placa, o no és vàlida: posa BOARD_IP al .env o passa --ip 192.168.1.50")

    url = f"http://{ip}:{os.getenv('PORT', '8000')}/"
    password_line = ("" if security == "nopass"
                     else f"<p>Contrasenya: <strong>{escape(password)}</strong></p>")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(PAGE.format(
        wifi_qr=qr_data_uri(wifi_payload(ssid, password, security, hidden)),
        web_qr=qr_data_uri(url), ssid=escape(ssid),
        password_line=password_line, url=escape(url)), encoding="utf-8")
    print(f"Full creat: {args.out.resolve()}\n  Wi-Fi: {ssid}\n  Web:   {url}")


if __name__ == "__main__":
    main()
