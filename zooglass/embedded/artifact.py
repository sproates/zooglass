"""The audited class and dependency boundary for the Java 25 packaging proof."""
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile
from coordinates import DEFAULT_VERSION, artifact_name, prepared_version


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "target/proof"
SERVICE = ROOT.parent / "target/zooglass.jar"
RUNTIME = ROOT.parent / "target/zooglass-runtime.jar"
ARTIFACT = artifact_name(DEFAULT_VERSION)
PROBE = "example.PackagingProbe"
PROBE_CLASS = Path("classes") / (PROBE.replace(".", "/") + ".class")
EXAMPLE = ROOT.parents[1] / "examples/embedded-orders"
EXAMPLE_MAIN = "example.EmbeddedOrders"
PROGRESS_EXAMPLE = ROOT.parents[1] / "examples/embedded-progress"
PROGRESS_MAIN = "example.EmbeddedProgress"
FACT_EXAMPLE = ROOT.parents[1] / "examples/embedded-facts"
FACT_MAIN = "example.EmbeddedFacts"
REGISTRATION_EXAMPLE = ROOT.parents[1] / "examples/embedded-registration"
REGISTRATION_MAIN = "example.EmbeddedRegistration"
EXTERNAL = {
    "jackson-annotations-2.21.jar",
    "jackson-core-3.1.7.jar",
    "jackson-databind-3.1.7.jar",
    "slf4j-api-2.0.18.jar",
    "sqlite-jdbc-3.54.1.0.jar",
}


def probe_identity(directory):
    """Bind the prepared probe to its sources and the independent Maven projects."""
    inputs = ["pom.xml", "classes.txt", "consumer/pom.xml", "consumer/PackagingProbe.java"]
    hashes = {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in inputs}
    hashes["version"] = prepared_version(directory)
    hashes["probe"] = sha256((directory / PROBE_CLASS).read_bytes()).hexdigest()
    for example, prefix, classes, fixtures in [
            (EXAMPLE, "example", "example-classes", ["configuration.json", "publications.json"]),
            (PROGRESS_EXAMPLE, "progress", "progress-classes", ["configuration.json", "publications.json", "controls.json"]),
            (FACT_EXAMPLE, "facts", "facts-classes", ["configuration.json", "publications.json", "controls.json",
                                                    "capacity-configuration.json", "capacity-publications.json",
                                                    "capacity-controls.json"]),
            (REGISTRATION_EXAMPLE, "registration", "registration-classes", [])]:
        for name in ["pom.xml", *fixtures]:
            hashes[prefix + "/" + name] = sha256((example / name).read_bytes()).hexdigest()
        for path in sorted((example / "src").rglob("*.java")):
            hashes[prefix + "/" + path.relative_to(example).as_posix()] = sha256(path.read_bytes()).hexdigest()
        for path in sorted((directory / classes).rglob("*")):
            if path.is_file():
                hashes[path.relative_to(directory).as_posix()] = sha256(path.read_bytes()).hexdigest()
    return hashes


def check_preparation(directory):
    recorded = json.loads((directory / "probe.json").read_text(encoding="utf-8"))
    if recorded != probe_identity(directory):
        raise ValueError("Consumer sources or classes changed; rerun explicit preparation")


def approved_entries(service_path=None, runtime_path=None):
    """Include the MIT notice, named top-level classes and their nested classes."""
    names = (ROOT / "classes.txt").read_text(encoding="utf-8").splitlines()
    families = {"io/zooglass/" + name.replace(".", "/") for name in names}
    selected = {"META-INF/LICENSE": (ROOT.parents[1] / "LICENSE").read_bytes()}
    with ZipFile(runtime_path or RUNTIME) as runtime, ZipFile(service_path or SERVICE) as service:
        for entry in runtime.infolist():
            name = entry.filename
            if not name.endswith(".class") or name[:-6].split("$", 1)[0] not in families:
                continue
            if name in selected:
                raise ValueError(f"Duplicate runtime class: {name}")
            data = runtime.read(entry)
            if data != service.read("BOOT-INF/classes/" + name):
                raise ValueError(f"Service and runtime class differ: {name}")
            selected[name] = data
    missing = sorted(name for name in families if name + ".class" not in selected)
    if missing:
        raise ValueError(f"Missing approved class families: {missing}")
    return selected


def check_archive(path, expected):
    with ZipFile(path) as archive:
        # Comparing sorted lists also detects duplicate entries.
        if sorted(archive.namelist()) != sorted(expected):
            raise ValueError("Embedded JAR differs from the approved class inventory")
        for name, data in expected.items():
            if archive.read(name) != data:
                raise ValueError(f"Embedded class differs from production: {name}")


def check_consumer(libraries, artifact):
    names = {path.name for path in libraries.iterdir()}
    expected = EXTERNAL | {artifact.name}
    if names != expected:
        raise ValueError(f"Unexpected consumer dependency inventory: {names ^ expected}")
    if (libraries / artifact.name).read_bytes() != artifact.read_bytes():
        raise ValueError("Consumer resolved a different embedded artifact")
    with ZipFile(SERVICE) as service:
        for name in EXTERNAL:
            if (libraries / name).read_bytes() != service.read("BOOT-INF/lib/" + name):
                raise ValueError(f"Consumer dependency differs from service: {name}")
