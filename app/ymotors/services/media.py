"""Fichiers (§29.14, §32.3) : contrôle du contenu réel, taille, dimensions ; renommage systématique ;
métadonnées en base (propriétaire, empreinte) ; liens temporaires signés pour Y-GPU (§19.4, §32.6).

Clés de stockage : ``<dossier>/<identifiant de l'élément>/<identifiant aléatoire>.<ext>`` — jamais le nom
d'origine. Dossiers : vehicles, parts, shops, profiles (publics une fois validés), documents et history
(privés : propriétaire et administration uniquement).
"""
import hashlib
import hmac
import struct
import time

from flask import current_app
from werkzeug.utils import secure_filename

from ..db import Session
from ..models import MediaFile
from ..utils import DomainError, new_id
from . import storage

MIME = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp",
        "pdf": "application/pdf"}
PRIVATE_FOLDERS = ("documents", "history")


def image_size(data):
    """Dimensions lues dans l'en-tête (PNG, JPEG, GIF, WebP) sans décoder l'image."""
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", data[16:24])
        if data[:6] in (b"GIF87a", b"GIF89a"):
            return struct.unpack("<HH", data[6:10])
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            chunk = data[12:16]
            if chunk == b"VP8X":
                return 1 + int.from_bytes(data[24:27], "little"), 1 + int.from_bytes(data[27:30], "little")
            if chunk == b"VP8 ":
                w, h = struct.unpack("<HH", data[26:30])
                return w & 0x3FFF, h & 0x3FFF
            if chunk == b"VP8L":
                b = data[21:25]
                return 1 + (((b[1] & 0x3F) << 8) | b[0]), 1 + (((b[3] & 0xF) << 10) | (b[2] << 2) | ((b[1] & 0xC0) >> 6))
        if data[:3] == b"\xff\xd8\xff":
            i = 2
            while i < len(data) - 9:
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return w, h
                i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    except (struct.error, IndexError):
        pass
    return 0, 0


def save(file_storage, owner, folder, entity_id, kind="image", min_size=None, max_mb=8):
    """Valide (extension, signature binaire, taille, dimensions) puis enregistre. Renvoie la clé."""
    if not file_storage or not getattr(file_storage, "filename", ""):
        return None
    allowed = storage.IMAGE_EXT if kind == "image" else storage.DOC_EXT
    original = secure_filename(file_storage.filename)[:160]
    data = file_storage.read()
    file_storage.stream.seek(0)
    if kind == "image" and min_size:
        ext = original.rsplit(".", 1)[-1].lower() if "." in original else ""
        if ext in storage.IMAGE_EXT:
            w, h = image_size(data)
            if not w or w < min_size[0] or h < min_size[1]:
                raise DomainError(f"Image trop petite ou illisible (minimum {min_size[0]}×{min_size[1]} pixels).")
    key = storage.save_upload(file_storage, f"{folder}/{entity_id}", allowed=allowed, max_mb=max_mb)
    ext = key.rsplit(".", 1)[-1]
    w, h = image_size(data) if ext in storage.IMAGE_EXT else (0, 0)
    Session.add(MediaFile(owner_id=owner.id, storage_key=key, original_filename=original, mime_type=MIME[ext],
                          size=len(data), checksum=hashlib.sha256(data).hexdigest(), width=w, height=h,
                          visibility="private" if folder in PRIVATE_FOLDERS else "public"))
    return key


def meta(keys):
    rows = Session.query(MediaFile).filter(MediaFile.storage_key.in_(list(keys or []))).all()
    by_key = {m.storage_key: m for m in rows}
    return [{"reference": k, "mime_type": by_key[k].mime_type if k in by_key else "",
             "width": by_key[k].width if k in by_key else 0, "height": by_key[k].height if k in by_key else 0,
             "checksum": by_key[k].checksum if k in by_key else ""} for k in keys or []]


# ------------------------------------------------------------------ liens temporaires signés
def _sign(key, exp):
    secret = hashlib.sha256(("media-link:" + current_app.config["SECRET_KEY"]).encode()).digest()
    return hmac.new(secret, f"{key}|{exp}".encode(), hashlib.sha256).hexdigest()


def signed_url(key, ttl=900):
    exp = int(time.time()) + int(ttl)
    base = current_app.config.get("PUBLIC_BASE_URL") or ""
    return f"{base}/media/t/{key}?exp={exp}&sig={_sign(key, exp)}"


def check_signature(key, exp, sig):
    try:
        exp = int(exp)
    except (TypeError, ValueError):
        return False
    return exp >= int(time.time()) and hmac.compare_digest(_sign(key, exp), sig or "")


def new_key_id():
    return new_id("f_")
