#!/usr/bin/env python3
"""Outil de mise à jour de l'appli « Nous Deux ».

Toutes les photos sont chiffrées (AES-256-GCM) dans le dossier d/.
La clé n'est jamais dans ce dépôt : elle est lue dans la variable
d'environnement ND_KEY (base64url, 32 octets).

Commandes :
  missing --lists lists.json            -> noms de fichiers Drive à télécharger
  sync --lists lists.json --new DOSSIER -> ajoute / déplace / retire les photos
  stats                                 -> nombre de photos par galerie

lists.json = {"nous": [noms de fichiers], "toi": [...], "moi": [...]}
  nous = dossier « photo a Deux », toi = « Dans ma tête », moi = « Dans ta tête »
"""
import argparse, base64, hashlib, hmac, io, json, os, re, sys

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PIL import Image, ImageOps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(ROOT, "d")
CATS = ("nous", "toi", "moi")
IMG_EXT = (".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp")


def b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def get_key():
    k = os.environ.get("ND_KEY")
    if not k:
        sys.exit("ND_KEY manquant")
    return b64d(k)


def enc(k, data):
    iv = os.urandom(12)
    return iv + AESGCM(k).encrypt(iv, data, None)


def dec(k, blob):
    return AESGCM(k).decrypt(blob[:12], blob[12:], None)


def fname(k, pid_, kind):
    return hmac.new(k, (pid_ + ":" + kind).encode(), hashlib.sha256).hexdigest()[:24] + ".bin"


def pid(name):
    """Identifiant stable d'une photo à partir de son nom de fichier."""
    stem = os.path.splitext(os.path.basename(name))[0]
    if re.fullmatch(r"\d{3}", stem):
        return "deux_" + stem
    stem = re.sub(r" (\d+)$", r"-\1", stem)
    if re.match(r"\d{4}", stem):
        return stem[:4] + "_" + stem
    return "x_" + re.sub(r"[^a-z0-9]", "-", stem.lower())


def order(i):
    return (0 if i.startswith("deux_") else 1, i)


def load_data(k):
    with open(os.path.join(D, "data.bin"), "rb") as f:
        return json.loads(dec(k, f.read()))


def save_data(k, data):
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
    with open(os.path.join(D, "data.bin"), "wb") as f:
        f.write(enc(k, raw))


def jpeg(im, maxside, q):
    x = im.copy()
    x.thumbnail((maxside, maxside), Image.LANCZOS)
    b = io.BytesIO()
    x.save(b, "JPEG", quality=q, progressive=True, optimize=True)
    return b.getvalue(), x.size


def open_image(path):
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    im = Image.open(path)
    return ImageOps.exif_transpose(im).convert("RGB")


def write_photo(k, data, pid_, full_bytes, thumb_bytes, w, h):
    f, t = fname(k, pid_, "f"), fname(k, pid_, "t")
    with open(os.path.join(D, f), "wb") as fh:
        fh.write(enc(k, full_bytes))
    with open(os.path.join(D, t), "wb") as fh:
        fh.write(enc(k, thumb_bytes))
    data["photos"].append({"id": pid_, "f": f, "t": t, "w": w, "h": h})


def add_photo(k, data, pid_, path):
    im = open_image(path)
    full, (w, h) = jpeg(im, 1500, 82)
    thumb, _ = jpeg(im, 900, 76)
    write_photo(k, data, pid_, full, thumb, w, h)


def read_lists(path):
    with open(path) as f:
        lists = json.load(f)
    out = {}
    for c in CATS:
        names = [n for n in lists.get(c, []) if n.lower().endswith(IMG_EXT)]
        out[c] = names
    return out


def cmd_missing(a):
    k = get_key()
    data = load_data(k)
    have = {p["id"] for p in data["photos"]}
    lists = read_lists(a.lists)
    res = {c: [n for n in lists[c] if pid(n) not in have] for c in CATS}
    print(json.dumps(res, ensure_ascii=False, indent=1))


def cmd_sync(a):
    k = get_key()
    data = load_data(k)
    lists = read_lists(a.lists)
    old = {c: [data["photos"][i]["id"] for i in data["cats"].get(c, [])] for c in CATS}
    want = {c: sorted({pid(n) for n in lists[c]}, key=order) for c in CATS}
    newpaths = {}
    if a.new and os.path.isdir(a.new):
        for root, _, files in os.walk(a.new):
            for fn in files:
                newpaths.setdefault(pid(fn), os.path.join(root, fn))
    have = {p["id"] for p in data["photos"]}
    added, failed = [], []
    for c in CATS:
        for i in want[c]:
            if i in have or i in added or i in failed:
                continue
            if i in newpaths:
                try:
                    add_photo(k, data, i, newpaths[i])
                    added.append(i)
                except Exception as e:  # noqa
                    failed.append(i)
                    print("echec", i, e, file=sys.stderr)
            else:
                failed.append(i)
    have = {p["id"] for p in data["photos"]}
    want = {c: [i for i in want[c] if i in have] for c in CATS}
    used = set(sum(want.values(), []))
    removed = [p for p in data["photos"] if p["id"] not in used]
    for p in removed:
        for fn in (p["f"], p["t"]):
            fp = os.path.join(D, fn)
            if os.path.exists(fp):
                os.remove(fp)
    data["photos"] = [p for p in data["photos"] if p["id"] in used]
    idx = {p["id"]: n for n, p in enumerate(data["photos"])}
    data["cats"] = {c: [idx[i] for i in want[c]] for c in CATS}
    changed = bool(added or removed or old != want)
    if changed:
        save_data(k, data)
    summary = {
        "changed": changed,
        "added": added,
        "removed": [p["id"] for p in removed],
        "failed": failed,
        "moved_or_reordered": {c: old[c] != want[c] for c in CATS},
        "totals": {c: len(want[c]) for c in CATS},
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))


def cmd_stats(a):
    k = get_key()
    data = load_data(k)
    print(json.dumps({c: len(data["cats"].get(c, [])) for c in CATS}))


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    m = sp.add_parser("missing"); m.add_argument("--lists", required=True); m.set_defaults(fn=cmd_missing)
    s = sp.add_parser("sync"); s.add_argument("--lists", required=True); s.add_argument("--new"); s.set_defaults(fn=cmd_sync)
    t = sp.add_parser("stats"); t.set_defaults(fn=cmd_stats)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
