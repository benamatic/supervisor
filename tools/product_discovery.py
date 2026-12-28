"""Discover product entry points from repository-owned build metadata.

Discovery describes commands. It never executes CI scripts or establishes readiness.
"""
import json
from pathlib import PurePosixPath as P
import re
import shlex

# Recognize commands only. CI setup, credentials, publishing and shell programs are
# deliberately excluded from automatic local execution.
PATTERNS = (
    r"(?:\./|\.\\)?gradlew(?:\.bat)?\s+[^\n]+",
    r"dotnet\s+(?:test|build)\b[^\n]*",
    r"go\s+(?:test\b|run\s+build\.go\s+test\b)[^\n]*",
    r"cargo\s+(?:test|build)\b[^\n]*",
    r"(?:npm|pnpm|yarn)\s+(?:run\s+)?(?:test|build)(?:[:\w.-]*)\b[^\n]*",
    r"(?:python(?:3|\.exe)?\s+-m\s+(?:pytest|unittest)|pytest)\b[^\n]*",
    r"(?:cmake --build|ctest|msbuild|xcodebuild)\b[^\n]*",
    r"(?:vendor/bin/)?phpunit\b[^\n]*",
    r"composer\s+(?:run-script\s+)?test\b[^\n]*",
)

def workflow_defaults(lines):
    """Index job-level working directories once for all commands in a workflow."""
    result = []
    pending = default = "."
    for line in lines:
        result.append(default)
        if re.match(r"^  [\w-]+:\s*(?:#.*)?$", line) or re.match(r"^\s+defaults:\s*(?:#.*)?$", line):
            pending = default = "."
        elif re.match(r"^\s+steps:\s*(?:#.*)?$", line):
            default = pending
        else:
            match = re.match(r"^\s+working-directory:\s*([^#]+)", line)
            if match:
                pending = match.group(1).strip().strip("'\x22")
    return result


def workflow_entries(names, excerpts, root_system, add, excluded):
    """Collect safe CI commands within their declared working directories."""
    def consider(command, name, lines, i):
        if re.search(r"[;&|<>\x60$#\r\n]", command):
            return
        command = command.strip("'\x22")
        if not any(re.fullmatch(pattern, command, re.I) for pattern in PATTERNS):
            return
        try:
            argv = shlex.split(command, posix=True)
        except ValueError:
            return
        if not argv:
            return
        cwd = "."
        for following in lines[i+1: i+7]:
            m = re.match(r"^\s+working-directory:\s*([^#]+)", following)
            if m:
                cwd = m.group(1).strip().strip("'\x22")
                break
            if re.match(r"^\s*-\s", following):
                break
        if cwd == ".":
            cwd = defaults[i]
        tool = P(argv[0].replace("\\", "/")).name.lower()
        args = " ".join(argv[1:]).lower()
        # A hybrid product can have independently configured components. A CI
        # command is evidence for one only when its working directory has the
        # corresponding manifest. A CI helper alone is insufficient.
        prefix = "" if cwd == "." else cwd.rstrip("/") + "/"
        manifests_for_tool = {
            "go": ("go.mod",), "cargo": ("Cargo.toml",),
            "npm": ("package.json",), "pnpm": ("package.json",), "yarn": ("package.json",),
            "python": ("pyproject.toml", "pytest.ini", "setup.py", "tox.ini"),
            "python3": ("pyproject.toml", "pytest.ini", "setup.py", "tox.ini"),
            "pytest": ("pyproject.toml", "pytest.ini", "setup.py", "tox.ini"),
        }
        hybrid = any(prefix + manifest in names for manifest in manifests_for_tool.get(tool, ()))
        if root_system and not hybrid and tool not in ({"cmake", "ctest", "msbuild"} if root_system == "cmake"
                                                       else {"make", "cmake", "ctest"}):
            excluded.append({"argv": argv, "source": name, "cwd": cwd,
                             "reason": "CI command is outside the root product build system"})
            return
        if tool.startswith("gradlew"):
            kind = ("test" if re.search(r"(?:^|[:\s])(?:test\w*|\w*unittest\w*|connected\w*test\w*)(?:\s|$)", args)
                    else "build" if re.search(r"assemble|bundle|build", args) else "other")
        else:
            kind = ("test" if tool == "go" or re.search(r"(?:^|\s)test(?:[:\w.-]*)(?:\s|$)", args)
                    or tool in ("ctest", "pytest", "phpunit") or "--target check" in args else
                    "build" if re.search(r"\b(build|msbuild|assemble)\b", command, re.I) else "test")
        if kind != "other":
            add(argv, name, cwd, kind)

    for name in sorted(names):
        if not (name.startswith(".github/workflows/") and name.endswith((".yml", ".yaml"))):
            continue
        lines = excerpts.get(name, "").splitlines()
        defaults = workflow_defaults(lines)
        for i, line in enumerate(lines):
            match = re.match(r"^(\s*)(?:-\s*)?run:\s*(.+?)\s*$", line)
            if not match:
                continue
            indent, command = match.groups()
            if command in ("|", ">", "|-", ">-"):
                commands = []
                for following in lines[i+1:]:
                    if following.strip() and len(following) - len(following.lstrip()) <= len(indent):
                        break
                    if following.strip():
                        commands.append(following.strip())
            else:
                commands = [command]
            for command in commands:
                consider(command, name, lines, i)


