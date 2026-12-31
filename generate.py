"""PackPilot • standard library, Python >= 3.11. Run from any directory."""
from pathlib import Path
import hashlib, json, os, re, unicodedata, zipfile

ROOT = Path(__file__).resolve().parent
TYPES = {"mods": ".jar", "resourcepacks": ".zip", "shaderpacks": ".zip"}
MANIFEST = ROOT / "update.json"

def check(condition, message):
    if not condition:
        raise ValueError(message)

def validate(path):
    parts = path.split("/")
    check(len(parts) == 2 and parts[0] in TYPES, path)
    folder, name = parts
    check(re.fullmatch(r"[a-zA-Z0-9_+\[\]()-][a-zA-Z0-9_+. \[\]()-]{0,135}\.(jar|zip)", name)
          and name.endswith(TYPES[folder]) and ".." not in name
          and not name.lower().startswith("packpilot")
          and not re.fullmatch("con|prn|aux|nul|com[0-9]|lpt[0-9]", name.split(".")[0].strip().lower()),
          f"Недопустимое имя файла {path}")

def inspect(file, folder):
    check(not file.is_symlink() and file.is_file(), f"Ожидался файл {file}")
    check(file.stat().st_size <= 100*1024**2, f"{file.name} больше 100 МиБ. Используйте external.json")
    with zipfile.ZipFile(file) as z:
        names = z.namelist()
        if folder == "mods":
            check("fabric.mod.json" in names, f"{file.name} не Fabric-мод")
            meta = json.loads(z.read("fabric.mod.json"))
            check(meta.get("id") != "packpilot", "Уберите сам PackPilot из files/mods")
        elif folder == "resourcepacks":
            check("pack.mcmeta" in names, f"В корне {file.name} нет pack.mcmeta")
        else:
            check(any(n.startswith("shaders/") and not n.endswith("/") for n in names),
                  f"Нет содержимого shaders/ в {file.name}")
    with file.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def dump(path, obj):
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+"\n", encoding="utf-8", newline="\n")
    tmp.replace(path)

def build():
    old = json.loads(MANIFEST.read_text("utf-8-sig"))
    check(old["schema"] == 1 and old["minecraft"] == "26.3" and type(old["version"]) is int
          and 0 < old["version"] < 10**18-1, "Ошибка старого update.json")
    items = {}
    total = 0

    def add(entry):
        path = entry["path"]
        validate(path)
        key = path.lower()
        check(key not in items, f"Дубликат {path}")
        items[key] = {"op":"install", **entry}

    for folder in TYPES:
        source = ROOT/"files"/folder
        check(not source.is_symlink() and source.is_dir(), f"Восстановите папку {source} с .gitkeep")
        for file in source.iterdir():
            if file.name in {".gitkeep", ".DS_Store", "Thumbs.db"}:
                continue
            path = folder+"/"+file.name
            validate(path)
            add({"path":path, "sha256":inspect(file,folder)})
            total += file.stat().st_size
    check(total <= 2*1024**3, "Суммарный размер превышает 2 ГиБ")
    external = json.loads((ROOT/"external.json").read_text("utf-8-sig"))
    check(isinstance(external,list),"external.json должен содержать массив")
    for item in external:
        check(set(item) == {"path","url","sha256"} and re.fullmatch("[a-f0-9A-F]{64}",item["sha256"])
              and re.fullmatch(r"https://cdn\.modrinth\.com/data/[A-Za-z0-9_-]+/versions/[A-Za-z0-9_-]+/[A-Za-z0-9%._+~-]+",item["url"])
              and ".." not in item["url"], "Проверьте ссылку и SHA-256 в external.json")
        add({"path":item["path"],"sha256":item["sha256"].lower(),"url":item["url"]})

    for action in old["actions"]:
        path = action["path"]
        validate(path)
        key = path.lower()
        if key in items:
            check(items[key]["path"] == path, f"Не меняйте только регистр имени {path}")
        else:
            items[key] = {"op":"delete","path":path}
    check(len(items)<=512,"Более 512 действий")
    note = " ".join((ROOT/"notes.txt").read_text("utf-8-sig").split())
    check(len(note.encode("utf-16-le"))<=600 and not any(unicodedata.category(c) in ("Cc","Cf") or c=="§" for c in note),
          "Сократите notes.txt до 300 символов и уберите управляющие знаки")
    new = {"schema":1,"minecraft":"26.3","version":old["version"],"notes":note,
           "actions":[items[key] for key in sorted(items)]}
    if old != new:
        new["version"]+=1
        dump(MANIFEST,new)
    print("PackPilot v%d, %d actions" % (new["version"],len(items)))
    for a in new["actions"]:
        print(a["op"],a["path"])
    repo = os.environ.get("GITHUB_REPOSITORY")
    if repo:
        (ROOT/"client").mkdir(exist_ok=True)
        dump(ROOT/"client/packpilot.json", {"repository":repo, "branch":"main"})

if __name__ == "__main__":
    build()
