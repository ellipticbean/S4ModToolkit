"""
s4core.py - the engine behind S4 Mod Toolkit.

Everything here uses only the Python standard library, so nothing has to be
bought or installed besides Python itself.

Folder layout it works with (inside "Documents/Electronic Arts/The Sims 4"):
    Mods/            mods the game loads (ENABLED)
    Mods_Disabled/   same folder structure, but the game ignores it (DISABLED)
"""
import os
import sys
import json
import struct
import zipfile
import hashlib
import shutil
import threading
import re
import time
import datetime
import csv
import io
import subprocess
import glob
import uuid
import webbrowser
from urllib.parse import urlparse

APP_NAME = "S4 Mod Toolkit"
VERSION = "1.2.2"
MOD_EXTS = (".package", ".ts4script")
ARCHIVE_EXTS = (".zip", ".rar", ".7z")
IS_WIN = os.name == "nt"
GAME_EXES = ("TS4_x64.exe", "TS4_DX9_x64.exe", "TS4.exe")
STEAM_APP_ID = "1222670"

RESOURCE_CFG = (
    "Priority 500\n"
    "PackedFile *.package\n"
    "PackedFile */*.package\n"
    "PackedFile */*/*.package\n"
    "PackedFile */*/*/*.package\n"
    "PackedFile */*/*/*/*.package\n"
    "PackedFile */*/*/*/*/*.package\n"
)

# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------

def today():
    return datetime.date.today().isoformat()


def ts_to_date(ts):
    try:
        return datetime.date.fromtimestamp(ts).isoformat()
    except (OverflowError, OSError, ValueError):
        return ""


def norm(rel):
    return rel.replace("\\", "/").strip("/")


def human_size(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def clean_name(name, fallback="Mod"):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name or "").strip(" .")
    return (name[:60].strip(" .") or fallback)


def find_sims_dir():
    home = os.path.expanduser("~")
    candidates = [os.path.join(home, "Documents", "Electronic Arts", "The Sims 4")]
    candidates += glob.glob(os.path.join(home, "OneDrive*", "Documents", "Electronic Arts", "The Sims 4"))
    candidates += glob.glob(os.path.join(home, "OneDrive*", "Dokumente", "Electronic Arts", "Die Sims 4"))
    def score(c):
        gv = os.path.join(c, "GameVersion.txt")
        return (os.path.isdir(os.path.join(c, "Mods")), os.path.getmtime(gv) if os.path.isfile(gv) else 0)
    found = [c for c in candidates if os.path.isdir(c)]
    if found:
        return max(found, key=score)
    return candidates[0]


def find_mod_manager_db():
    """Where the (Overwolf/CurseForge) 'Sims 4 Mod Manager' keeps its database."""
    home = os.path.expanduser("~")
    pats = [os.path.join(home, "Documents", "Sims 4 Mod Manager Data", "db_cc.sqlite"),
            os.path.join(home, "OneDrive*", "Documents", "Sims 4 Mod Manager Data", "db_cc.sqlite"),
            os.path.join(home, "OneDrive*", "Dokumente", "Sims 4 Mod Manager Data", "db_cc.sqlite")]
    for p in pats:
        for hit in glob.glob(p):
            return hit
    return ""


GENERIC_FOLDERS = {"unknown", "misc", "other", "others", "cc", "new", "new cc", "downloads", "download",
                   "mods", "random", "stuff", "unsorted", "to sort", "tosort", "sort", "temp", "other cc",
                   "cas", "build buy", "build", "buy", "gameplay", "script", "scripts", "hair", "clothes",
                   "furniture", "decor", "objects", "makeup", "accessories", "shoes", "poses", "tuning"}


def name_prefix(filename):
    """Guess the creator tag at the start of a file name:
    '[W] Sodium Chair' -> 'W', 'SurelySims_CAS_x' -> 'SurelySims', '!adeepindigo_x' -> 'adeepindigo'."""
    stem = os.path.splitext(os.path.basename(filename))[0]
    m = re.match(r"^[!\s~_\-]*[\[(]([^\])]{1,30})[\])]", stem)
    if m:
        return m.group(1).strip()
    m = re.match(r"^[!\s~_\-]*([A-Za-z0-9]{2,40})(?:[_\-\s.]|$)", stem)
    if m:
        return m.group(1)
    return "(misc)"


def default_data_dir():
    base = os.environ.get("APPDATA") if IS_WIN else None
    base = base or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "S4ModToolkit")


def open_path(path):
    """Open a folder or file with the system's default program."""
    if IS_WIN:
        os.startfile(path)  # noqa
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def open_url(url):
    if not re.match(r"^https?://", url or "", re.I):
        raise ValueError("Only web links (http/https) can be opened.")
    webbrowser.open(url)


