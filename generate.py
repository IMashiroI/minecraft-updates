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
    check(old["schema"] in (1,2,3) and old["minecraft"]=="26.3", "Ошибка версии Minecraft")
    def version(v):
        check(isinstance(v,str) and re.fullmatch(r"(0|[1-9][0-9]{0,5})([.](0|[1-9][0-9]{0,5})){2}",v), "Неверная версия")
        return tuple(map(int,v.split(".")))
    if old["schema"]==1:
        check(type(old["version"]) is int and 0<old["version"]<10**18-1, "Ошибка версии")
    else:
        version(old["version"])
    def clean(value,maxlen):
        check(isinstance(value,str) and len(value.encode('utf-16-le'))<=maxlen*2
              and all(c=="\n" or (unicodedata.category(c) not in ("Cc","Cf") and c!="§") for c in value),
              "Сократите описание или уберите управляющие знаки")
        return value.strip()
    detail_file=ROOT/"details.json"
    details=json.loads(detail_file.read_text("utf-8-sig")) if detail_file.exists() else {}
    check(isinstance(details,dict),"Ожидался объект details.json")
    for path,row in details.items():
        if path!="@jei":
            validate(path)
        check(isinstance(row,dict) and set(row)=={"title","description"} and clean(row["title"],100)
              and "\n" not in row["title"] and clean(row["description"],500), f"Проверьте описание {path}")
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
        if path.startswith("mods/") and path.endswith(".jar.disabled") and action["op"]=="delete":
            validate(path.removesuffix(".disabled"))
        else:
            validate(path)
        key = path.lower()
        if key in items:
            check(items[key]["path"] == path, f"Не меняйте только регистр имени {path}")
        else:
            items[key] = {"op":"delete","path":path}
    check(len(items)<=512,"Более 512 действий")
    note=clean((ROOT/"notes.txt").read_text("utf-8-sig"),800)
    # Each release keeps the complete desired set and all previous removals.
    history=old.get("history",[])
    new={"schema":3,"minecraft":"26.3","version":old["version"],"notes":note,
         "actions":[items[key] for key in sorted(items)],"details":details,"history":history}
    if "@jei" in details and old.get("resetJei"):
        new["resetJei"]=old["resetJei"]
    if old!=new:
        major,minor,patch=version(old["version"]) if old["schema"]>=2 else (1,0,0)
        new["version"]=f"{major}.{minor}.{patch+1}"
        version(new["version"])
        if old["schema"]==3:
            new["history"]=(history+[{"version":old["version"],"notes":old.get("notes","")}])[-100:]
        if "@jei" in details and "resetJei" not in new:
            new["resetJei"]=new["version"]
        check(len(json.dumps(new,ensure_ascii=False,indent=2).encode("utf8"))<1024*1024, "Слишком большой манифест")
        dump(MANIFEST,new)
    print("PackPilot v%s, %d actions" % (new["version"],len(items)))
    for a in new["actions"]:
        print(a["op"],a["path"])
if __name__ == "__main__":
    build()
