"""Turn a locked Cargo library selection into the files and externs for rustc.wasm.

The two-target proc-macro build adapts rust-playground-inbrowser (THIRD_PARTY.md).
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib
from urllib.parse import unquote

import crate_notices
from toolchain import HOST, ROOT, TARGET

MACRO_TARGET = "wasm32-wasip1"
SHARED_FLAGS = ["-Ctarget-cpu=generic", "-Zshare-generics=yes"]


def cargo_json(command, cwd, env, *options):
    output = subprocess.check_output([*command, *options], cwd=cwd, env=env, text=True)
    return [json.loads(line) for line in output.splitlines()]


def artifacts(command, cwd, env, directory, suffixes):
    files = {}
    for msg in cargo_json(command, cwd, env, "--message-format=json-render-diagnostics"):
        if msg["reason"] != "compiler-artifact":
            continue
        paths = [p for p in map(Path, msg["filenames"])
                 if p.is_relative_to(directory) and p.suffix in suffixes]
        if paths:
            files[msg["package_id"]] = (msg, paths)
    return files


def selection(graph):
    """Expose the selected libraries and the names Cargo gives their direct dependencies."""
    units = graph["units"]
    roots = [units[i] for i in graph["roots"]]
    names, macros = {}, {}

    def expose(name, unit):
        if names.setdefault(name, unit["pkg_id"]) != unit["pkg_id"]:
            sys.exit(f"different packages use the name {name}; rename one in the input workspace")

    for root in roots:
        if root["platform"] != TARGET or not {"lib", "rlib"}.intersection(root["target"]["kind"]):
            sys.exit(f'expected a Rust library, got {root["pkg_id"]} ({root["target"]["kind"]})')
        expose(root["target"]["name"], root)
        for edge in root["dependencies"]:
            dep = units[edge["index"]]
            if not edge["noprelude"] and "custom-build" not in dep["target"]["kind"]:
                expose(edge["extern_crate_name"], dep)

    # Host-only build dependencies don't travel with a snippet. Macros used
    # transitively by a target library do, even if the snippet never names them.
    for unit in units:
        if unit["platform"] != TARGET:
            continue
        for edge in unit["dependencies"]:
            dep = units[edge["index"]]
            if "proc-macro" in dep["target"]["kind"]:
                macros[dep["pkg_id"]] = dep["features"]
    return names, macros


def package_path(pkg):
    source = pkg.rpartition("#")[0]
    if source.startswith("path+file://"):
        return Path(unquote(source.removeprefix("path+file://")))
    return None


def macro_dependency(pkg, features):
    path = package_path(pkg)
    if path is not None:
        name = tomllib.loads((path / "Cargo.toml").read_text())["package"]["name"]
        location = f"path = {json.dumps(str(path), ensure_ascii=False)}"
    elif pkg.startswith("registry+https://github.com/rust-lang/crates.io-index#"):
        spec = pkg.rpartition("#")[2]
        name, version = spec.split("@")
        location = f'version = "={version}"'
    else:
        sys.exit(f"unsupported proc-macro source: {pkg}")
    return (f'{{ package = "{name}", {location}, default-features = false, '
            f'features = {json.dumps(features)} }}')


def macro_edges(graph, macros):
    """Resolved dependencies below the macros, including build dependencies."""
    units = graph["units"]
    pending = [i for i, u in enumerate(units) if u["pkg_id"] in macros]
    seen, edges = set(), set()
    while pending:
        index = pending.pop()
        if index in seen:
            continue
        seen.add(index)
        unit = units[index]
        # Match across host and WASI, but not across Cargo targets. A build
        # script and its library can use different versions under one name.
        parent = (unit["pkg_id"], tuple(unit["target"]["kind"]), unit["mode"])
        for edge in unit["dependencies"]:
            child = edge["index"]
            edges.add((parent, edge["extern_crate_name"], units[child]["pkg_id"]))
            pending.append(child)
    return edges


def local_patches(workspace, edges):
    # Cargo reads [patch] only from the workspace root. Carry over active
    # path overrides without pulling unrelated workspace members into WASI.
    local = {package_path(pkg) for _, _, pkg in edges}
    manifest = tomllib.loads((workspace / "Cargo.toml").read_text())
    for key, patch in manifest.get("patch", {}).get("crates-io", {}).items():
        if "path" in patch:
            path = (workspace / patch["path"]).resolve()
            if path in local:
                name = patch.get("package", key)
                yield f'{json.dumps(key)} = {{ package = "{name}", path = {json.dumps(str(path), ensure_ascii=False)} }}'


def build_macros(tools, command, env, workspace, tmp, macros, graph):
    # A proc-macro selected as a root is host-only even with -Zdual-proc-macros.
    # Make the actual units dependencies of a disposable WASI package instead.
    bundle = tmp / "macros"
    bundle.mkdir()
    deps = [f"m{i} = {macro_dependency(pkg, features)}" for i, (pkg, features) in enumerate(macros.items())]
    locked = macro_edges(graph, macros)
    (bundle / "Cargo.toml").write_text(
        '[package]\nname = "websandbox-macros"\nversion = "0.0.0"\nedition = "2024"\n'
        '[workspace]\n[lib]\npath = "lib.rs"\n[dependencies]\n' + "\n".join(deps) +
        "\n[patch.crates-io]\n" + "\n".join(local_patches(workspace, locked)) + "\n")
    (bundle / "lib.rs").touch()
    # Keep the input lock untouched. Seed the temporary resolution with its
    # pins, not the newest versions that happen to be available today.
    shutil.copyfile(workspace / "Cargo.lock", bundle / "Cargo.lock")
    crt = tools.stage1 / "lib/rustlib" / MACRO_TARGET / "lib/self-contained"
    # rustc supplies `-flavor wasm` itself. Use stage 1's rust-lld directly,
    # not the gcc-ld wrapper (which adds the flag) or a separate WASI SDK.
    linker = tools.stage1 / "lib/rustlib" / HOST / "bin/rust-lld"
    macro_env = dict(env, CARGO_TARGET_WASM32_WASIP1_LINKER=str(linker),
                     CARGO_ENCODED_RUSTFLAGS="\x1f".join([
                         "-Ztranslate-remapped-path-to-local-path=no", "-Zwasm-proc-macros",
                         "-L", str(crt), f"-Clink-arg={crt}/crt1-reactor.o"]))
    target = bundle / "target"
    build = [*command, "--offline", "--target", MACRO_TARGET, "-Zdual-proc-macros", "--target-dir", target]
    # Adding the disposable root requires rewriting the lockfile copy. Check
    # Cargo's actual source/version choices before allowing any compilation.
    projected, = cargo_json(build, bundle, macro_env, "--unit-graph", "-Zunstable-options")
    changed = macro_edges(projected, macros) - locked
    if changed:
        (parent, kind, mode), name, dep = min(changed)
        sys.exit(f"WASI macro dependency not in the locked graph: {parent} "
                 f"({', '.join(kind)}, {mode}) uses {name} from {dep}")
    # The WASI libraries don't travel as separate files, but their code can
    # travel inside a proc macro. Keep their identities, not the disposable root.
    built = artifacts([*build, "--locked"], bundle, macro_env, target / MACRO_TARGET, {".wasm", ".rlib", ".rmeta"})
    manifests = {pkg: Path(msg["manifest_path"]) for pkg, (msg, _) in built.items()
                 if Path(msg["manifest_path"]) != bundle / "Cargo.toml"}
    by_manifest, files = {}, {}
    for pkg, features in macros.items():
        if pkg not in built or set(built[pkg][0]["features"]) != set(features):
            sys.exit(f"missing or mismatched WASI proc macro: {pkg} with features {features}")
        msg, paths = built[pkg]
        paths = [path for path in paths if path.suffix == ".wasm"]
        if not paths:
            sys.exit(f"missing WASI proc macro module: {pkg}")
        by_manifest[str(Path(msg["manifest_path"]).parent)] = str(paths[0])
        files[pkg] = paths
    index = bundle / "index.json"
    index.write_text(json.dumps(by_manifest))
    env.update(RUSTC_WRAPPER=str(ROOT / "wasm_macros.py"), WEBSANDBOX_MACROS=str(index))
    return files, manifests


def build_crates(tools, workspace, preset, tmp, jobs, plan):
    tools.configure()
    env = dict(os.environ, RUSTC=str(tools.stage1 / "bin/rustc"), RUSTC_ICE=str(tmp),
               CARGO_PROFILE_RELEASE_STRIP="false")
    command = [tools.cargo(), "build", "--release", "--lib", "-j", str(jobs),
               "--config", 'profile.release.trim-paths="all"']
    target = tmp / "target"
    build = [*command, "--locked", "--target", TARGET, "--target-dir", target]
    for package in preset["packages"]:
        build += ["-p", package]
    if not preset.get("default-features", True):
        build.append("--no-default-features")
    if preset.get("features"):
        build += ["--features", ",".join(preset["features"])]

    flags = [*SHARED_FLAGS, "-Ztranslate-remapped-path-to-local-path=no"]
    env["CARGO_ENCODED_RUSTFLAGS"] = "\x1f".join(flags)
    graph, = cargo_json(build, workspace, env, "--unit-graph", "-Zunstable-options")
    names, macros = selection(graph)
    packages, manifests = {}, {}
    if macros:
        packages, manifests = build_macros(tools, command, env, workspace, tmp, macros, graph)
        flags.append("-Zwasm-proc-macros")
        flags.extend(f"-Ldependency={paths[0].parent}" for paths in packages.values())
        env["CARGO_ENCODED_RUSTFLAGS"] = "\x1f".join(flags)
    libs = artifacts(build, workspace, env, target / TARGET, {".rlib", ".rmeta"})
    for pkg, (msg, paths) in libs.items():
        if {p.suffix for p in paths} != {".rlib", ".rmeta"}:
            sys.exit(f"expected both code and metadata for {pkg}")
        packages[pkg] = paths
        manifests[pkg] = Path(msg["manifest_path"])

    # Share generics in both directions: snippets link the instantiations
    # already compiled into the libraries. Only guest paths enter the plan.
    plan["args"] += [*SHARED_FLAGS, "-Ldependency=/deps"]
    if macros:
        plan["args"].append("-Zwasm-proc-macros")
    for name, pkg in sorted(names.items()):
        if pkg not in packages:
            sys.exit(f"missing target library for {name}: {pkg}")
        for path in packages[pkg]:
            plan["args"] += ["--extern", f"{name}=/deps/{path.name}"]
    files = {}
    for paths in packages.values():
        for path in paths:
            if files.setdefault(f"/deps/{path.name}", path) != path:
                sys.exit(f"ambiguous library filename: {path.name}")
    return files, crate_notices.render(tools, command[0], env, workspace, manifests)
