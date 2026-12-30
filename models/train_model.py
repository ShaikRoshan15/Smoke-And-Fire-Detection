#!/usr/bin/env python
"""Train the fire / smoke image classifier from the dataset folder.

    python models/train_model.py                      # uses ./dataset (or $DATASET_DIR)
    python models/train_model.py --data D:\\my_data    # any folder that has one sub-folder per class

Steps: scan -> drop unreadable images -> group near-duplicates (so the same picture saved as
.jpg/.png/.jpeg can never land in two splits) -> stratified 80/10/10 split -> train with augmentation
-> evaluate once on the untouched test split -> save model + configs + metrics.
All numbers written to models/evaluation/ are measured, never hard-coded.
"""
import argparse
import csv
import json
import os
import random
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image, ImageFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import torch  # noqa: E402
import torch.nn as nn  # noqa: E402
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score  # noqa: E402
from sklearn.model_selection import StratifiedGroupKFold  # noqa: E402
from torch.utils.data import DataLoader, Dataset  # noqa: E402
from torchvision import transforms as T  # noqa: E402

from config import Config  # noqa: E402
from models.model_def import ARCHS, build_model, head_parameters  # noqa: E402

ImageFile.LOAD_TRUNCATED_IMAGES = False
Image.MAX_IMAGE_PIXELS = 100_000_000
IMG_EXT = {"." + e for e in Config.IMAGE_EXTENSIONS}
SPLIT_NAMES = {"train", "training", "test", "testing", "val", "valid", "validation"}
MEAN, STD = [0.485, 0.456, 0.406], [0.229, 0.224, 0.225]


# ----------------------------------------------------------------------------- dataset scanning
def find_class_folders(root: Path):
    """Return {class_name: [folders]}. Handles flat layouts and train/val/test/<class> layouts."""
    if not root.exists():
        sys.exit(f"[error] Dataset folder not found: {root}\n"
                 f"        Put your class folders inside it or pass --data <folder>.")
    top = [d for d in sorted(root.iterdir()) if d.is_dir() and not d.name.startswith(".")]

    # Dataset archives often place the split directories one level below a named wrapper.
    nested_splits = {}
    for split_dir in sorted(p for p in root.rglob("*") if p.is_dir()):
        if split_dir.name.lower() in SPLIT_NAMES:
            nested_splits.setdefault(split_dir.name.lower(), split_dir)
    if nested_splits and root not in (d.parent for d in top if d.name.lower() in SPLIT_NAMES):
        classes = {}
        for split_dir in nested_splits.values():
            for c in sorted(x for x in split_dir.iterdir() if x.is_dir() and not x.name.startswith(".")):
                classes.setdefault(c.name, []).append(c)
        if classes:
            print(f"[data] found nested split layout under: {root}")
            return classes

    if top and all(d.name.lower() in SPLIT_NAMES for d in top):
        classes = {}
        for d in top:
            for c in sorted(x for x in d.iterdir() if x.is_dir() and not x.name.startswith(".")):
                classes.setdefault(c.name, []).append(c)
        return classes  # pooled: we re-split ourselves, with leakage protection
    return {d.name: [d] for d in top}


def dhash(img: Image.Image) -> int:
    g = np.asarray(img.convert("L").resize((9, 8), Image.LANCZOS), dtype=np.int16)
    bits = (g[:, 1:] > g[:, :-1]).flatten()
    return int("".join("1" if b else "0" for b in bits), 2)


def scan(classes: dict):
    records, bad = [], []
    files = [(c, p) for c, folders in classes.items() for f in folders
             for p in sorted(f.rglob("*")) if p.is_file() and p.suffix.lower() in IMG_EXT]
    print(f"[scan] {len(files)} candidate image files in {len(classes)} classes: {list(classes)}")
    for i, (cls, p) in enumerate(files, 1):
        try:
            with Image.open(p) as im:
                im.verify()
            with Image.open(p) as im:
                im = im.convert("RGB")
                im.load()
                if min(im.size) < 16:
                    raise ValueError("image too small")
                records.append((str(p), cls, dhash(im)))
        except Exception as exc:
            bad.append((str(p), str(exc)[:80]))
        if i % 1000 == 0:
            print(f"[scan] {i}/{len(files)}")
    return records, bad


