import json
import os
import re
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request, urlopen


class TelegramNotifier:
    def __init__(self, token, chat_id, logger):
        self._token = token
        self._chat_id = chat_id
        self._logger = logger

    def send_registration(self, number, service, counter, *, name, phone):
        return self._send(
            f"Pendaftaran baharu — tiket {number}\n"
            f"Nama: {' '.join(name.splitlines())}\n"
            f"No. telefon: {' '.join(phone.splitlines())}\n"
            f"Kaunter {counter} ({service})"
        )

    def send_turn(self, number, service, counter):
        return self._send(f"Giliran {number} dipanggil.\nKaunter {counter} ({service}).")

    def send_reset(self, ticket_count):
        return self._send(f"Admin telah menetapkan semula semua giliran.\nJumlah tiket dipadam: {ticket_count}.")

    def _send(self, message):
        payload = {
            "chat_id": self._chat_id,
            "text": f"Klinik Smart Queue\n{message}",
        }
        request = Request(
            f"https://api.telegram.org/bot{self._token}/sendMessage",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=4) as response:
                result = json.load(response)
            if isinstance(result, dict) and result.get("ok") is True:
                return True
        except HTTPError as error:
            self._logger.warning("Telegram menolak permintaan (HTTP %s).", error.code)
            return False
        except (OSError, HTTPException, ValueError):
            self._logger.warning("Sambungan atau respons Telegram gagal.")
            return False
        self._logger.warning("Telegram tidak mengesahkan penghantaran mesej.")
        return False


def load_telegram(path, logger):
    values = {}
    try:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() in {"TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"}:
                values[key.strip()] = value.strip()
    except FileNotFoundError:
        pass
    except (OSError, UnicodeError):
        logger.warning("Fail konfigurasi Telegram tidak dapat dibaca.")

    token = os.environ.get("TELEGRAM_BOT_TOKEN", values.get("TELEGRAM_BOT_TOKEN", "")).strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", values.get("TELEGRAM_CHAT_ID", "")).strip()
    if not token and not chat_id:
        return None
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) or not re.fullmatch(r"-?[0-9]+", chat_id):
        logger.warning("Konfigurasi Telegram tidak sah. Semak token bot dan ID chat.")
        return None
    return TelegramNotifier(token, chat_id, logger)