def _root_build_system(names):
    return (
        "cmake"
        if "CMakeLists.txt" in names
        else "autotools"
        if {"configure.ac", "Makefile.am"} <= names
        else None
    )


def _configure_cmake(root_system, prerequisites, evidence):
    if root_system == "cmake":
        prerequisites.append(
            {
                "source": "CMakeLists.txt",
                "kind": "cmake",
                "cwd": ".",
                "target": evidence.get("desktop_target") or evidence.get("target_platform"),
                "reason": "Configure the root CMake build with its platform toolchain and dependencies before running CTest",
            }
        )
    elif root_system == "autotools":
        prerequisites.append(
            {
                "source": "configure.ac",
                "kind": "autotools",
                "cwd": ".",
                "target": evidence.get("desktop_target") or evidence.get("target_platform"),
                "reason": "Configure the root Autotools build with its dependencies before running make check",
            }
        )


def _discover_gradle(names, add):
    if "gradlew" in names or "gradlew.bat" in names:
        wrapper = "gradlew.bat" if "gradlew.bat" in names else "./gradlew"
        add([wrapper, "test"], "gradlew.bat" if wrapper.endswith(".bat") else "gradlew")


def _discover_dotnet(name, names, add):
    if any(
        n.endswith((".csproj", ".fsproj"))
        and (str(P(name).parent) == "." or n.startswith(str(P(name).parent) + "/"))
        for n in names
    ):
        add(["dotnet", "test", P(name).name], name, str(P(name).parent))
    elif any(n.endswith(".vcxproj") for n in names):
        add(["msbuild", P(name).name], name, str(P(name).parent), "build")


def _discover_build_files(root_system, root_first, manifests, add):
    for name in [] if root_system else root_first([n for n in manifests("go.mod") if P(n).name == "go.mod"]):
        add(["go", "test", "./..."], name, str(P(name).parent))
    for name in (
        [] if root_system else root_first([n for n in manifests("Cargo.toml") if P(n).name == "Cargo.toml"])
    ):
        add(["cargo", "test"], name, str(P(name).parent))


def _package_files(manifests, root_system, excerpts, names, root_first):
    package_names = [n for n in manifests("package.json") if P(n).name == "package.json"]
    if root_system:
        workflow_text = "\n".join(excerpts.get(n, "") for n in names if n.startswith(".github/workflows/"))
        package_names = [
            n
            for n in package_names
            if str(P(n).parent) != "."
            and re.search(
                r"working-directory:\s*['\x22]?" + re.escape(str(P(n).parent)) + r"['\x22]?(?:\s|$)",
                workflow_text,
            )
        ]
    else:
        package_names = root_first(package_names)
    return package_names


def _root_test_files(names, root_system, python_manifest):
    root_tests = sorted(
        n
        for n in names
        if P(n).name.startswith("test_")
        and n.endswith(".py")
        and ("/" not in n or P(n).parts[0] in ("test", "tests"))
    )
    unconfigured_js_tests = any(re.search(r"\.(?:test|spec)\.[cm]?[jt]sx?$", n) for n in names)
    python_root = not root_system and (python_manifest or (bool(root_tests) and not unconfigured_js_tests))
    return root_tests, python_root


def _has_build_manifest(names):
    return any(n in names for n in ("go.mod", "Cargo.toml", "gradlew", "gradlew.bat")) or any(
        "/" not in n and n.endswith((".sln", ".slnx", ".vcxproj")) for n in names
    )


def _matching_tests(root_tests, directory):
    return [
        n
        for n in root_tests
        if str(P(n).parent) == directory or (directory != "." and n.startswith(directory + "/"))
    ]


def _ambiguous_tests(matches, excerpts):
    return not matches or any(re.search(r"^(?:async )?def test_", excerpts.get(n, ""), re.M) for n in matches)


def _check_directory(directory, names, argv):
    if directory != "." and directory + "/__init__.py" in names:
        argv.extend(["-t", "."])


def _python_projects(root_system, names):
    return (
        [] if root_system else [n for n in names if P(n).name in ("pyproject.toml", "pytest.ini", "setup.py")]
    )


def _contains_project(parent, manifest, python_manifests):
    return str(parent) == "." or any(P(n).parent == parent and n < manifest for n in python_manifests)


def _local_test_files(names, prefix, python_manifests, parent):
    return [
        n
        for n in names
        if n.startswith(prefix)
        and P(n).name.startswith("test_")
        and n.endswith(".py")
        and not any(
            n.startswith(str(P(other).parent) + "/")
            for other in python_manifests
            if P(other).parent != parent and str(P(other).parent).startswith(prefix)
        )
    ]


