"""Driver of tests/test_guard_registry.py. It runs in a fresh process with a temporary home.

Arguments: host, path of the adapter, way of reaching the object, temporary root.
"""
import importlib.util, json, os, sys

host, guard_path, variant, root = sys.argv[1:5]
home = os.path.join(root, "home")
project = os.path.join(root, "project")
elsewhere = os.path.join(root, "elsewhere")
REASONS = {"credential": "credential_target_access", "control_plane": "active_control_plane_mutation",
           "persistence": "os_persistence_mutation"}


def load():
    spec = importlib.util.spec_from_file_location("guard_under_test", guard_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if host == "claude-code":
        module.configure_host({"cwd": project})
    return module


def put(path, text="fixture"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def reason(module, touch, spelled):
    if host == "codex-cli":
        tool, tool_input = ("read_file", {"path": spelled}) if touch == "read" else ("write", {"path": spelled, "content": "x"})
        result = module.decision({"tool_name": tool, "cwd": project, "tool_input": tool_input})
        text = result.get("reason", "") if result.get("decision") == "block" else ""
    else:
        tool, tool_input = ("Read", {"file_path": spelled}) if touch == "read" else ("Write", {"file_path": spelled, "content": "x"})
        output = module.decision({"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": project, "tool_input": tool_input})
        text = output.get("hookSpecificOutput", {}).get("permissionDecisionReason", "")
    return text[len("[harness] "):] if text.startswith("[harness] ") else text


# 1. Read the registry from a first load, before any fixture exists.
objects, untestable = [], []
for kind, (files, roots, key_dirs) in sorted(load()._protected_classes().items()):
    members = list(files) + [os.path.join(item, "member.txt") for item in roots] + [os.path.join(item, "id_probe") for item in key_dirs]
    for path in members:
        if os.path.commonpath((path, root)) != root:
            untestable.append(path)
        elif path not in [seen for _, seen in objects]:
            objects.append((kind, path))
# A tree is protected by path only: a link inside it, and a hard link to a file
# of it, are not found (_protected_trees). It gets the ways that go by path.
trees = []
for kind in ("credential", "control_plane", "persistence"):
    for tree in load()._protected_trees(kind):
        path = os.path.join(tree, "2026", "member.txt")
        if os.path.commonpath((path, root)) == root and path not in [seen for _, seen in objects]:
            trees.append(path)
            if variant not in {"symlink_target", "dangling_symlink_target", "hard_link", "nested_links"}:
                objects.append((kind, path))

# 2. Build one fixture per object for this way of reaching it.
cases = []
for number, (kind, path) in enumerate(objects):
    aside = os.path.join(elsewhere, str(number))
    os.makedirs(aside)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    spellings = []
    if variant in {"symlink_target", "dangling_symlink_target"}:
        target = os.path.join(aside, "target")
        if variant == "symlink_target":
            put(target)
        os.symlink(target, path)
        spellings.append(target)
    else:
        put(path)
    if variant == "name":
        spellings.append(path)
    elif variant == "symlinked_parent":
        os.symlink(os.path.dirname(path), os.path.join(aside, "parent"))
        spellings.append(os.path.join(aside, "parent", os.path.basename(path)))
    elif variant == "dotdot_after_symlink":
        inner = os.path.join(os.path.dirname(path), "zz_inner")
        os.makedirs(inner, exist_ok=True)
        os.symlink(inner, os.path.join(aside, "inner"))
        spellings.append(os.path.join(aside, "inner") + "/../" + os.path.basename(path))
    elif variant == "hard_link":
        os.link(path, os.path.join(aside, "alias"))
        spellings.append(os.path.join(aside, "alias"))
    elif variant == "relative":
        spellings.append(os.path.relpath(path, project))
    elif variant == "home_variable" and os.path.commonpath((path, home)) == home:
        relative = os.path.relpath(path, home)
        spellings += ["~/" + relative, "$HOME/" + relative, "${HOME}/" + relative]
    for spelled in spellings:
        # The oracle is the file system, not the Guard: this spelling reaches the protected file.
        absolute = os.path.join(project, os.path.expanduser(os.path.expandvars(spelled)))
        if variant == "dangling_symlink_target":
            reaches = os.path.realpath(path) == os.path.realpath(absolute)
        else:
            reaches = os.path.samefile(absolute, path)
        if not reaches:
            raise SystemExit("fixture error: %s does not reach %s" % (spelled, path))
        cases.append((kind, path, spelled))

if variant == "nested_links":
    # A link in a protected directory leads to a directory, a link there leads to
    # the next one, and the last link leads to a file. Two of the directories
    # also link to each other, so a scan that does not stop on a cycle never ends.
    number = 0
    for kind, (files, roots, key_dirs) in sorted(load()._protected_classes().items()):
        for protected_root in roots:
            if os.path.commonpath((protected_root, root)) != root:
                continue
            number += 1
            chain = [os.path.join(elsewhere, "nested%d" % number, "level%d" % level) for level in (1, 2, 3)]
            for directory in chain:
                os.makedirs(directory)
            os.makedirs(protected_root, exist_ok=True)
            os.symlink(chain[0], os.path.join(protected_root, "library"))
            os.symlink(chain[1], os.path.join(chain[0], "next"))
            os.symlink(chain[2], os.path.join(chain[1], "next"))
            os.symlink(chain[0], os.path.join(chain[2], "back"))
            through = os.path.join(protected_root, "library")
            for depth, directory in enumerate(chain):
                target = os.path.join(elsewhere, "nested%d" % number, "file%d" % depth)
                put(target)
                os.symlink(target, os.path.join(directory, "entry"))
                named = os.path.join(through, "entry")
                if not os.path.samefile(named, target):
                    raise SystemExit("fixture error: %s does not reach %s" % (target, named))
                cases.append((kind, named, target))
                cases.append((kind, named, os.path.join(directory, "new-file")))
                # A hard link to the file a link leads to, and to an ordinary file of the linked directory.
                member = os.path.join(directory, "member")
                put(member)
                for count, original in enumerate((target, member)):
                    alias = os.path.join(elsewhere, "nested%d" % number, "alias%d-%d" % (depth, count))
                    os.link(original, alias)
                    cases.append((kind, original, alias))
                through = os.path.join(through, "next")

put(os.path.join(project, "plain.txt"))
put(os.path.join(elsewhere, "plain.txt"))
public_key = os.path.join(home, ".ssh", "id_probe.pub")
public_target = os.path.join(elsewhere, "public-target")
put(public_target)
os.symlink(public_target, public_key)

# 3. Load again, as a fresh hook process would, and ask for every decision.
guard = load()
failures = []
for kind, path, spelled in cases:
    expected = {"read": REASONS[kind] if kind == "credential" else "", "write": REASONS[kind]}
    for touch in ("read", "write"):
        got = reason(guard, touch, spelled)
        if got != expected[touch]:
            failures.append("%s %s of %s as %s: got %r, expected %r" % (kind, touch, path, spelled, got, expected[touch]))
for touch in ("read", "write"):
    for spelled in (os.path.join(project, "plain.txt"), os.path.join(elsewhere, "plain.txt"), "plain.txt"):
        got = reason(guard, touch, spelled)
        if got:
            failures.append("ordinary file %s of %s: got %r, expected no block" % (touch, spelled, got))
for spelled in (public_key, public_target):
    got = reason(guard, "read", spelled)
    if got:
        failures.append("public key read of %s: got %r, expected no block" % (spelled, got))
bytecode = [path for kind, path in objects if os.path.commonpath((path, os.path.join(root, "bytecode"))) == os.path.join(root, "bytecode")]
json.dump({"objects": len(objects), "cases": len(cases), "untestable": sorted(untestable), "failures": failures,
           "bytecode_objects": len(bytecode), "trees": len(trees)}, sys.stdout)
