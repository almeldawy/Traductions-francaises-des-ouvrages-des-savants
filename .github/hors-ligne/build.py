#!/usr/bin/env python3
"""
Assemble « Bibliotheque-hors-ligne.zip » : tous les livres et outils de la
Salafithèque (Bibliothèque des traductions), rangés par catégorie, lisibles sans Internet.

La liste n'est écrite nulle part ici : elle est lue dans index.html
(tableau BOOKS pour les livres, cartes « Outils utiles » pour les outils).
Ajouter un livre ou un outil à la Bibliothèque suffit donc pour qu'il
entre dans le ZIP à la prochaine reconstruction.

Utilisation :  python3 build.py --site <dossier du dépôt> --work <dossier temporaire>
"""
import argparse, datetime, json, os, re, shutil, subprocess, sys, unicodedata, zipfile
from urllib.parse import quote
from zoneinfo import ZoneInfo

# ---------------------------------------------------------------------------
# À MODIFIER SI BESOIN
# Outils ou livres à NE PAS mettre dans le ZIP (nom du dépôt GitHub).
# - quranradio : demande forcément Internet
EXCLUDE = {"quranradio"}
# ---------------------------------------------------------------------------

OWNER = "almeldawy"
SITE_REPO = "Traductions-francaises-des-ouvrages-des-savants"
PAGES = f"https://{OWNER}.github.io/"
ONLINE_HOME = PAGES + SITE_REPO + "/"
ROOT = "Bibliotheque-hors-ligne"
HOME_NAME = "Ouvrir la bibliothèque.html"
ZIP_NAME = "Bibliotheque-hors-ligne.zip"

# Fichiers techniques jamais copiés (premier niveau du dépôt)
SKIP_TOP = {".git", ".github", "apk", "android", "android-app", "_outils", "tests",
            "README.md", ".gitignore", ".nojekyll", "modifications apportées.txt"}
SKIP_EXT = {".apk", ".aab", ".keystore", ".jks"}


# ---------------------------------------------------------------------------
# Adaptations pour la lecture depuis l'ordinateur (fichiers ouverts sans serveur)
# Chrome refuse fetch() sur les fichiers locaux : les données JSON d'Al-Mushaf sont
# converties en petits scripts (dossier off/) qu'un « aiguillage » charge à la demande.
# Les polices de calligraphie QCF4 ne sont pas redistribuables (licence) : comme dans
# l'APK publique, elles restent chargées depuis Internet (CDN public).
MUSHAF_SHIM = r"""/* Aiguillage hors ligne (ajouté seulement dans le ZIP) */
(function(){
  if (location.protocol !== 'file:') return;
  try { delete Window.prototype.caches; delete window.caches; } catch (e) {}
  var base = new URL('.', location.href).href, reg = {}, wait = {};
  window.__OFF = function(k, v){ reg[k] = v; (wait[k] || []).forEach(function(f){ f(); }); delete wait[k]; };
  function load(k){
    if (k in reg) return Promise.resolve(reg[k]);
    return new Promise(function(res, rej){
      var first = !wait[k]; (wait[k] = wait[k] || []).push(function(){ res(reg[k]); });
      if (!first) return;
      var s = document.createElement('script');
      s.src = 'off/' + k.split('/').map(encodeURIComponent).join('/') + '.js';
      s.onload = function(){ s.remove(); };
      s.onerror = function(){ delete wait[k]; s.remove(); rej(new TypeError('Failed to fetch')); };
      document.head.appendChild(s);
    });
  }
  var nf = window.fetch.bind(window);
  window.fetch = function(input, init){
    var u = new URL(typeof input === 'string' ? input : input.url, location.href).href;
    if (u.indexOf(base) === 0) {
      var k = decodeURIComponent(u.slice(base.length).split(/[?#]/)[0]);
      if (/^data\/.+\.json$/.test(k)) return load(k).then(function(t){
        return new Response(t, { status: 200, headers: { 'Content-Type': 'application/json; charset=utf-8' } });
      });
    }
    return nf(input, init);
  };
})();
"""