def group_duplicates(hashes, max_dist=4):
    """Group perceptual duplicates with a BK-tree instead of an O(n^2) scan."""
    n = len(hashes)
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    tree = {}

    def matches(index):
        target = hashes[index]
        found = []
        pending = [tree_root]
        while pending:
            node = pending.pop()
            node_hash = node["hash"]
            distance = int((target ^ node_hash).bit_count())
            if distance <= max_dist:
                found.append(node["index"])
            low, high = distance - max_dist, distance + max_dist
            pending.extend(child for key, child in node["children"].items()
                           if low <= key <= high)
        return found

    tree_root = None
    for i, value in enumerate(hashes):
        if tree_root is None:
            tree_root = {"hash": value, "index": i, "children": {}}
            continue
        node = tree_root
        while True:
            distance = int((value ^ node["hash"]).bit_count())
            if distance == 0:
                ra, rb = find(i), find(node["index"])
                if ra != rb:
                    parent[ra] = rb
                break
            child = node["children"].get(distance)
            if child is None:
                node["children"][distance] = {"hash": value, "index": i, "children": {}}
                break
            node = child

        for j in matches(i):
            ra, rb = find(i), find(j)
            if ra != rb:
                parent[ra] = rb

    return np.array([find(i) for i in range(n)])


# ----------------------------------------------------------------------------- data loading
class ImageDS(Dataset):
    def __init__(self, paths, labels, tf):
        self.paths, self.labels, self.tf = paths, labels, tf

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, i):
        with Image.open(self.paths[i]) as im:
            return self.tf(im.convert("RGB")), self.labels[i]


def transforms(size):
    norm = [T.ToTensor(), T.Normalize(MEAN, STD)]
    train = T.Compose([T.RandomResizedCrop(size, scale=(0.6, 1.0)), T.RandomHorizontalFlip(),
                       T.RandomRotation(15), T.ColorJitter(0.3, 0.3, 0.3, 0.03),
                       T.RandomApply([T.GaussianBlur(5)], p=0.2)] + norm)
    plain = T.Compose([T.Resize((size, size))] + norm)
    return train, plain


def run_epoch(model, loader, loss_fn, device, opt=None):
    model.train(opt is not None)
    tot, correct, n, preds, ys = 0.0, 0, 0, [], []
    with torch.set_grad_enabled(opt is not None):
        for x, y in loader:
            x, y = x.to(device), y.to(device)
            out = model(x)
            loss = loss_fn(out, y)
            if opt:
                opt.zero_grad()
                loss.backward()
                opt.step()
            tot += loss.item() * len(y)
            n += len(y)
            p = out.argmax(1)
            correct += (p == y).sum().item()
            preds += p.cpu().tolist()
            ys += y.cpu().tolist()
    return tot / n, correct / n, f1_score(ys, preds, average="macro"), ys, preds