def _direct_tests(local_tests, parent, directory):
    return [n for n in local_tests if str(P(n).relative_to(parent).parent) == directory]


def _discovered_tests(found):
    return [r for r in found if r["kind"] == "test"]


def discover(evidence):
    names = set(evidence.get("files", []))
    excerpts = evidence.get("excerpts", {})
    found = []
    excluded = []
    prerequisites = []
    seen_commands = set()
    # CI often builds unrelated release utilities, documentation and web assets.
    # A root build system is stronger evidence of the product's entry point.
    root_system = _root_build_system(names)
    _configure_cmake(root_system, prerequisites, evidence)
    def add(argv, ref, cwd=".", kind="test", platform=None):
        if not argv or cwd.startswith(("/", "\\")) or ".." in P(cwd).parts:
            return
        row = dict(argv=argv, cwd=cwd, kind=kind, ref=ref, platform=platform,
                   source_id=evidence.get("source_id"),
                   target=evidence.get("target_platform") or evidence.get("desktop_target"))
        def canonical(args):
            return [args[0], *args[2:]] if len(args) > 2 and args[0] in ("npm", "pnpm", "yarn") and args[1] == "run" else args
        key = (tuple(canonical(argv)), cwd)
        if key not in seen_commands:
            seen_commands.add(key)
            found.append(row)

    workflow_entries(names, excerpts, root_system, add, excluded)

    # Root manifests take precedence over nested helpers. Multiple independent
    # modules are retained when no root aggregate exists.
    def manifests(suffix):
        return sorted((n for n in names if n.endswith(suffix)), key=lambda n: (len(P(n).parts), n))
    def root_first(items):
        return [n for n in items if "/" not in n] or items
    _discover_gradle(names, add)
    for name in root_first(manifests((".slnx", ".sln"))):
        _discover_dotnet(name, names, add)
    _discover_build_files(root_system, root_first, manifests, add)
    package_names = _package_files(manifests, root_system, excerpts, names, root_first)

    def check_script(kind, names, add, name):
        if scripts.get(kind) and "no test specified" not in str(scripts[kind]):
            manager = "pnpm" if "pnpm-lock.yaml" in names else "yarn" if "yarn.lock" in names else "npm"
            add([manager, "run", kind], name, str(P(name).parent), kind)

    for name in package_names:
        try:
            scripts = json.loads(excerpts.get(name, "{}")).get("scripts", {})
        except (ValueError, AttributeError):
            continue
        for kind in ("test", "build"):
            check_script(kind, names, add, name)
    # Python helper tests are relevant only for a Python product at the root.
    python_manifest = any(n in names for n in ("pyproject.toml", "setup.py", "setup.cfg", "pytest.ini", "tox.ini"))
    root_tests, python_root = _root_test_files(names, root_system, python_manifest)
    other_product = _has_build_manifest(names)
    if python_root and not other_product:
        config = "\n".join(excerpts.get(n, "") for n in ("pyproject.toml", "pytest.ini", "tox.ini", "setup.cfg"))
        if "pytest" in config or "pytest.ini" in names:
            add(["python", "-m", "pytest"], "pytest.ini" if "pytest.ini" in names else "pyproject.toml")
        else:
            for directory in (".", "test", "tests"):
                matches = _matching_tests(root_tests, directory)
                # A bare test function needs a framework-specific command; unittest
                # would silently collect zero tests. Let planning bind that command.
                if _ambiguous_tests(matches, excerpts):
                    continue
                argv = ["python", "-B", "-m", "unittest", "discover", "-s", directory, "-v"]
                _check_directory(directory, names, argv)
                add(argv, matches[0])
    # Nested Python products have their own working directory. Avoid treating
    # test files belonging to another nested manifest as tests for this one.
    python_manifests = _python_projects(root_system, names)
    for manifest in sorted(python_manifests):
        parent = P(manifest).parent
        if _contains_project(parent, manifest, python_manifests):
            continue
        prefix = str(parent) + "/"
        local_tests = _local_test_files(names, prefix, python_manifests, parent)
        if not local_tests:
            continue
        if "pytest" in excerpts.get(manifest, "").lower() or prefix + "pytest.ini" in names:
            add(["python", "-m", "pytest"], manifest, str(parent))
        else:
            directories = sorted({str(P(n).relative_to(parent).parent) for n in local_tests})
            for directory in directories:
                matches = _direct_tests(local_tests, parent, directory)
                if any(re.search(r"^(?:async )?def test_", excerpts.get(n, ""), re.M) for n in matches):
                    continue
                argv = ["python", "-B", "-m", "unittest", "discover", "-s", directory, "-v"]
                if directory != "." and (parent / directory / "__init__.py").as_posix() in names:
                    argv.extend(["-t", "."])
                add(argv, manifest, str(parent))
    tests = _discovered_tests(found)
    return {"entries": found, "tests": tests, "prerequisites": prerequisites, "excluded": excluded}