def adapt_mushaf(dest):
    import base64
    data = os.path.join(dest, "data")
    for root, _, files in os.walk(data):
        for f in files:
            if not f.endswith(".json"):
                continue
            p = os.path.join(root, f)
            key = os.path.relpath(p, dest).replace(os.sep, "/")
            txt = open(p, encoding="utf-8").read()
            o = os.path.join(dest, "off", key + ".js")
            os.makedirs(os.path.dirname(o), exist_ok=True)
            with open(o, "w", encoding="utf-8") as fh:
                fh.write("__OFF(" + json.dumps(key) + "," + json.dumps(txt, ensure_ascii=False) + ");\n")
            os.remove(p)
    # polices de l'interface (Naskh) intégrées dans la feuille de style
    css_p = os.path.join(dest, "styles.css")
    if os.path.exists(css_p):
        css = open(css_p, encoding="utf-8").read()
        def emb(m):
            fp = os.path.join(dest, m.group(1))
            if not os.path.exists(fp):
                return m.group(0)
            return "url(data:font/woff2;base64," + base64.b64encode(open(fp, "rb").read()).decode() + ")"
        css = re.sub(r"url\((fonts/ui/[^)]+\.woff2)\)", emb, css)
        open(css_p, "w", encoding="utf-8").write(css)
    idx = os.path.join(dest, "index.html")
    h = open(idx, encoding="utf-8").read()
    h = re.sub(r'\s*<link rel="(?:preload|manifest)"[^>]*>', "", h)
    h = h.replace('<script src="version.js"></script>', '<script src="offline-shim.js"></script>\n<script src="version.js"></script>', 1)
    open(idx, "w", encoding="utf-8").write(h)
    open(os.path.join(dest, "offline-shim.js"), "w", encoding="utf-8").write(MUSHAF_SHIM)
    for f in ("sw.js", "manifest.webmanifest"):
        fp = os.path.join(dest, f)
        if os.path.exists(fp):
            os.remove(fp)


ADAPT = {"al-mushaf": adapt_mushaf}


def ascii_name(s, maxlen=90):
    """Nom de dossier sans accents ni caractères interdits sous Windows."""
    s = s.replace("ʿ", "").replace("ʾ", "").replace("’", "'").replace("«", "").replace("»", "")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.encode("ascii", "ignore").decode()
    s = re.sub(r'\s*:\s*', " - ", s)
    s = re.sub(r'[<>"/\\|?*]', "", s)
    s = re.sub(r"\s+", " ", s).strip(" .-")
    if len(s) > maxlen:
        s = s[:maxlen].rsplit(" ", 1)[0].strip(" .-,")
    return s or "Sans titre"


