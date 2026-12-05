import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent

def require(condition, message):
    if not condition:
        raise ValueError(message)

def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def verify_manifest(root):
    manifest = read_json(root / "manifest.json")
    expected = manifest["files"]
    actual = {
        file.relative_to(root).as_posix()
        for file in root.rglob("*")
        if file.is_file() and file != root / "manifest.json"
        and "__pycache__" not in file.relative_to(root).parts
        and not file.relative_to(root).parts[0] in {".venv", "Прогон"}
        and not file.relative_to(root).parts[:2] == ("druzhba_project", "Variants")
    }
    require(actual == set(expected), f"Состав отличается в {root.name}")
    for name in sorted(actual):
        metadata = expected[name]
        file = root / name
        require(file.stat().st_size == metadata["bytes"], f"Размер изменился: {name}")
        require(sha256(file) == metadata["sha256"], f"SHA-256 не совпадает: {name}")

def verify_subject(name, subject, expected_count, expected_difficulty):
    folder = ROOT / "Данные" / name
    verify_manifest(folder)
    source = read_json(folder / "bank.json")
    bank = {task["taskId"]: task for task in source}
    structure = read_json(folder / "structure.json")
    index = read_json(folder / "variants.json")
    require(len(bank) == len(source), f"Дубликаты ID в банке {name}")
    require(index["subject_id"] == structure["subject_id"] == subject, f"Неверный предмет: {name}")
    require(len(index["variants"]) == 50, f"Ожидалось 50 вариантов {name}")
    require(len(structure["positions"]) == expected_count, f"Неверное число позиций {name}")
    for template in structure["templates"]:
        require((folder / template).is_file(), f"Отсутствует шаблон: {template}")
    signatures = set()
    content_hashes = set()
    visited_docs = set()
    for entry in index["variants"]:
        variant_id = entry["variant_id"]
        ids = tuple(entry["task_ids"])
        require(len(ids) == len(set(ids)) == expected_count == entry["task_count"], variant_id)
        require(ids not in signatures, f"Дубликат состава: {variant_id}")
        signatures.add(ids)
        tasks = [bank[task_id] for task_id in ids]
        require(entry["subject_id"] == subject and all(task["subjectId"] == subject for task in tasks), variant_id)
        levels = [task["difficulty"] for task in tasks]
        require(list(range(1, expected_count + 1)) == [task["positionId"] for task in tasks], variant_id)
        require(levels == entry["task_difficulties"] and sum(levels) == expected_difficulty == entry["difficulty"], variant_id)
        prototypes = [task["prototypeId"] for task in tasks]
        require(prototypes == entry["prototype_ids"], variant_id)
        if name == "math":
            require(len(set(prototypes[:5])) == 1, f"Разные прототипы на 1–5: {variant_id}")
        content = [(task["text"], task.get("image", [])) for task in tasks]
        packed = json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode()
        digest = hashlib.sha256(packed).hexdigest()
        require(digest == entry["content_sha256"] and digest not in content_hashes, f"Дубликат или несовпадение текста: {variant_id}")
        content_hashes.add(digest)
        path = (folder / entry["docx"]).resolve()
        require(path.parent == (folder / "variants").resolve() and path.suffix == ".docx", variant_id)
        require(path not in visited_docs, f"Один DOCX указан дважды: {variant_id}")
        visited_docs.add(path)
        with ZipFile(path) as doc:
            require(doc.testzip() is None and "word/document.xml" in doc.namelist(), f"Ошибки DOCX: {variant_id}")
    require(visited_docs == {p.resolve() for p in (folder / "variants").glob("*.docx")}, f"Лишние DOCX: {name}")
    print(f"{subject}: 50 документов, 50 уникальных составов, сумма сложности {expected_difficulty}")

if __name__ == "__main__":
    verify_manifest(ROOT)
    verify_subject("math", "MATH-OGE", 25, 75)
    verify_subject("phys", "PHYS-OGE", 22, 66)
    print("Комплект: 100 вариантов, состав и SHA-256 подтверждены.")
