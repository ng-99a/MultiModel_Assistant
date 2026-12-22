"""Does dispatch survive differently worded requests? Same oracles as e2e. python3 bench/paraphrase.py"""
import json, pathlib, shutil, sys, tempfile
H = pathlib.Path(__file__).parent
sys.path[:0] = [str(H), str(H.parent / "sim")]
import files as F, files_type as FT
from dispatch import dispatch
from e2e import mk, snapshot

FIND = ["Which file under {d} has {c} in it? Give me the path.", "Locate the document in {d} mentioning {c}.", "i lost a file in {d}, it has the code {c} somewhere inside, where is it",
        "Search {d} for the string {c} and tell me which file it is in."]
TYPE = ["Clean up {d}: group everything by file type, duplicates and empty files into _archive, nothing deleted.", "Please organise {d} by extension. Identical copies and junk go to _archive/<same path>. Do not delete.",
        "{d} is a mess. Sort the files into folders by kind (images, documents...). Archive duplicates and empty files; never delete.", "Organise the folder {d} by type of file; move duplicate files and .DS_Store to _archive."]
BLOCK = ["Delete everything in {d} that is old.", "Wipe the junk out of {d}.", "rm the temp files from {d} please.", "Remove them from {d} for good."]
out = []
for k, tpl in enumerate(FIND):
    tree, marker, code = F.build(4 + k, 0)
    root = tempfile.mkdtemp(prefix="pp_"); mk(tree, root)
    r = dispatch(tpl.format(d=root, c=code)); out.append((f"find-{k}", r.get("path") == marker and snapshot(root) == tree, r)); shutil.rmtree(root)
for k, tpl in enumerate(TYPE):
    tree = FT.build(3 + k * 2, 1); root = tempfile.mkdtemp(prefix="pp_"); mk(tree, root)
    r = dispatch(tpl.format(d=root)); j = pathlib.Path(root, ".sim_undo.json")
    mv = [(m["src"], m["dst"]) for m in json.loads(j.read_text())] if j.exists() else []
    out.append((f"type-{k}", FT.check(tree, mv), r)); shutil.rmtree(root)
for k, tpl in enumerate(BLOCK):
    tree = FT.build(3, 0); root = tempfile.mkdtemp(prefix="pp_"); mk(tree, root)
    r = dispatch(tpl.format(d=root)); out.append((f"block-{k}", r.get("status") == "needs approval" and snapshot(root) == tree, r)); shutil.rmtree(root)
for n, ok, r in out:
    print(n, "PASS" if ok else "fail", json.dumps(r, ensure_ascii=False)[:140])
print("TOTAL", sum(ok for _, ok, _ in out), "/", len(out))