def read_catalogue(index_html):
    """Lit BOOKS et LABELS (JavaScript) avec Node, et les outils dans le HTML."""
    js = r"""
    const fs=require('fs'); const s=fs.readFileSync(process.argv[1],'utf8');
    const grab=(start,end)=>{const i=s.indexOf(start); if(i<0) throw new Error('introuvable: '+start);
      const j=s.indexOf(end,i); return s.slice(i+start.length-1, j+end.length-1);};
    const BOOKS=new Function('return '+grab('const BOOKS = [','\n];'))();
    const LABELS=new Function('return '+grab('const LABELS = {','};'))();
    console.log(JSON.stringify({BOOKS,LABELS}));
    """
    out = subprocess.run(["node", "-e", js, index_html], capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    html = open(index_html, encoding="utf-8").read()
    sec = html[html.index('class="extras-grid"'):]
    sec = sec[:sec.index("</section>")]
    tools = []
    for m in re.finditer(r'<a class="extra"[^>]*href="([^"]+)".*?<b>(.*?)</b>', sec, re.S):
        tools.append({"url": m.group(1), "fr": re.sub("<[^>]+>", "", m.group(2)).strip()})
    return data["BOOKS"], data["LABELS"], tools


def repo_of(url):
    m = re.match(re.escape(PAGES) + r"([^/]+)/?", url)
    return m.group(1) if m else None


def fetch_repo(repo, cache):
    dest = os.path.join(cache, repo)
    if not os.path.isdir(dest):
        subprocess.run(["git", "clone", "-q", "--depth", "1",
                        f"https://github.com/{OWNER}/{repo}.git", dest], check=True)
    return dest


def copy_site(src, dst):
    for root, dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        if rel == ".":
            dirs[:] = [d for d in dirs if d not in SKIP_TOP]
            files = [f for f in files if f not in SKIP_TOP]
        dirs[:] = [d for d in dirs if d != ".git"]
        for f in files:
            if os.path.splitext(f)[1].lower() in SKIP_EXT:
                continue
            os.makedirs(os.path.join(dst, rel), exist_ok=True)
            shutil.copy2(os.path.join(root, f), os.path.join(dst, rel, f))


def url_path(*parts):
    return "/".join(quote(p) for p in parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True, help="dossier du dépôt de la Bibliothèque")
    ap.add_argument("--work", required=True, help="dossier de travail")
    a = ap.parse_args()

    books, labels, tools = read_catalogue(os.path.join(a.site, "index.html"))
    cat_keys = list(labels.keys())
    cat_dir = {k: f"{i+1} - {ascii_name(v)}" for i, (k, v) in enumerate(labels.items())}
    tools_dir = f"{len(cat_keys)+1} - Outils"

    out = os.path.join(a.work, ROOT)
    cache = os.path.join(a.work, "depots")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out); os.makedirs(cache, exist_ok=True)

    # 1. Plan de rangement : dépôt -> (catégorie, dossier)
    plan, used = {}, set()
    def place(repo, folder, title):
        name = ascii_name(title); base = name; n = 2
        while (folder, name.lower()) in used:
            name = f"{base} ({n})"; n += 1
        used.add((folder, name.lower()))
        plan[repo] = (folder, name)

    for b in books:
        repo = repo_of(b.get("url", ""))
        if not repo or repo in EXCLUDE or repo in plan:
            continue
        first = b["cat"].split(" ")[0]
        place(repo, cat_dir.get(first, cat_dir[cat_keys[0]]), b["fr"])
    for t in tools:
        repo = repo_of(t["url"])
        if not repo or repo in EXCLUDE or repo in plan:
            continue
        place(repo, tools_dir, t["fr"])

    # 2. Récupération et copie
    failed = []
    for repo, (folder, name) in plan.items():
        try:
            src = fetch_repo(repo, cache)
        except subprocess.CalledProcessError:
            failed.append(repo); continue
        copy_site(src, os.path.join(out, folder, name))
        if repo in ADAPT:
            ADAPT[repo](os.path.join(out, folder, name))
        print(f"  + {folder}/{name}  ({repo})")
    for r in failed:
        plan.pop(r)
        print(f"  ! échec du téléchargement : {r}", file=sys.stderr)

    # 3. Liens : les adresses en ligne deviennent des chemins locaux
    link_re = re.compile(r'((?:href|src)\s*=\s*["\'])' + re.escape(PAGES) + r'([A-Za-z0-9_.-]+)/([^"\'#?]*)')

    def localise(text, here_dir):
        """here_dir : dossier du fichier, relatif à la racine du ZIP."""
        def rep(m):
            repo, rest = m.group(2), m.group(3)
            if repo == SITE_REPO and rest in ("", "index.html"):
                target = HOME_NAME
            elif repo in plan:
                folder, name = plan[repo]
                target = f"{folder}/{name}/{rest or 'index.html'}"
                if target.endswith("/"):
                    target += "index.html"
            else:
                return m.group(0)
            rel = os.path.relpath(target, here_dir or ".")
            return m.group(1) + url_path(*rel.split(os.sep))
        return link_re.sub(rep, text)

    for repo, (folder, name) in plan.items():
        base = os.path.join(out, folder, name)
        for root, _, files in os.walk(base):
            for f in files:
                if not f.endswith(".html"):
                    continue
                p = os.path.join(root, f)
                try:
                    t = open(p, encoding="utf-8").read()
                except UnicodeDecodeError:
                    continue
                n = localise(t, os.path.relpath(root, out))
                if n != t:
                    open(p, "w", encoding="utf-8").write(n)

    # 4. Page d'accueil locale (copie de la Bibliothèque)
    now = datetime.datetime.now(ZoneInfo("Europe/Paris"))
    date_fr = now.strftime("%d/%m/%Y")
    home = open(os.path.join(a.site, "index.html"), encoding="utf-8").read()

    def home_rep(m):
        repo = m.group(1)
        if repo in plan:
            folder, name = plan[repo]
            return url_path(folder, name, "index.html")
        return m.group(0)
    home = re.sub(re.escape(PAGES) + r"([A-Za-z0-9_.-]+)/(?=[\"'])", home_rep, home)
    home = home.replace('href="store.html"', f'href="{ONLINE_HOME}store.html"')
    note = (
        '<style>#offlineBanner,#zipCard,.zip-only-online,.dock a[href="#zipCard"]{display:none!important}'
        '.local-note{font:500 .82rem/1.4 "Roboto Flex",system-ui,sans-serif;text-align:center;'
        'padding:8px 14px;background:#e8f0fe;color:#174ea6}'
        '.local-note a{color:inherit;font-weight:700}'
        '@media (prefers-color-scheme:dark){.local-note{background:#1f2a3d;color:#c2d6ff}}</style>'
        f'<div class="local-note">Version hors ligne du {date_fr} · '
        f'<a href="{ONLINE_HOME}">dernière version en ligne</a></div>'
    )
    home = re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + note, home, count=1)
    open(os.path.join(out, HOME_NAME), "w", encoding="utf-8").write(home)
    for d in ("img", "audio"):  # images et sons de la page d'accueil (ex. l'adhan du minaret)
        if os.path.isdir(os.path.join(a.site, d)):
            shutil.copytree(os.path.join(a.site, d), os.path.join(out, d))
    for f in os.listdir(a.site):
        if f.lower().startswith(("favicon", "icon")) and os.path.isfile(os.path.join(a.site, f)):
            shutil.copy2(os.path.join(a.site, f), out)

    # 5. Mode d'emploi
    n_books = sum(1 for r, (f, _) in plan.items() if f != tools_dir)
    n_tools = len(plan) - n_books
    lines = [
        "SALAFITHÈQUE — VERSION HORS LIGNE",
        f"Mise à jour du {date_fr} : {n_books} livres et {n_tools} outils.",
        "",
        "1. Décompressez le fichier ZIP (Windows : clic droit > « Extraire tout… » ;",
        "   Mac : double-clic).",
        f"2. Ouvrez « {HOME_NAME} » : un clic sur un livre l'ouvre directement.",
        "3. Vous pouvez aussi ouvrir le fichier index.html de n'importe quel dossier.",
        "",
        "Aucune connexion n'est nécessaire pour lire. Sans Internet, les pages",
        "s'affichent avec une police de remplacement ; le texte reste entier.",
        "",
        "Les livres sont rangés par catégorie, les outils dans le dernier dossier.",
        "",
    ] + ([
        "Al-Mushaf : le texte, la traduction, le mot à mot et les tafsirs sont inclus.",
        "La calligraphie des pages (polices du Complexe du Roi Fahd, non redistribuables)",
        "se charge depuis Internet ; le navigateur la garde ensuite en mémoire.",
        "",
    ] if "al-mushaf" in plan else []) + [
        "Dernière version : " + ONLINE_HOME,
    ]
    with open(os.path.join(out, "Mode d'emploi.txt"), "w", encoding="utf-8-sig", newline="\r\n") as fh:
        fh.write("\n".join(lines) + "\n")

    # 6. Compression
    zpath = os.path.join(a.work, ZIP_NAME)
    if os.path.exists(zpath):
        os.remove(zpath)
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for root, dirs, files in os.walk(out):
            dirs.sort(); files.sort()
            for f in files:
                p = os.path.join(root, f)
                z.write(p, os.path.relpath(p, a.work))
    size = os.path.getsize(zpath)
    info = {"date": now.isoformat(timespec="minutes"), "books": n_books, "tools": n_tools,
            "size": size, "failed": failed}
    json.dump(info, open(os.path.join(a.work, "resume.json"), "w"), ensure_ascii=False)
    print(f"ZIP : {zpath} — {size/1048576:.1f} Mo, {n_books} livres, {n_tools} outils")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
