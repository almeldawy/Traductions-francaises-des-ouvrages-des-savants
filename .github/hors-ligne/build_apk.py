#!/usr/bin/env python3
"""
Assemble « Applications-Android-APK.zip » : tous les fichiers APK de l'APK Store,
rangés par catégorie, pour les copier sur un téléphone Android.

La liste est lue dans store.html (tableau APPS, champ « apk ») : ajouter une
application au store suffit pour qu'elle entre dans ce ZIP.

Utilisation :  python3 build_apk.py --site <dossier du dépôt> --work <dossier temporaire>
"""
import argparse, datetime, json, os, shutil, subprocess, sys, time, urllib.request, zipfile
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build import ascii_name, ONLINE_HOME  # noqa: E402

ROOT = "Applications-Android-APK"
ZIP_NAME = ROOT + ".zip"
EXCLUDE = set()   # identifiants (champ « id » du store) à ne pas mettre dans ce ZIP


def read_store(store_html):
    js = r"""
    const s=require('fs').readFileSync(process.argv[1],'utf8');
    const grab=(start,end)=>{const i=s.indexOf(start); if(i<0) throw new Error('introuvable: '+start);
      const j=s.indexOf(end,i); return s.slice(i+start.length-1, j+end.length-1);};
    const APPS=new Function('return '+grab('const APPS = [','\n];'))();
    const CATS=new Function('return '+grab('const CATS = {','};'))();
    console.log(JSON.stringify({APPS,CATS}));
    """
    out = subprocess.run(["node", "-e", js, store_html], capture_output=True, text=True, check=True).stdout
    d = json.loads(out)
    return d["APPS"], d["CATS"]


def download(url, dest):
    last = None
    for k in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "zip-apk"})
            with urllib.request.urlopen(req, timeout=180) as r, open(dest, "wb") as fh:
                shutil.copyfileobj(r, fh)
            with open(dest, "rb") as fh:
                if fh.read(2) != b"PK":          # un APK est une archive ZIP
                    raise ValueError("fichier reçu qui n'est pas un APK")
            return
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(5 * (k + 1))
    raise RuntimeError(f"{url} : {last}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True)
    ap.add_argument("--work", required=True)
    a = ap.parse_args()

    apps, cats = read_store(os.path.join(a.site, "store.html"))
    order = list(cats.keys())
    folder = {k: f"{i+1} - {ascii_name(v)}" for i, (k, v) in enumerate(cats.items())}

    out = os.path.join(a.work, ROOT)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)

    done, failed, used = [], [], set()
    for app in sorted(apps, key=lambda x: order.index(x["cat"]) if x["cat"] in order else 99):
        if not app.get("apk") or app["id"] in EXCLUDE:
            continue
        d = folder.get(app["cat"], f"{len(order)+1} - Autres")
        name = ascii_name(app["name"]); base = name; n = 2
        while (d, name.lower()) in used:
            name = f"{base} ({n})"; n += 1
        used.add((d, name.lower()))
        os.makedirs(os.path.join(out, d), exist_ok=True)
        dest = os.path.join(out, d, name + ".apk")
        try:
            download(app["apk"], dest)
            done.append(app)
            print(f"  + {d}/{name}.apk  ({os.path.getsize(dest)/1048576:.1f} Mo)")
        except Exception as e:  # noqa: BLE001
            failed.append(app["id"])
            if os.path.exists(dest):
                os.remove(dest)
            print(f"  ! échec : {app['id']} — {e}", file=sys.stderr)

    now = datetime.datetime.now(ZoneInfo("Europe/Paris"))
    date_fr = now.strftime("%d/%m/%Y")
    n_books = sum(1 for x in done if x["type"] == "book")
    n_tools = len(done) - n_books
    lines = [
        "APPLICATIONS ANDROID (APK) — BIBLIOTHÈQUE DES TRADUCTIONS",
        f"Mise à jour du {date_fr} : {n_books} livres et {n_tools} outils.",
        "",
        "Installer sur un téléphone Android :",
        "1. Décompressez ce fichier ZIP (sur le téléphone avec l'appli « Fichiers »,",
        "   ou sur l'ordinateur puis copiez les fichiers .apk sur le téléphone).",
        "2. Touchez le fichier .apk de l'application voulue.",
        "3. Si Android le demande, autorisez « Installer des applis inconnues » pour",
        "   l'appli « Fichiers » (ou votre navigateur), puis touchez « Installer ».",
        "",
        "Les livres sont rangés par catégorie, les outils dans le dernier dossier.",
        "Pour une mise à jour, réinstallez simplement le nouvel APK par-dessus l'ancien :",
        "vos marque-pages et réglages sont conservés.",
        "",
        "APK Store : " + ONLINE_HOME + "store.html",
    ]
    with open(os.path.join(out, "Mode d'emploi.txt"), "w", encoding="utf-8-sig", newline="\r\n") as fh:
        fh.write("\n".join(lines) + "\n")

    zpath = os.path.join(a.work, ZIP_NAME)
    if os.path.exists(zpath):
        os.remove(zpath)
    # les APK sont déjà compressés : on les range sans recompresser
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_STORED) as z:
        for root, dirs, files in os.walk(out):
            dirs.sort(); files.sort()
            for f in files:
                p = os.path.join(root, f)
                z.write(p, os.path.relpath(p, a.work),
                        compress_type=zipfile.ZIP_DEFLATED if f.endswith(".txt") else zipfile.ZIP_STORED)
    size = os.path.getsize(zpath)
    json.dump({"date": now.isoformat(timespec="minutes"), "books": n_books, "tools": n_tools,
               "size": size, "failed": failed},
              open(os.path.join(a.work, "resume-apk.json"), "w"), ensure_ascii=False)
    print(f"ZIP APK : {zpath} — {size/1048576:.1f} Mo, {n_books} livres, {n_tools} outils, échecs : {failed}")
    if not done:
        sys.exit(1)


if __name__ == "__main__":
    main()