def role_of(name: str) -> str:
    low = name.lower()
    if "smoke" in low:
        return "smoke"
    if ("fire" in low and "non fire" not in low and "non-fire" not in low
            and "non_fire" not in low) or "flame" in low:
        return "fire"
    return "none"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(Config.DATASET_DIR))
    ap.add_argument("--arch", default="resnet18", choices=ARCHS)
    ap.add_argument("--size", type=int, default=224)
    ap.add_argument("--epochs", type=int, default=12)
    ap.add_argument("--warmup-epochs", type=int, default=3)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--patience", type=int, default=4)
    ap.add_argument("--dup-dist", type=int, default=4, help="hash bits difference treated as duplicate")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    a = ap.parse_args()

    random.seed(a.seed); np.random.seed(a.seed); torch.manual_seed(a.seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"[info] device: {device}")

    # 1-2. inspect dataset, find classes, drop corrupt files
    classes = find_class_folders(Path(a.data))
    if len(classes) < 2:
        sys.exit("[error] Need at least two class folders (e.g. fire/, smoke/, neutral/).")
    records, bad = scan(classes)
    names = sorted(classes)
    roles = {n: role_of(n) for n in names}
    if "fire" not in roles.values() or "smoke" not in roles.values():
        print("[warn] No class name contains 'fire' or 'smoke'; the app can only report fire/smoke "
              "for classes with those words in the folder name.")
    paths = [r[0] for r in records]
    labels = np.array([names.index(r[1]) for r in records])
    print("[data] usable images per class:", {n: int((labels == i).sum()) for i, n in enumerate(names)})
    if bad:
        print(f"[data] excluded {len(bad)} unreadable/corrupt files")

    # 3. group duplicates, then split without leakage
    groups = group_duplicates([r[2] for r in records], a.dup_dist)
    n_dup = len(paths) - len(set(groups))
    print(f"[data] {n_dup} near-duplicate images kept together in the same split "
          f"({len(set(groups))} unique groups)")
    sgkf = StratifiedGroupKFold(n_splits=10, shuffle=True, random_state=a.seed)
    split = np.array(["train"] * len(paths), dtype=object)
    for k, (_, idx) in enumerate(sgkf.split(paths, labels, groups)):
        if k == 0:
            split[idx] = "test"
        elif k == 1:
            split[idx] = "val"
    assert not (set(groups[split == "train"]) & set(groups[split == "test"]))
    assert not (set(groups[split == "train"]) & set(groups[split == "val"]))
    assert not (set(groups[split == "val"]) & set(groups[split == "test"]))
    print("[split]", dict(Counter(split)))

    a.eval_dir = Config.EVAL_DIR
    Config.EVAL_DIR.mkdir(parents=True, exist_ok=True)
    with open(Config.EVAL_DIR / "split_manifest.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["path", "class", "split", "group"])
        for p, l, s, g in zip(paths, labels, split, groups):
            w.writerow([p, names[l], s, int(g)])

    tr_tf, plain_tf = transforms(a.size)
    mk = lambda s, tf, shuffle: DataLoader(  # noqa: E731
        ImageDS([p for p, x in zip(paths, split) if x == s], labels[split == s].tolist(), tf),
        batch_size=a.batch, shuffle=shuffle, num_workers=a.workers, persistent_workers=a.workers > 0)
    train_dl, val_dl, test_dl = mk("train", tr_tf, True), mk("val", plain_tf, False), mk("test", plain_tf, False)

    # 4. model + class-balanced loss
    model = build_model(a.arch, len(names), pretrained=True).to(device)
    counts = np.bincount(labels[split == "train"], minlength=len(names)).astype(float)
    weights = torch.tensor(counts.sum() / (len(names) * np.maximum(counts, 1)), dtype=torch.float32).to(device)
    loss_fn = nn.CrossEntropyLoss(weight=weights, label_smoothing=0.05)

    best, best_state, stale, history = (-1, 9e9), None, 0, []
    opt = None
    for ep in range(1, a.epochs + 1):
        if ep == 1:  # phase 1: train the new head only
            for p in model.parameters():
                p.requires_grad = False
            for p in head_parameters(model):
                p.requires_grad = True
            opt = torch.optim.AdamW(head_parameters(model), lr=1e-3, weight_decay=1e-4)
        if ep == a.warmup_epochs + 1:  # phase 2: fine-tune everything
            for p in model.parameters():
                p.requires_grad = True
            opt = torch.optim.AdamW(model.parameters(), lr=1e-4, weight_decay=1e-4)
            sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, a.epochs - a.warmup_epochs))
        t0 = time.time()
        tl, ta, tf1, *_ = run_epoch(model, train_dl, loss_fn, device, opt)
        vl, va, vf1, *_ = run_epoch(model, val_dl, loss_fn, device)
        if ep > a.warmup_epochs:
            sched.step()
        history.append(dict(epoch=ep, train_loss=tl, train_acc=ta, val_loss=vl, val_acc=va, val_macro_f1=vf1))
        print(f"[epoch {ep:02d}] train loss {tl:.3f} acc {ta:.3f} | val loss {vl:.3f} acc {va:.3f} "
              f"f1 {vf1:.3f} | {time.time() - t0:.0f}s")
        if (vf1, -vl) > (best[0], -best[1]):
            best, stale = (vf1, vl), 0
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
        else:
            stale += 1
            if ep > a.warmup_epochs and stale >= a.patience:
                print("[info] early stopping (validation F1 stopped improving)")
                break

    # 5. final, single evaluation on the independent test split
    model.load_state_dict(best_state)
    _, test_acc, test_f1, ys, ps = run_epoch(model, test_dl, loss_fn, device)
    report = classification_report(ys, ps, target_names=names, digits=4, output_dict=True, zero_division=0)
    text = classification_report(ys, ps, target_names=names, digits=4, zero_division=0)
    cm = confusion_matrix(ys, ps)
    metrics = {"test_accuracy": accuracy_score(ys, ps), "test_macro_f1": test_f1,
               "per_class": {n: report[n] for n in names}, "macro_avg": report["macro avg"],
               "weighted_avg": report["weighted avg"], "confusion_matrix": cm.tolist(),
               "classes": names, "test_images": len(ys), "history": history,
               "arch": a.arch, "image_size": a.size, "seed": a.seed}
    (Config.EVAL_DIR / "metrics.json").write_text(json.dumps(metrics, indent=2))
    (Config.EVAL_DIR / "classification_report.txt").write_text(
        f"Test accuracy: {metrics['test_accuracy']:.4f} on {len(ys)} held-out images\n\n{text}\n"
        f"Confusion matrix (rows=true, cols=predicted):\n{cm}\n")
    (Config.EVAL_DIR / "dataset_summary.json").write_text(json.dumps({
        "classes": names, "usable_per_class": {n: int((labels == i).sum()) for i, n in enumerate(names)},
        "excluded_corrupt": [{"file": f, "reason": r} for f, r in bad],
        "near_duplicates_grouped": int(n_dup), "split_counts": dict(Counter(split))}, indent=2))
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(5, 4))
        ax.imshow(cm, cmap="Blues")
        ax.set_xticks(range(len(names)), names, rotation=30); ax.set_yticks(range(len(names)), names)
        for (i, j), v in np.ndenumerate(cm):
            ax.text(j, i, v, ha="center", va="center")
        ax.set_xlabel("Predicted"); ax.set_ylabel("True"); fig.tight_layout()
        fig.savefig(Config.EVAL_DIR / "confusion_matrix.png", dpi=150)
    except Exception as exc:
        print("[warn] confusion-matrix image skipped:", exc)

    # 6. save model, mappings, preprocessing config, SHAP background
    torch.save({"state_dict": best_state, "arch": a.arch, "num_classes": len(names)}, Config.MODEL_FILE)
    Config.CLASS_MAP_FILE.write_text(json.dumps(
        {"classes": names, "idx_to_class": {str(i): n for i, n in enumerate(names)},
         "roles": {str(i): roles[n] for i, n in enumerate(names)}}, indent=2))
    Config.PREPROC_FILE.write_text(json.dumps({"image_size": a.size, "mean": MEAN, "std": STD}, indent=2))
    rng = np.random.default_rng(a.seed)
    train_paths = [p for p, x in zip(paths, split) if x == "train"]
    pick = rng.choice(len(train_paths), size=min(16, len(train_paths)), replace=False)
    bg = torch.stack([plain_tf(Image.open(train_paths[i]).convert("RGB")) for i in pick]).numpy()
    np.save(Config.SHAP_BACKGROUND_FILE, bg.astype(np.float32))

    print("\n" + text)
    print(f"TEST accuracy {test_acc:.4f} | macro-F1 {test_f1:.4f} on {len(ys)} images never used for training/selection")
    if test_acc < 0.95:
        print("[note] Test accuracy is below the 95% target. This is the real measured result; see "
              "models/evaluation/ and README (tips) rather than expecting it to be changed.")
    print(f"[done] model saved to {Config.MODEL_FILE}. Next: python app.py")


if __name__ == "__main__":
    main()