def game_running():
    if not IS_WIN:
        return False
    try:
        out = subprocess.run(["tasklist"], capture_output=True, text=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.lower()
        return any(exe.lower() in out for exe in GAME_EXES)
    except Exception:
        return False


# --------------------------------------------------------------------------
# where did this file come from? (works for ANY website)
# --------------------------------------------------------------------------

def read_download_source(path):
    """Windows remembers the web page a file was downloaded from (the
    'Zone.Identifier' stream). Chrome, Edge, Firefox and Opera all write it.
    Returns (page_url, download_url)."""
    if not IS_WIN:
        return "", ""
    try:
        with open(path + ":Zone.Identifier", "r", encoding="utf-8", errors="ignore") as f:
            text = f.read()
    except OSError:
        return "", ""
    info = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            info[k.strip().lower()] = v.strip()
    ref = info.get("referrerurl", "")
    host = info.get("hosturl", "")
    if not re.match(r"^https?://", host, re.I):
        host = ""
    if not re.match(r"^https?://", ref, re.I):
        ref = ""
    if ref.startswith("about:") or ref.startswith("blob:"):
        ref = ""
    return (ref or host), host


SITE_NAMES = [
    ("curseforge.com", "CurseForge"), ("forgecdn.net", "CurseForge"),
    ("patreon.com", "Patreon"), ("patreonusercontent.com", "Patreon"),
    ("thesimsresource.com", "The Sims Resource"), ("modthesims.info", "Mod The Sims"),
    ("tumblr.com", "Tumblr"), ("itch.io", "itch.io"), ("itch.zone", "itch.io"),
    ("simsfinds.com", "SimsFinds"), ("simfileshare.net", "SimFileShare"),
    ("nexusmods.com", "Nexus Mods"), ("deviantart.com", "DeviantArt"),
    ("mediafire.com", "MediaFire"), ("drive.google.com", "Google Drive"),
    ("googleusercontent.com", "Google Drive"), ("dropbox.com", "Dropbox"),
    ("dropboxusercontent.com", "Dropbox"), ("github.com", "GitHub"),
    ("githubusercontent.com", "GitHub"), ("ko-fi.com", "Ko-fi"),
    ("sims4studio.com", "Sims 4 Studio"), ("boosty.to", "Boosty"),
    ("discord.com", "Discord"), ("discordapp.com", "Discord"), ("discordapp.net", "Discord"),
    ("simsdom.com", "SimsDom"), ("sims4updates.net", "Sims4Updates"),
    ("ea.com", "EA"), ("mega.nz", "MEGA"), ("box.com", "Box"),
]


def site_from_url(url):
    if not url or re.match(r"^[a-zA-Z]:[\\/]|^\\\\|^file:", url):
        return ""   # a file path on this PC, not a website
    try:
        host = (urlparse(url if "://" in url else "https://" + url).hostname or "").lower()
    except ValueError:
        return ""
    for dom, name in SITE_NAMES:
        if host == dom or host.endswith("." + dom):
            return name
    return host[4:] if host.startswith("www.") else host


def guess_creator(url):
    """Pull a creator name out of common link styles."""
    if not url:
        return ""
    try:
        u = urlparse(url if "://" in url else "https://" + url)
    except ValueError:
        return ""
    host = (u.hostname or "").lower()
    parts = [p for p in u.path.split("/") if p]
    skip = {"posts", "post", "file", "c", "cw", "home", "search", "downloads", "download",
            "user", "members", "member", "artists", "sims4", "the-sims-4", "mods", "www"}
    if host.endswith(".tumblr.com") and host not in ("www.tumblr.com", "tumblr.com"):
        return host.split(".")[0]
    if host.endswith(".itch.io"):
        return host.split(".")[0]
    if host in ("tumblr.com", "www.tumblr.com") and parts:
        return parts[0]
    if host.endswith("patreon.com") and parts and parts[0].lower() not in skip:
        return parts[0]
    for key in ("members", "artists", "member", "user"):
        if key in [p.lower() for p in parts]:
            i = [p.lower() for p in parts].index(key)
            if i + 1 < len(parts):
                return parts[i + 1]
    return ""


# --------------------------------------------------------------------------
# reading .package files (DBPF format) and .ts4script files
# --------------------------------------------------------------------------

TYPE_NAMES = {
    0x034AEECB: "CAS part", 0xC0DB5AE7: "Object definition", 0x319E4F1D: "Catalog object",
    0x220557DA: "String table", 0x545AC67A: "SimData", 0x0354796A: "Skin tone",
    0x3C1AF1F2: "Thumbnail", 0x5B282D45: "Thumbnail", 0x3C2A8647: "Thumbnail",
    0x9C925813: "Thumbnail", 0xCD9DE247: "PNG image", 0x2F7D0004: "PNG image",
    0x00B2D882: "DDS image", 0x3453CF95: "RLE image", 0xBA856C78: "RLE image",
    0x015A1849: "Mesh (GEOM)", 0x01661233: "Model", 0x01D10F34: "Model LOD",
    0x8EAF13DE: "Rig", 0xD382BF57: "Footprint", 0xAC16FBEC: "Region map",
    0x0166038C: "Name map", 0x03B4C61D: "Light", 0xD3044521: "Slot",
    0x0D338A3A: "Bone delta", 0x105205BA: "Sim modifier", 0xC5F6763E: "Sim modifier",
    0x6017E896: "Buff tuning", 0xE882D22F: "Interaction tuning", 0x0C772E27: "Loot tuning",
    0x7DF2169C: "Snippet tuning", 0x03B33DDF: "Tuning", 0x62E94D38: "Combined tuning",
    0xCB5FDDC7: "Trait tuning", 0x0904DF10: "Situation tuning", 0x339BC5BD: "Object tuning",
    0x598F28E7: "Aspiration tuning", 0x2C70ADF8: "Lot tuning", 0xB61DE6B4: "Object tuning",
}
CAS_TYPES = {0x034AEECB, 0x0354796A}
BB_TYPES = {0xC0DB5AE7, 0x319E4F1D}
IMAGE_TYPES = {0x3C1AF1F2, 0x5B282D45, 0x3C2A8647, 0x9C925813, 0xCD9DE247, 0x2F7D0004,
               0x00B2D882, 0x3453CF95, 0xBA856C78}
ASSET_TYPES = IMAGE_TYPES | CAS_TYPES | BB_TYPES | {
    0x220557DA, 0x015A1849, 0x01661233, 0x01D10F34, 0x8EAF13DE, 0xD382BF57, 0xAC16FBEC,
    0x0166038C, 0x03B4C61D, 0xD3044521, 0x0D338A3A, 0x105205BA, 0xC5F6763E}


def type_name(t):
    return TYPE_NAMES.get(t, f"Type 0x{t:08X}")


def read_dbpf_index(path):
    """Return (major, minor, [(type, group, instance), ...]). Reads only the
    package's table of contents, so it is fast even for big files."""
    with open(path, "rb") as f:
        head = f.read(96)
        if len(head) < 96 or head[:4] != b"DBPF":
            raise ValueError("not a valid .package file")
        major, minor = struct.unpack_from("<II", head, 4)
        count = struct.unpack_from("<I", head, 36)[0]
        idx_size = struct.unpack_from("<I", head, 44)[0]
        pos = struct.unpack_from("<Q", head, 64)[0] or struct.unpack_from("<I", head, 40)[0]
        if count == 0:
            return major, minor, []
        f.seek(pos)
        data = f.read(idx_size)
    try:
        flags = struct.unpack_from("<I", data, 0)[0]
        off = 4
        ct = cg = ci = None
        if flags & 1:
            ct = struct.unpack_from("<I", data, off)[0]; off += 4
        if flags & 2:
            cg = struct.unpack_from("<I", data, off)[0]; off += 4
        if flags & 4:
            ci = struct.unpack_from("<I", data, off)[0]; off += 4
        out = []
        for _ in range(count):
            if ct is None:
                t = struct.unpack_from("<I", data, off)[0]; off += 4
            else:
                t = ct
            if cg is None:
                g = struct.unpack_from("<I", data, off)[0]; off += 4
            else:
                g = cg
            if ci is None:
                ih = struct.unpack_from("<I", data, off)[0]; off += 4
            else:
                ih = ci
            il, _offset, fsize, _mem = struct.unpack_from("<IIII", data, off); off += 16
            deleted = False
            if fsize & 0x80000000:
                comp = struct.unpack_from("<H", data, off)[0]; off += 4
                deleted = comp == 0xFFE0
            if not deleted:
                out.append((t, g, (ih << 32) | il))
        return major, minor, out
    except struct.error:
        raise ValueError("package index is damaged (file may be corrupt or partly downloaded)")


def analyze_package(path):
    res = {"problem": "", "category": "Other", "res_count": 0}
    try:
        if os.path.getsize(path) == 0:
            res["problem"] = "Empty file (0 bytes) - probably a failed download"
            return res
        major, minor, entries = read_dbpf_index(path)
    except (OSError, ValueError) as e:
        res["problem"] = f"Can't be read: {e}"
        return res
    if major == 2 and minor == 0:
        res["problem"] = "This looks like a Sims 3 package - it won't work in Sims 4"
    types = {t for t, _, _ in entries}
    res["res_count"] = len(entries)
    if types & CAS_TYPES:
        res["category"] = "CAS"
    elif types & BB_TYPES:
        res["category"] = "Build/Buy"
    elif types - ASSET_TYPES:
        res["category"] = "Gameplay"
    elif types == {0x220557DA} or types <= {0x220557DA} | IMAGE_TYPES:
        res["category"] = "Other"
    return res


def analyze_script(path):
    res = {"problem": "", "category": "Script", "modules": []}
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
    except (OSError, zipfile.BadZipFile) as e:
        res["problem"] = f"Script file is damaged: {e}"
        return res
    mods = set()
    for n in names:
        n = n.replace("\\", "/")
        if n.endswith(".pyc") or n.endswith(".py"):
            mods.add(n.rsplit(".", 1)[0])
    if not mods:
        res["problem"] = "Script file contains no Python code"
    res["modules"] = sorted(mods)
    return res


def file_hash(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def zip_sims_members(path):
    try:
        with zipfile.ZipFile(path) as z:
            return [i.filename for i in z.infolist()
                    if not i.is_dir() and os.path.splitext(i.filename)[1].lower() in MOD_EXTS
                    and "__MACOSX" not in i.filename]
    except (OSError, zipfile.BadZipFile):
        return []


# --------------------------------------------------------------------------
# background jobs (for long things like backups)
# --------------------------------------------------------------------------

class Job:
    def __init__(self, kind):
        self.id = uuid.uuid4().hex[:10]
        self.kind = kind
        self.progress = 0.0
        self.message = "Starting..."
        self.done = False
        self.error = ""
        self.result = None

    def as_dict(self):
        return {"id": self.id, "kind": self.kind, "progress": round(self.progress, 3),
                "message": self.message, "done": self.done, "error": self.error,
                "result": self.result}


# --------------------------------------------------------------------------
# the library
# --------------------------------------------------------------------------

DEFAULT_SETTINGS = {
    "sims_dir": "",
    "inbox_dirs": [],
    "backup_dir": "",
    "keep_backups": 5,
    "game_exe": "",
    "patch_date": "",          # blank = detect from GameVersion.txt
    "loose_install": "category",  # 'category' -> Mods/CAS, Mods/Build Buy ...; 'flat' -> Mods/
    "inbox_hidden": [],
    "theme": "light",
    "split_folders": [],
    "tour_done": False,
}

NEW_RECORD = {
    "source_url": "", "download_url": "", "site": "", "creator": "", "version": "",
    "tags": [], "notes": "", "status": "", "pinned": False, "added": "", "updated": "",
    "last_checked": "", "category": "", "category_manual": "", "sig": "", "modules": [],
    "res_count": 0, "problem": "", "hash": "",
}


class Library:
    def __init__(self, data_dir=None):
        self.lock = threading.RLock()
        self.data_dir = data_dir or default_data_dir()
        os.makedirs(self.data_dir, exist_ok=True)
        self.settings_path = os.path.join(self.data_dir, "settings.json")
        self.library_path = os.path.join(self.data_dir, "library.json")
        self.settings = dict(DEFAULT_SETTINGS)
        self.settings.update(self._load_json(self.settings_path, {}))
        if not self.settings["sims_dir"]:
            self.settings["sims_dir"] = find_sims_dir()
        home = os.path.expanduser("~")
        if not self.settings["inbox_dirs"]:
            self.settings["inbox_dirs"] = [os.path.join(home, "Downloads")]
        if not self.settings["backup_dir"]:
            self.settings["backup_dir"] = os.path.join(home, "Documents", "Sims 4 Mod Backups")
        lib = self._load_json(self.library_path, {})
        self.mods = lib.get("mods", {})
        self.profiles = lib.get("profiles", {})
        self.bisect = lib.get("bisect")
        self.history = lib.get("history", [])
        self.files = {}
        self.both_places = set()
        self.jobs = {}
        self.last_scan = 0

    # ---------- persistence ----------
    @staticmethod
    def _load_json(path, default):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return default

    def _write_json(self, path, data):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1, ensure_ascii=False)
        os.replace(tmp, path)

    def save(self):
        with self.lock:
            self._write_json(self.library_path, {
                "version": VERSION, "mods": self.mods, "profiles": self.profiles,
                "bisect": self.bisect, "history": self.history[-300:]})

    def save_settings(self):
        with self.lock:
            self._write_json(self.settings_path, self.settings)

    def log(self, text):
        self.history.append({"time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), "text": text})

    # ---------- paths ----------
    @property
    def sims_dir(self):
        return self.settings["sims_dir"]

    @property
    def mods_dir(self):
        return os.path.join(self.sims_dir, "Mods")

    @property
    def disabled_dir(self):
        return os.path.join(self.sims_dir, "Mods_Disabled")

    def root_for(self, enabled):
        return self.mods_dir if enabled else self.disabled_dir

    def patch_date(self):
        if self.settings.get("patch_date"):
            return self.settings["patch_date"], "set by you"
        gv = os.path.join(self.sims_dir, "GameVersion.txt")
        if os.path.isfile(gv):
            return ts_to_date(os.path.getmtime(gv)), "detected from GameVersion.txt"
        return "", "unknown"

    def game_version(self):
        gv = os.path.join(self.sims_dir, "GameVersion.txt")
        try:
            with open(gv, "rb") as f:
                raw = f.read(200)
            m = re.search(rb"\d+\.\d+\.\d+\.\d+", raw)
            return m.group(0).decode() if m else ""
        except OSError:
            return ""

    # ---------- scanning ----------
    def scan(self, job=None):
        with self.lock:
            files = {}
            self.both_places = set()
            for root, enabled in ((self.mods_dir, True), (self.disabled_dir, False)):
                if not os.path.isdir(root):
                    continue
                for dp, dns, fns in os.walk(root):
                    for fn in fns:
                        ext = os.path.splitext(fn)[1].lower()
                        if ext not in MOD_EXTS:
                            continue
                        ab = os.path.join(dp, fn)
                        rel = norm(os.path.relpath(ab, root))
                        if rel in files:
                            self.both_places.add(rel)
                            continue
                        try:
                            st = os.stat(ab)
                        except OSError:
                            continue
                        files[rel] = {"rel": rel, "abs": ab, "enabled": enabled, "size": st.st_size,
                                      "mtime": st.st_mtime, "ctime": st.st_ctime, "ext": ext}
            # records whose file vanished: maybe renamed/moved outside the app
            missing = {r: rec for r, rec in self.mods.items() if r not in files}
            by_sig = {}
            for r, rec in missing.items():
                if rec.get("sig"):
                    by_sig.setdefault(rec["sig"], []).append(r)
            total = max(1, len(files))
            for i, (rel, fi) in enumerate(files.items()):
                sig = f"{fi['size']}:{int(fi['mtime'])}"
                rec = self.mods.get(rel)
                if rec is None:
                    old = by_sig.get(sig)
                    if old:
                        rec = missing.pop(old.pop(0))  # carry details over to the new name
                    else:
                        rec = dict(NEW_RECORD)
                        rec["tags"] = []
                        t = min(fi["ctime"], fi["mtime"]) if IS_WIN else fi["mtime"]
                        rec["added"] = ts_to_date(t)
                    self.mods[rel] = rec
                for k, v in NEW_RECORD.items():
                    rec.setdefault(k, list(v) if isinstance(v, list) else v)
                if rec.get("sig") != sig:
                    info = analyze_package(fi["abs"]) if fi["ext"] == ".package" else analyze_script(fi["abs"])
                    rec.update(info)
                    rec["sig"] = sig
                    rec["hash"] = ""
                if not rec.get("source_url"):
                    page, dl = read_download_source(fi["abs"])
                    if page:
                        rec["source_url"], rec["download_url"] = page, dl
                        rec["site"] = site_from_url(page)
                        if not rec.get("creator"):
                            rec["creator"] = guess_creator(page)
                if job and i % 25 == 0:
                    job.progress = i / total
                    job.message = f"Scanning {i} of {len(files)}..."
            for r in list(self.mods):
                if r not in files:
                    del self.mods[r]
            self.files = files
            self.last_scan = time.time()
            self.save()
            return {"count": len(files)}

    def ensure_scanned(self):
        if not self.last_scan:
            self.scan()

    # ---------- listing ----------
    def unit_of(self, rel):
        return rel.split("/", 1)[0]

    def flags_for(self, rel, rec, fi, patch):
        flags = []
        if rec.get("problem"):
            flags.append("problem")
        if not rec.get("source_url"):
            flags.append("unsourced")
        if rec.get("status") == "broken":
            flags.append("broken")
        if rec.get("status") == "update":
            flags.append("update")
        cat = rec.get("category_manual") or rec.get("category")
        if patch and cat in ("Script", "Gameplay"):
            newest = max(rec.get("added") or "", rec.get("updated") or "", rec.get("last_checked") or "")
            if newest < patch:
                flags.append("patch")
        parts = rel.split("/")
        if (fi["ext"] == ".ts4script" and len(parts) > 2) or (fi["ext"] == ".package" and len(parts) > 6):
            flags.append("depth")
        if rec.get("pinned"):
            flags.append("pinned")
        return flags

    def mod_list(self):
        with self.lock:
            self.ensure_scanned()
            patch, _ = self.patch_date()
            out = []
            for rel, fi in self.files.items():
                rec = self.mods.get(rel, NEW_RECORD)
                name = os.path.splitext(os.path.basename(rel))[0]
                folder = os.path.dirname(rel)
                out.append({
                    "rel": rel, "name": name, "folder": folder, "ext": fi["ext"],
                    "enabled": fi["enabled"], "size": fi["size"],
                    "category": rec.get("category_manual") or rec.get("category") or "Other",
                    "auto_category": rec.get("category", ""),
                    "creator": rec.get("creator", ""), "site": site_from_url(rec.get("source_url", "")),
                    "source_url": rec.get("source_url", ""), "download_url": rec.get("download_url", ""),
                    "version": rec.get("version", ""), "tags": rec.get("tags", []),
                    "notes": rec.get("notes", ""), "status": rec.get("status", ""),
                    "pinned": rec.get("pinned", False), "added": rec.get("added", ""),
                    "updated": rec.get("updated", ""), "last_checked": rec.get("last_checked", ""),
                    "problem": rec.get("problem", ""), "res_count": rec.get("res_count", 0),
                    "modules": len(rec.get("modules", [])),
                    "flags": self.flags_for(rel, rec, fi, patch),
                })
            out.sort(key=lambda m: m["rel"].lower())
            return out

    def summary(self):
        with self.lock:
            self.ensure_scanned()
            patch, how = self.patch_date()
            en = sum(1 for f in self.files.values() if f["enabled"])
            return {
                "app": APP_NAME, "version": VERSION, "sims_dir": self.sims_dir,
                "sims_dir_ok": os.path.isdir(self.mods_dir), "total": len(self.files),
                "enabled": en, "disabled": len(self.files) - en,
                "size": sum(f["size"] for f in self.files.values()),
                "patch_date": patch, "patch_how": how, "game_version": self.game_version(),
                "bisect_active": bool(self.bisect), "theme": self.settings.get("theme", "light"),
                "tour_done": bool(self.settings.get("tour_done")),
                "data_dir": self.data_dir,
            }

    # ---------- moving files ----------
    def _cleanup_dirs(self, start, root):
        d = os.path.abspath(start)
        root = os.path.abspath(root)
        while d.startswith(root) and d != root:
            try:
                if os.listdir(d):
                    break
                os.rmdir(d)
            except OSError:
                break
            d = os.path.dirname(d)

    def _set_enabled(self, rel, enable):
        fi = self.files[rel]
        if fi["enabled"] == enable:
            return
        dst = os.path.join(self.root_for(enable), *rel.split("/"))
        if os.path.exists(dst):
            raise OSError(f"{rel}: a file with the same name is already in the other folder")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        src = fi["abs"]
        shutil.move(src, dst)
        self._cleanup_dirs(os.path.dirname(src), self.root_for(fi["enabled"]))
        fi["abs"], fi["enabled"] = dst, enable

    def set_enabled(self, rels, enable, log=True):
        with self.lock:
            self.ensure_scanned()
            moved, errors = 0, []
            enable = bool(enable)
            for rel in rels:
                if rel not in self.files:
                    continue
                try:
                    if self.files[rel]["enabled"] != enable:
                        self._set_enabled(rel, enable)
                        moved += 1
                except OSError as e:
                    errors.append(str(e))
            if log and moved:
                self.log(f"{'Enabled' if enable else 'Disabled'} {moved} file(s)")
            self.save()
            return {"moved": moved, "errors": errors}

    def _move_rel(self, rel, new_rel):
        """Move a file to a new spot inside the same root, keeping its details."""
        fi = self.files[rel]
        root = self.root_for(fi["enabled"])
        dst = os.path.join(root, *new_rel.split("/"))
        if os.path.exists(dst):
            raise OSError(f"Can't move {rel}: {new_rel} already exists")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.move(fi["abs"], dst)
        self._cleanup_dirs(os.path.dirname(fi["abs"]), root)
        fi = dict(fi, abs=dst, rel=new_rel)
        del self.files[rel]
        self.files[new_rel] = fi
        if rel in self.mods:
            self.mods[new_rel] = self.mods.pop(rel)

    def delete(self, rels):
        """'Delete' = move to the toolkit's Removed Mods folder, so it can be undone."""
        with self.lock:
            stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
            base = os.path.join(self.data_dir, "Removed Mods", stamp)
            n, errors = 0, []
            for rel in rels:
                fi = self.files.get(rel)
                if not fi:
                    continue
                dst = os.path.join(base, *rel.split("/"))
                try:
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.move(fi["abs"], dst)
                    self._cleanup_dirs(os.path.dirname(fi["abs"]), self.root_for(fi["enabled"]))
                    rec = self.mods.pop(rel, None)
                    if rec:
                        with open(dst + ".details.json", "w", encoding="utf-8") as f:
                            json.dump(rec, f, indent=1)
                    del self.files[rel]
                    n += 1
                except OSError as e:
                    errors.append(str(e))
            if n:
                self.log(f"Removed {n} file(s) (kept in Removed Mods/{stamp})")
            self.save()
            return {"removed": n, "errors": errors, "folder": base}

    # ---------- editing details ----------
    def update_meta(self, rels, fields):
        allowed = {"source_url", "creator", "version", "tags", "notes", "status", "pinned",
                   "category_manual", "last_checked"}
        with self.lock:
            n = 0
            for rel in rels:
                rec = self.mods.get(rel)
                if rec is None:
                    continue
                for k, v in fields.items():
                    if k not in allowed:
                        continue
                    if k == "tags" and isinstance(v, str):
                        v = [t.strip() for t in v.split(",") if t.strip()]
                    if k == "last_checked" and v == "today":
                        v = today()
                    if k == "pinned":
                        v = bool(v)
                    if k == "source_url":
                        v = (v or "").strip()
                        rec["site"] = site_from_url(v)
                        if v and not rec.get("creator") and "creator" not in fields:
                            rec["creator"] = guess_creator(v)
                    if k == "status" and v not in ("", "ok", "update", "broken"):
                        continue
                    rec[k] = v
                n += 1
            self.save()
            return {"updated": n}

    # ---------- health check ----------
    def health(self):
        with self.lock:
            self.scan()
            issues = []

            def add(kind, key, severity, title, detail, paths=(), fix=None):
                issues.append({"id": f"{kind}:{key}", "kind": kind, "severity": severity,
                               "title": title, "detail": detail, "paths": list(paths), "fix": fix})

            if not os.path.isdir(self.mods_dir):
                add("nomods", "x", "error", "Mods folder not found",
                    f"Looked in {self.mods_dir}. Check the Sims 4 folder in Settings.")
                return issues
            if not os.path.isfile(os.path.join(self.mods_dir, "Resource.cfg")):
                add("rcfg", "x", "error", "Resource.cfg is missing",
                    "This small file tells the game to look inside sub-folders of Mods. "
                    "Without it, mods in sub-folders may not load.", fix="Create Resource.cfg")
            # Options.ini
            ini = os.path.join(self.sims_dir, "Options.ini")
            if os.path.isfile(ini):
                vals = {}
                with open(ini, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if "=" in line:
                            k, v = line.split("=", 1)
                            vals[k.strip().lower()] = v.strip()
                if vals.get("modsdisabled", "0") == "1" or vals.get("scriptmodsenabled", "1") == "0":
                    add("ini", "x", "error", "Mods are switched off in the game's options",
                        "Options.ini says custom content or script mods are disabled "
                        "(this often happens after a game patch).",
                        fix="Turn mods + script mods on")
            patch, _ = self.patch_date()
            sizes = {}
            names = {}
            needs_check = []
            for rel, fi in self.files.items():
                rec = self.mods.get(rel, {})
                parts = rel.split("/")
                if fi["ext"] == ".ts4script" and len(parts) > 2:
                    add("sdepth", rel, "error", "Script mod is too deep in folders",
                        "Script mods (.ts4script) only work directly in Mods or ONE folder down. "
                        "The game will ignore this one.", [rel], fix="Move it up")
                if fi["ext"] == ".package" and len(parts) > 6:
                    add("pdepth", rel, "error", "Package is more than 5 folders deep",
                        "The game only looks 5 folders deep for .package files.", [rel], fix="Move it up")
                if rec.get("problem") and fi["enabled"]:
                    add("bad", rel, "error", rec["problem"], "Turning it off stops the game from trying to load it.", [rel], fix="Disable it")
                if rec.get("status") == "broken" and fi["enabled"]:
                    add("broken", rel, "warn", "Mod marked as broken is still enabled",
                        "You marked this mod as broken.", [rel], fix="Disable it")
                if fi["enabled"]:
                    sizes.setdefault(fi["size"], []).append(rel)
                    names.setdefault(os.path.basename(rel).lower(), []).append(rel)
                flags = self.flags_for(rel, rec, fi, patch)
                if "patch" in flags and fi["enabled"]:
                    needs_check.append(rel)
            for rel in sorted(self.both_places):
                add("both", rel, "warn", "Same file in Mods AND Mods_Disabled",
                    "The copy in Mods_Disabled is being ignored. Remove whichever one you don't need.", [rel])
            # duplicates (identical content)
            dup_groups = {}
            for size, rels in sizes.items():
                if len(rels) < 2 or size == 0:
                    continue
                for rel in rels:
                    rec = self.mods.get(rel)
                    if rec is None:
                        continue
                    if not rec.get("hash"):
                        try:
                            rec["hash"] = file_hash(self.files[rel]["abs"])
                        except OSError:
                            continue
                    dup_groups.setdefault(rec["hash"], []).append(rel)
            dup_rels = set()
            for h, rels in dup_groups.items():
                if len(rels) > 1:
                    rels.sort(key=lambda r: (r.count("/"), r.lower()))
                    dup_rels.update(rels)
                    add("dup", h, "warn", f"Exact duplicate: {os.path.basename(rels[0])}",
                        f"{len(rels)} identical copies are enabled. Fixing keeps the first one and disables the rest.",
                        rels, fix="Disable extra copies")
            for name, rels in names.items():
                if len(rels) > 1 and not set(rels) <= dup_rels:
                    add("samename", name, "warn", f"Two different files named {name}",
                        "Probably an old and a new version of the same mod. Keep only the newest.", rels)
            # archives sitting in Mods
            for dp, dns, fns in os.walk(self.mods_dir):
                for fn in fns:
                    ext = os.path.splitext(fn)[1].lower()
                    if ext not in ARCHIVE_EXTS:
                        continue
                    ab = os.path.join(dp, fn)
                    rel = norm(os.path.relpath(ab, self.mods_dir))
                    if ext == ".zip" and zip_sims_members(ab):
                        add("zip", rel, "warn", f"Unextracted zip in Mods: {fn}",
                            "The game can't read mods inside a .zip.", [rel], fix="Extract it")
                    elif ext != ".zip":
                        add("rar", rel, "warn", f"Unextracted archive in Mods: {fn}",
                            "The game can't read .rar/.7z files. Extract it with 7-Zip (free), then rescan.", [rel])
            # empty folders
            empties = []
            for dp, dns, fns in os.walk(self.mods_dir, topdown=False):
                if dp != self.mods_dir and not os.listdir(dp):
                    empties.append(norm(os.path.relpath(dp, self.mods_dir)))
            if empties:
                add("empty", "x", "info", f"{len(empties)} empty folder(s) in Mods",
                    "Harmless, just clutter.", empties, fix="Remove empty folders")
            if needs_check:
                add("patch", "x", "info", f"{len(needs_check)} script/gameplay mod(s) not checked since the last game patch ({patch})",
                    "Script and gameplay mods often break after patches. Check each creator's page for "
                    "updates, then mark them as checked in the Library.", needs_check)
            self.save()
            order = {"error": 0, "warn": 1, "info": 2}
            issues.sort(key=lambda i: order[i["severity"]])
            return issues

    def fix(self, issue_ids):
        with self.lock:
            if game_running():
                return {"fixed": 0, "errors": ["Close The Sims 4 first, then try again."]}
            issues = {i["id"]: i for i in self.health()}
            fixed, errors = 0, []
            for iid in issue_ids:
                i = issues.get(iid)
                if not i or not i["fix"]:
                    continue
                try:
                    k = i["kind"]
                    if k == "rcfg":
                        with open(os.path.join(self.mods_dir, "Resource.cfg"), "w", newline="\r\n") as f:
                            f.write(RESOURCE_CFG)
                    elif k == "ini":
                        self.fix_options_ini()
                    elif k == "sdepth":
                        rel = i["paths"][0]
                        parts = rel.split("/")
                        self._move_rel(rel, parts[0] + "/" + parts[-1])
                    elif k == "pdepth":
                        rel = i["paths"][0]
                        parts = rel.split("/")
                        self._move_rel(rel, "/".join(parts[:5] + [parts[-1]]))
                    elif k in ("bad", "broken"):
                        self._set_enabled(i["paths"][0], False)
                    elif k == "dup":
                        for rel in i["paths"][1:]:
                            self._set_enabled(rel, False)
                    elif k == "zip":
                        rel = i["paths"][0]
                        ab = os.path.join(self.mods_dir, *rel.split("/"))
                        target = os.path.join(os.path.dirname(ab), clean_name(os.path.splitext(os.path.basename(ab))[0]))
                        if os.path.relpath(target, self.mods_dir).count(os.sep) >= 1:
                            target = os.path.dirname(ab)  # keep script mods shallow
                        self._extract_zip(ab, target, {})
                        self._stash_original(ab)
                    elif k == "empty":
                        for dp, dns, fns in os.walk(self.mods_dir, topdown=False):
                            if dp != self.mods_dir and not os.listdir(dp):
                                os.rmdir(dp)
                    fixed += 1
                except OSError as e:
                    errors.append(f"{i['title']}: {e}")
            if fixed:
                self.log(f"Health check: fixed {fixed} issue(s)")
            self.save()
            self.scan()
            return {"fixed": fixed, "errors": errors}

    def fix_options_ini(self):
        ini = os.path.join(self.sims_dir, "Options.ini")
        shutil.copy2(ini, ini + ".backup")
        with open(ini, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.read().splitlines()
        out, seen = [], set()
        for line in lines:
            key = line.split("=", 1)[0].strip().lower() if "=" in line else ""
            if key == "modsdisabled":
                line = "modsdisabled = 0"; seen.add(key)
            elif key == "scriptmodsenabled":
                line = "scriptmodsenabled = 1"; seen.add(key)
            out.append(line)
        if "scriptmodsenabled" not in seen:
            out.append("scriptmodsenabled = 1")
        with open(ini, "w", encoding="utf-8", newline="\r\n") as f:
            f.write("\n".join(out) + "\n")

    def _stash_original(self, path):
        dst_dir = os.path.join(self.data_dir, "Installed Archives")
        os.makedirs(dst_dir, exist_ok=True)
        dst = os.path.join(dst_dir, os.path.basename(path))
        if os.path.exists(dst):
            base, ext = os.path.splitext(dst)
            dst = f"{base}_{int(time.time())}{ext}"
        shutil.move(path, dst)

    # ---------- conflicts ----------
    def conflicts(self, include_images=False, include_disabled=False):
        with self.lock:
            self.ensure_scanned()
            owners = {}
            failures = []
            for rel, fi in self.files.items():
                if fi["ext"] != ".package" or (not fi["enabled"] and not include_disabled):
                    continue
                try:
                    _, _, entries = read_dbpf_index(fi["abs"])
                except (OSError, ValueError):
                    failures.append(rel)
                    continue
                for key in set(entries):
                    if not include_images and key[0] in IMAGE_TYPES:
                        continue
                    if key[0] == 0x0166038C:  # name maps always repeat
                        continue
                    owners.setdefault(key, []).append(rel)
            groups = {}
            for key, rels in owners.items():
                if len(rels) < 2:
                    continue
                g = groups.setdefault(tuple(sorted(rels)), {})
                g[key[0]] = g.get(key[0], 0) + 1
            out = []
            for rels, types in groups.items():
                out.append({
                    "files": list(rels), "kind": "package",
                    "count": sum(types.values()),
                    "types": sorted(([type_name(t), c] for t, c in types.items()), key=lambda x: -x[1]),
                    "same_mod": len({self.unit_of(r) for r in rels}) == 1,
                })
            # script modules that exist in more than one .ts4script
            mod_owner = {}
            for rel, fi in self.files.items():
                if fi["ext"] != ".ts4script" or (not fi["enabled"] and not include_disabled):
                    continue
                for m in self.mods.get(rel, {}).get("modules", []):
                    if m.rsplit("/", 1)[-1] == "__init__" and "/" not in m:
                        continue
                    mod_owner.setdefault(m, []).append(rel)
            sgroups = {}
            for m, rels in mod_owner.items():
                if len(rels) > 1:
                    sgroups.setdefault(tuple(sorted(rels)), []).append(m)
            for rels, mods in sgroups.items():
                out.append({"files": list(rels), "kind": "script", "count": len(mods),
                            "types": [["Python modules", len(mods)]], "examples": mods[:5],
                            "same_mod": False})
            out.sort(key=lambda g: (g["same_mod"], -g["count"]))
            return {"groups": out, "unreadable": failures}

    # ---------- profiles ----------
    def list_profiles(self):
        return [{"name": n, "count": len(p.get("enabled", [])), "saved": p.get("saved", "")}
                for n, p in sorted(self.profiles.items(), key=lambda x: x[0].lower())]

    def save_profile(self, name):
        with self.lock:
            self.ensure_scanned()
            name = (name or "").strip()[:60]
            if not name:
                raise ValueError("Give the profile a name.")
            self.profiles[name] = {"enabled": sorted(r for r, f in self.files.items() if f["enabled"]),
                                   "saved": datetime.datetime.now().strftime("%Y-%m-%d %H:%M")}
            self.save()
            return self.list_profiles()

    def apply_profile(self, name, new_files="keep"):
        with self.lock:
            self.scan()
            p = self.profiles.get(name)
            if not p:
                raise ValueError("No such profile.")
            want = set(p["enabled"])
            known = set().union(*[set(x["enabled"]) for x in self.profiles.values()]) if self.profiles else set()
            enable, disable = [], []
            for rel, fi in self.files.items():
                rec = self.mods.get(rel, {})
                if rec.get("pinned"):
                    target = True
                elif rel in want:
                    target = True
                elif new_files == "keep" and rel not in known:
                    target = fi["enabled"]   # mods added after the profile was saved stay as they are
                else:
                    target = False
                (enable if target else disable).append(rel)
            a = self.set_enabled(enable, True, log=False)
            b = self.set_enabled(disable, False, log=False)
            self.log(f"Applied profile '{name}'")
            self.save()
            return {"moved": a["moved"] + b["moved"], "errors": a["errors"] + b["errors"]}

    def delete_profile(self, name):
        with self.lock:
            self.profiles.pop(name, None)
            self.save()
            return self.list_profiles()

    # ---------- 50/50 finder ----------
    def bisect_status(self):
        b = self.bisect
        if not b:
            return {"active": False}
        return {"active": True, "round": b["round"], "suspects": len(b["suspects"]),
                "testing": b["testing"], "found": b.get("found"),
                "rounds_left": max(0, (len(b["suspects"]) - 1).bit_length()),
                "suspect_names": b["suspects"][:200], "history": b.get("history", [])}

    def _bisect_apply(self):
        b = self.bisect
        on_units = set(b["testing"])
        original = set(b["original"])
        enable, disable = [], []
        for rel in self.files:
            rec = self.mods.get(rel, {})
            on = rel in original and (self.unit_of(rel) in on_units or rec.get("pinned"))
            (enable if on else disable).append(rel)
        self.set_enabled(disable, False, log=False)
        self.set_enabled(enable, True, log=False)

    def bisect_start(self):
        with self.lock:
            if self.bisect:
                raise ValueError("A 50/50 test is already running.")
            self.scan()
            original = sorted(r for r, f in self.files.items() if f["enabled"])
            units = sorted({self.unit_of(r) for r in original
                            if not self.mods.get(r, {}).get("pinned")}, key=str.lower)
            if len(units) < 2:
                raise ValueError("You need at least 2 enabled mods/folders to run a 50/50 test.")
            self.bisect = {"original": original, "suspects": units, "round": 1, "history": []}
            self.bisect["testing"] = units[: (len(units) + 1) // 2]
            self._bisect_apply()
            self.log("Started 50/50 test")
            self.save()
            return self.bisect_status()

    def bisect_answer(self, still_broken):
        with self.lock:
            b = self.bisect
            if not b:
                raise ValueError("No 50/50 test is running.")
            testing = set(b["testing"])
            b["history"].append(f"Round {b['round']}: {len(testing)} on -> "
                                f"{'problem still there' if still_broken else 'problem gone'}")
            if still_broken:
                b["suspects"] = [u for u in b["suspects"] if u in testing]
            else:
                b["suspects"] = [u for u in b["suspects"] if u not in testing]
            if not b["suspects"]:
                b["found"] = "__none__"
                b["testing"] = []
            elif len(b["suspects"]) == 1:
                b["found"] = b["suspects"][0]
                b["testing"] = []
            else:
                b["round"] += 1
                b["testing"] = b["suspects"][: (len(b["suspects"]) + 1) // 2]
                self._bisect_apply()
            self.save()
            return self.bisect_status()

    def bisect_stop(self, disable_found=False):
        with self.lock:
            b = self.bisect
            if not b:
                return {"active": False}
            self.scan()
            original = set(b["original"])
            found = b.get("found")
            enable, disable = [], []
            for rel in self.files:
                on = rel in original
                if disable_found and found and found != "__none__" and self.unit_of(rel) == found:
                    on = False
                    self.mods.get(rel, {})["status"] = "broken"
                (enable if on else disable).append(rel)
            self.set_enabled(disable, False, log=False)
            self.set_enabled(enable, True, log=False)
            self.bisect = None
            self.log("Finished 50/50 test" + (f" - culprit: {found}" if found and found != "__none__" else ""))
            self.save()
            return {"active": False}

    # ---------- error logs ----------
    def error_files(self):
        found = []
        pats = ["lastException*.txt", "lastUIException*.txt", "lastCrash*.txt", "*exception*.txt", "*exception*.html"]
        seen = set()
        for pat in pats:
            for p in glob.glob(os.path.join(self.sims_dir, pat)):
                seen.add(os.path.abspath(p))
        if os.path.isdir(self.mods_dir):
            for dp, dns, fns in os.walk(self.mods_dir):
                for fn in fns:
                    low = fn.lower()
                    if "exception" in low and os.path.splitext(low)[1] in (".txt", ".html", ".log"):
                        seen.add(os.path.abspath(os.path.join(dp, fn)))
        for p in seen:
            try:
                st = os.stat(p)
            except OSError:
                continue
            found.append({"path": p, "name": os.path.basename(p), "size": st.st_size,
                          "time": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                          "mtime": st.st_mtime})
        found.sort(key=lambda f: -f["mtime"])
        return found

    def read_error(self, path):
        with self.lock:
            self.ensure_scanned()
            allowed = {f["path"] for f in self.error_files()}
            if os.path.abspath(path) not in allowed:
                raise ValueError("That isn't one of the error log files.")
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                text = f.read(3_000_000)
            plain = re.sub(r"<[^>]+>", " ", text) if path.lower().endswith(".html") else text
            plain = plain.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&").replace("&quot;", '"')
            low = plain.lower().replace("\\", "/")
            generic = {"sims4", "scripts", "lib", "core", "server", "simulation", "base", "python",
                       "__init__", "mods", "main", "util", "utils", "tuning", "objects"}
            suspects = {}
            for rel, fi in self.files.items():
                rec = self.mods.get(rel, {})
                reasons = []
                if fi["ext"] == ".ts4script":
                    roots = {m.split("/")[0].lower() for m in rec.get("modules", [])}
                    for r in roots - generic:
                        if len(r) >= 3 and re.search(r"(?<![a-z0-9_])" + re.escape(r) + r"[/.]", low):
                            reasons.append(f"its code ({r}) appears in the error")
                            break
                stem = os.path.splitext(os.path.basename(rel))[0].lower()
                if len(stem) >= 5 and stem in low:
                    reasons.append("its file name appears in the error")
                unit = self.unit_of(rel).lower()
                if unit != os.path.basename(rel).lower() and len(unit) >= 5 and unit in low and not reasons:
                    reasons.append("its folder name appears in the error")
                if reasons:
                    strong = not (len(reasons) == 1 and reasons[0].startswith("its folder"))
                    suspects[rel] = {"rel": rel, "reasons": reasons, "enabled": fi["enabled"], "strong": strong}
            out = sorted(suspects.values(), key=lambda x: (not x["strong"], x["rel"].lower()))
            return {"text": plain[:400000], "suspects": out}

    def delete_error_logs(self, paths):
        """Error logs are written by the game/mods and are safe to delete."""
        with self.lock:
            allowed = {f["path"] for f in self.error_files()}
            n, errors = 0, []
            for p in paths:
                p = os.path.abspath(p)
                if p not in allowed:
                    continue
                try:
                    os.remove(p)
                    n += 1
                except OSError as e:
                    errors.append(f"{os.path.basename(p)}: {e}")
            if n:
                self.log(f"Deleted {n} error log(s)")
                self.save()
            return {"deleted": n, "errors": errors}

    # ---------- downloads inbox ----------
    def inbox(self, show_hidden=False):
        with self.lock:
            self.ensure_scanned()
            by_name = {}
            for rel in self.files:
                by_name.setdefault(os.path.basename(rel).lower(), []).append(rel)
            hidden = set(self.settings.get("inbox_hidden", []))
            items = []
            for d in self.settings.get("inbox_dirs", []):
                if not os.path.isdir(d):
                    continue
                try:
                    names = os.listdir(d)
                except OSError:
                    continue
                for fn in names:
                    ab = os.path.join(d, fn)
                    if not os.path.isfile(ab):
                        continue
                    ext = os.path.splitext(fn)[1].lower()
                    if ext in MOD_EXTS:
                        kind, contents = "file", [fn]
                    elif ext == ".zip":
                        contents = zip_sims_members(ab)
                        if not contents:
                            continue
                        kind = "zip"
                    elif ext in (".rar", ".7z"):
                        kind, contents = "archive", []
                    else:
                        continue
                    if ab in hidden and not show_hidden:
                        continue
                    page, dl = read_download_source(ab)
                    updates = sorted({r for c in contents for r in by_name.get(os.path.basename(c).lower(), [])})
                    st = os.stat(ab)
                    guess = ""
                    if kind == "file" and ext == ".package":
                        guess = analyze_package(ab)["category"]
                    items.append({
                        "path": ab, "name": fn, "kind": kind, "size": st.st_size,
                        "date": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                        "mtime": st.st_mtime, "contents": [os.path.basename(c) for c in contents[:60]],
                        "count": len(contents), "source_url": page, "download_url": dl,
                        "site": site_from_url(page), "creator": guess_creator(page),
                        "updates": updates, "hidden": ab in hidden, "category": guess,
                        "folder": self._auto_folder(ab, kind, guess),
                    })
            items.sort(key=lambda i: -i["mtime"])
            return items

    def _auto_folder(self, path, kind, category):
        stem = clean_name(os.path.splitext(os.path.basename(path))[0])
        if kind == "zip" or path.lower().endswith(".ts4script"):
            return stem
        if self.settings.get("loose_install") == "flat":
            return ""
        return {"CAS": "CAS", "Build/Buy": "Build Buy", "Gameplay": "Gameplay"}.get(category, "Other CC")

    def hide_inbox(self, paths, hide=True):
        with self.lock:
            h = set(self.settings.get("inbox_hidden", []))
            h = (h | set(paths)) if hide else (h - set(paths))
            # forget hidden files that no longer exist
            self.settings["inbox_hidden"] = sorted(p for p in h if os.path.exists(p))
            self.save_settings()
            return {"ok": True}

    def _extract_zip(self, zpath, target_dir, update_map):
        """Extract sims files from a zip, flattened, into target_dir. Files whose
        name matches an installed mod replace it in place (update_map: name->abs)."""
        written = []
        with zipfile.ZipFile(zpath) as z:
            members = [m for m in z.infolist() if not m.is_dir()
                       and os.path.splitext(m.filename)[1].lower() in MOD_EXTS
                       and "__MACOSX" not in m.filename]
            used = set()
            for m in members:
                base = clean_name(os.path.basename(m.filename.replace("\\", "/")), "file")
                if base.lower() in used:
                    parent = clean_name(os.path.basename(os.path.dirname(m.filename.replace("\\", "/"))), "x")
                    base = f"{parent} - {base}"
                used.add(base.lower())
                dst = update_map.get(base.lower()) or os.path.join(target_dir, base)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                tmp = dst + ".s4tmp"
                with z.open(m) as src, open(tmp, "wb") as out:
                    shutil.copyfileobj(src, out)
                os.replace(tmp, dst)
                written.append(dst)
        return written

    def install(self, items):
        """items: [{path, folder, source_url, creator, remove_original}]"""
        with self.lock:
            if not os.path.isdir(self.mods_dir):
                raise ValueError("Mods folder not found - check Settings.")
            self.ensure_scanned()
            inbox_paths = {i["path"] for i in self.inbox(show_hidden=True)}
            results, errors = [], []
            for it in items:
                path = it.get("path", "")
                if path not in inbox_paths:
                    errors.append(f"{os.path.basename(path)}: not found in your downloads folders")
                    continue
                try:
                    # existing installs with the same file name get updated in place
                    update_map = {}
                    for rel, fi in self.files.items():
                        update_map.setdefault(os.path.basename(rel).lower(), fi["abs"])
                    if not it.get("update", True):
                        update_map = {}
                    folder = norm(it.get("folder") or "")
                    folder = "/".join(clean_name(p) for p in folder.split("/") if p.strip())
                    target = os.path.join(self.mods_dir, *folder.split("/")) if folder else self.mods_dir
                    ext = os.path.splitext(path)[1].lower()
                    if ext == ".zip":
                        written = self._extract_zip(path, target, update_map)
                    elif ext in MOD_EXTS:
                        base = clean_name(os.path.basename(path), "file")
                        dst = update_map.get(base.lower()) or os.path.join(target, base)
                        os.makedirs(os.path.dirname(dst), exist_ok=True)
                        shutil.copy2(path, dst + ".s4tmp")
                        os.replace(dst + ".s4tmp", dst)
                        written = [dst]
                    else:
                        errors.append(f"{os.path.basename(path)}: extract .rar/.7z files with 7-Zip first")
                        continue
                    page = (it.get("source_url") or "").strip()
                    dl = it.get("download_url") or ""
                    if not page:
                        page, dl = read_download_source(path)
                    for w in written:
                        ab = os.path.abspath(w)
                        if ab.startswith(os.path.abspath(self.disabled_dir) + os.sep):
                            rel = norm(os.path.relpath(ab, self.disabled_dir))
                        else:
                            rel = norm(os.path.relpath(ab, self.mods_dir))
                        existed = rel in self.mods
                        rec = self.mods.setdefault(rel, dict(NEW_RECORD, tags=[]))
                        rec["sig"] = ""  # force re-analysis
                        if existed:
                            rec["updated"] = today()
                            if rec.get("status") in ("update", "broken"):
                                rec["status"] = ""
                        else:
                            rec["added"] = today()
                        rec["last_checked"] = today()
                        if page:
                            rec["source_url"], rec["download_url"] = page, dl
                            rec["site"] = site_from_url(page)
                        creator = (it.get("creator") or "").strip() or guess_creator(page)
                        if creator:
                            rec["creator"] = creator
                        results.append({"rel": rel, "updated": existed})
                    if it.get("remove_original"):
                        os.remove(path)
                    else:
                        h = set(self.settings.get("inbox_hidden", []))
                        h.add(path)
                        self.settings["inbox_hidden"] = sorted(h)
                except (OSError, zipfile.BadZipFile) as e:
                    errors.append(f"{os.path.basename(path)}: {e}")
            self.save_settings()
            self.scan()
            n_new = sum(1 for r in results if not r["updated"])
            n_upd = len(results) - n_new
            if results:
                self.log(f"Installed {n_new} new file(s), updated {n_upd}")
            return {"installed": n_new, "updated": n_upd, "files": results, "errors": errors}

    # ---------- cache cleaner ----------
    CACHE_FILES = ("localthumbcache.package", "avatarcache.package", "localsimtexturecache.package")
    CACHE_DIRS = ("cache", "cachestr", "onlinethumbnailcache", "lotcachedata", "cachewebkit")

    def cache_info(self):
        items = []
        for fn in self.CACHE_FILES:
            p = os.path.join(self.sims_dir, fn)
            if os.path.isfile(p):
                items.append({"name": fn, "size": os.path.getsize(p)})
        for dn in self.CACHE_DIRS:
            p = os.path.join(self.sims_dir, dn)
            if os.path.isdir(p):
                size = 0
                for dp, _, fns in os.walk(p):
                    for fn in fns:
                        try:
                            size += os.path.getsize(os.path.join(dp, fn))
                        except OSError:
                            pass
                items.append({"name": dn + "/ (contents)", "size": size})
        return {"items": items, "total": sum(i["size"] for i in items)}

    def clean_cache(self):
        if game_running():
            raise ValueError("Close The Sims 4 first - the cache is in use while the game runs.")
        freed, errors = 0, []
        for fn in self.CACHE_FILES:
            p = os.path.join(self.sims_dir, fn)
            if os.path.isfile(p):
                try:
                    s = os.path.getsize(p); os.remove(p); freed += s
                except OSError as e:
                    errors.append(str(e))
        for dn in self.CACHE_DIRS:
            p = os.path.join(self.sims_dir, dn)
            if not os.path.isdir(p):
                continue
            for entry in os.listdir(p):
                ep = os.path.join(p, entry)
                try:
                    if os.path.isdir(ep):
                        for dp, _, fns in os.walk(ep):
                            for fn in fns:
                                freed += os.path.getsize(os.path.join(dp, fn))
                        shutil.rmtree(ep)
                    else:
                        s = os.path.getsize(ep); os.remove(ep); freed += s
                except OSError as e:
                    errors.append(str(e))
        self.log(f"Cleared cache ({human_size(freed)})")
        self.save()
        return {"freed": freed, "errors": errors}

    # ---------- backups ----------
    def list_backups(self):
        d = self.settings["backup_dir"]
        out = []
        for p in glob.glob(os.path.join(d, "Sims4Backup_*.zip")):
            st = os.stat(p)
            out.append({"name": os.path.basename(p), "size": st.st_size,
                        "time": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")})
        out.sort(key=lambda b: b["name"], reverse=True)
        return out

    def start_backup(self, parts):
        job = Job("backup")
        self.jobs[job.id] = job

        def run():
            try:
                job.result = self._backup(parts, job)
                job.message = "Backup finished"
            except Exception as e:  # report any failure to the UI
                job.error = str(e)
            job.progress = 1.0
            job.done = True

        threading.Thread(target=run, daemon=True).start()
        return job.as_dict()

    def _backup(self, parts, job):
        allowed = {"Mods": "Mods", "Mods_Disabled": "Mods_Disabled", "Saves": "saves", "Tray": "Tray",
                   "Screenshots": "Screenshots"}
        folders = [allowed[p] for p in parts if p in allowed]
        if not folders:
            raise ValueError("Pick at least one thing to back up.")
        files = []
        for f in folders:
            root = os.path.join(self.sims_dir, f)
            for dp, _, fns in os.walk(root):
                for fn in fns:
                    files.append(os.path.join(dp, fn))
        os.makedirs(self.settings["backup_dir"], exist_ok=True)
        name = "Sims4Backup_" + datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S") + "_" + "-".join(parts) + ".zip"
        path = os.path.join(self.settings["backup_dir"], name)
        total = sum(os.path.getsize(f) for f in files) or 1
        done = 0
        with zipfile.ZipFile(path + ".part", "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            for f in files:
                arc = os.path.relpath(f, self.sims_dir)
                try:
                    z.write(f, arc)
                except OSError:
                    continue
                done += os.path.getsize(f)
                job.progress = done / total
                job.message = f"Backing up... {human_size(done)} of {human_size(total)}"
        os.replace(path + ".part", path)
        # keep only the newest N backups
        keep = max(1, int(self.settings.get("keep_backups") or 5))
        for old in self.list_backups()[keep:]:
            try:
                os.remove(os.path.join(self.settings["backup_dir"], old["name"]))
            except OSError:
                pass
        self.log(f"Backup made: {name}")
        self.save()
        return {"name": name, "size": os.path.getsize(path), "files": len(files)}

    def job(self, jid):
        j = self.jobs.get(jid)
        return j.as_dict() if j else {"error": "unknown job", "done": True}

    # ---------- launching ----------
    def launch_game(self):
        exe = self.settings.get("game_exe")
        if exe and os.path.isfile(exe):
            subprocess.Popen([exe], cwd=os.path.dirname(exe))
            return {"how": "exe"}
        candidates = [
            r"C:\Program Files\EA Games\The Sims 4\Game\Bin\TS4_x64.exe",
            r"C:\Program Files (x86)\Origin Games\The Sims 4\Game\Bin\TS4_x64.exe",
        ]
        steam = r"C:\Program Files (x86)\Steam\steamapps\common\The Sims 4\Game\Bin\TS4_x64.exe"
        if os.path.isfile(steam):
            webbrowser.open(f"steam://rungameid/{STEAM_APP_ID}")
            return {"how": "steam"}
        for c in candidates:
            if os.path.isfile(c):
                subprocess.Popen([c], cwd=os.path.dirname(c))
                return {"how": "exe"}
        raise ValueError("Couldn't find the game. Set the path to TS4_x64.exe in Settings "
                         "(it's in your game folder under Game\\Bin).")

    # ---------- stats + export ----------
    def stats(self):
        with self.lock:
            mods = self.mod_list()
            def tally(key):
                t = {}
                for m in mods:
                    k = m[key] or ("(no source yet)" if key == "site" else "(unknown)")
                    e = t.setdefault(k, [0, 0])
                    e[0] += 1
                    e[1] += m["size"]
                return sorted(([k, v[0], v[1]] for k, v in t.items()), key=lambda x: -x[1])
            return {
                "by_category": tally("category"), "by_site": tally("site")[:15],
                "by_creator": [c for c in tally("creator") if c[0] != "(unknown)"][:15],
                "largest": [[m["rel"], m["size"]] for m in sorted(mods, key=lambda m: -m["size"])[:10]],
                "unsourced": sum(1 for m in mods if "unsourced" in m["flags"]),
                "history": list(reversed(self.history[-40:])),
            }

    def export_csv(self):
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["File", "Enabled", "Category", "Creator", "Site", "Source URL", "Version", "Tags",
                    "Status", "Added", "Updated", "Last checked", "Size (bytes)", "Notes"])
        for m in self.mod_list():
            w.writerow([m["rel"], "yes" if m["enabled"] else "no", m["category"], m["creator"], m["site"],
                        m["source_url"], m["version"], ", ".join(m["tags"]), m["status"], m["added"],
                        m["updated"], m["last_checked"], m["size"], m["notes"]])
        return buf.getvalue()

    def import_csv(self, text):
        """Bring details back in from an exported CSV (matches by file path, then file name)."""
        with self.lock:
            self.ensure_scanned()
            by_name = {}
            for rel in self.files:
                by_name.setdefault(os.path.basename(rel).lower(), []).append(rel)
            n = 0
            for row in csv.DictReader(io.StringIO(text)):
                rel = norm(row.get("File", ""))
                targets = [rel] if rel in self.mods else by_name.get(os.path.basename(rel).lower(), [])
                for t in targets:
                    rec = self.mods[t]
                    if row.get("Source URL"):
                        rec["source_url"] = row["Source URL"]; rec["site"] = site_from_url(row["Source URL"])
                    for col, key in (("Creator", "creator"), ("Version", "version"), ("Notes", "notes"),
                                     ("Status", "status"), ("Last checked", "last_checked")):
                        if row.get(col):
                            rec[key] = row[col]
                    if row.get("Tags"):
                        rec["tags"] = [t.strip() for t in row["Tags"].split(",") if t.strip()]
                    n += 1
            self.save()
            return {"matched": n}

    # ---------- creators & sources ----------
    def group_key(self, rel, split=None):
        parts = rel.split("/")
        if split is None:
            split = {f.lower() for f in self.settings.get("split_folders", [])}
        if len(parts) > 1 and parts[0].strip().lower() not in GENERIC_FOLDERS and parts[0].lower() not in split:
            return "folder:" + parts[0]
        if len(parts) > 1 and parts[0].lower() in split:
            return "name:" + parts[0] + "/" + name_prefix(parts[-1])
        return "name:" + name_prefix(parts[-1])

    def import_mod_manager(self, db_path="", overwrite=False):
        """Copy links + creator names from the old 'Sims 4 Mod Manager' (CurseForge) database."""
        import sqlite3
        import tempfile
        db_path = db_path or find_mod_manager_db()
        if not db_path or not os.path.isfile(db_path):
            raise ValueError("Couldn't find Sims 4 Mod Manager's data (db_cc.sqlite).")
        with self.lock:
            self.scan()
            tmp = os.path.join(tempfile.gettempdir(), "s4mt_mm_copy.sqlite")
            shutil.copy2(db_path, tmp)  # copy so we never touch or lock the original
            try:
                con = sqlite3.connect(tmp)
                rows = con.execute(
                    "select f.name, f.size, cf.link, cf.primaryAuthor, cf.name from Files f "
                    "join CurseForge cf on cf.id = f.cf_id where f.cf_id > 0 and cf.link is not null").fetchall()
                con.close()
            finally:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            by_name = {}
            for name, size, link, author, title in rows:
                by_name.setdefault((name or "").lower(), []).append((size, link, author, title))
            linked = creators = 0
            for rel, fi in self.files.items():
                hits = by_name.get(os.path.basename(rel).lower())
                if not hits:
                    continue
                best = next((h for h in hits if h[0] == fi["size"]), hits[0])
                _, link, author, title = best
                rec = self.mods.get(rel)
                if rec is None:
                    continue
                if link and (overwrite or not rec.get("source_url")):
                    rec["source_url"] = link
                    rec["site"] = site_from_url(link)
                    linked += 1
                if author and not str(author).startswith("user-") and (overwrite or not rec.get("creator")):
                    rec["creator"] = author
                    creators += 1
            self.log(f"Imported from Sims 4 Mod Manager: {linked} link(s), {creators} creator name(s)")
            self.save()
            return {"links": linked, "creators": creators, "db": db_path}

    def creator_groups(self):
        with self.lock:
            self.ensure_scanned()
            groups = {}
            split = {f.lower() for f in self.settings.get("split_folders", [])}
            for rel, fi in self.files.items():
                rec = self.mods.get(rel, {})
                key = self.group_key(rel, split)
                g = groups.setdefault(key, {"key": key, "kind": key.split(":", 1)[0], "label": key.split(":", 1)[1],
                                            "files": 0, "unsourced": 0, "no_creator": 0, "size": 0,
                                            "_creators": {}, "_sites": {}, "_links": {}})
                g["files"] += 1
                g["size"] += fi["size"]
                stem = os.path.splitext(os.path.basename(rel))[0].strip(" !~_-[]()")
                g["_whole"] = g.get("_whole", 0) + (stem.lower() == g["label"].rsplit("/", 1)[-1].lower())
                if not rec.get("source_url"):
                    g["unsourced"] += 1
                else:
                    g["_sites"][rec.get("site") or "?"] = g["_sites"].get(rec.get("site") or "?", 0) + 1
                if rec.get("creator"):
                    g["_creators"][rec["creator"]] = g["_creators"].get(rec["creator"], 0) + 1
                else:
                    g["no_creator"] += 1
            out = []
            for g in groups.values():
                cr = sorted(g.pop("_creators").items(), key=lambda x: -x[1])
                sites = sorted(g.pop("_sites").items(), key=lambda x: -x[1])
                g.pop("_links")
                g["creators"] = cr[:4]
                g["sites"] = sites[:3]
                whole = g.pop("_whole", 0)
                g["suggested"] = self._suggest(g["label"], cr, g["files"])
                if g["kind"] == "name" and not cr and whole == g["files"] and g["files"] < 2:
                    g["suggested"] = ""   # a lone file with no creator tag in its name
                out.append(g)
            out.sort(key=lambda g: (-g["unsourced"], -g["files"]))
            return out

    @staticmethod
    def _suggest(label, creators, files):
        tag = label.rsplit("/", 1)[-1]
        if tag == "(misc)":
            tag = ""
        norm_ = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())
        t = norm_(tag)
        if t:
            for name, _ in creators:              # a creator whose name matches the folder/tag wins
                n = norm_(name)
                if n and (t in n or n in t or (len(t) >= 3 and n.startswith(t[:4]))):
                    return name
        if creators and creators[0][1] >= 3 and creators[0][1] >= 0.25 * files:
            return creators[0][0]                 # clear majority
        return tag

    def split_folder(self, folder, split=True):
        with self.lock:
            cur = [f for f in self.settings.get("split_folders", []) if f.lower() != folder.lower()]
            if split:
                cur.append(folder)
            self.settings["split_folders"] = cur
            self.save_settings()
            return {"ok": True}

    def apply_group(self, key, creator="", url="", overwrite=False):
        with self.lock:
            self.ensure_scanned()
            creator = (creator or "").strip()
            url = (url or "").strip()
            if url and not re.match(r"^https?://", url, re.I):
                url = "https://" + url
            n = 0
            split = {f.lower() for f in self.settings.get("split_folders", [])}
            for rel in self.files:
                if self.group_key(rel, split) != key:
                    continue
                rec = self.mods.get(rel)
                if rec is None:
                    continue
                changed = False
                if creator and (overwrite or not rec.get("creator")):
                    rec["creator"] = creator; changed = True
                if url and (overwrite or not rec.get("source_url")):
                    rec["source_url"] = url; rec["site"] = site_from_url(url); changed = True
                n += changed
            self.save()
            return {"updated": n}

    def autofill_creators(self):
        """Give every creator-less mod its group's suggested creator name."""
        with self.lock:
            suggested = {g["key"]: g["suggested"] for g in self.creator_groups() if g["suggested"]}
            split = {f.lower() for f in self.settings.get("split_folders", [])}
            n, groups = 0, set()
            for rel in self.files:          # one pass over all files
                rec = self.mods.get(rel)
                if rec is None or rec.get("creator"):
                    continue
                key = self.group_key(rel, split)
                name = suggested.get(key)
                if name:
                    rec["creator"] = name
                    n += 1
                    groups.add(key)
            left = sum(1 for r in self.files if not self.mods.get(r, {}).get("creator"))
            self.log(f"Auto-filled creator names on {n} file(s)")
            self.save()
            return {"updated": n, "groups": len(groups), "left": left}

    def update_settings(self, new):
        with self.lock:
            for k in ("sims_dir", "backup_dir", "game_exe", "patch_date", "loose_install", "theme"):
                if k in new:
                    self.settings[k] = str(new[k]).strip()
            if "tour_done" in new:
                self.settings["tour_done"] = bool(new["tour_done"])
            if "keep_backups" in new:
                self.settings["keep_backups"] = max(1, min(100, int(new["keep_backups"] or 5)))
            if "inbox_dirs" in new:
                dirs = new["inbox_dirs"]
                if isinstance(dirs, str):
                    dirs = dirs.splitlines()
                self.settings["inbox_dirs"] = [d.strip() for d in dirs if d.strip()]
            self.save_settings()
            self.last_scan = 0
            return self.settings
