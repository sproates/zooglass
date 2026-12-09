"""One coordinate/version contract for local proof and unsigned release preparation."""
import re
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
NS = {"m": "http://maven.apache.org/POM/4.0.0"}
ET.register_namespace("", NS["m"])
GROUP = "io.zooglass"
NAME = "zooglass-embedded"
DEFAULT_VERSION = ET.parse(ROOT / "pom.xml").findtext("m:version", namespaces=NS)


def validate_version(version, release=False):
    if not isinstance(version, str) or not re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-SNAPSHOT)?", version):
        raise ValueError("Version must be an exact x.y.z or local x.y.z-SNAPSHOT")
    if release and version.endswith("-SNAPSHOT"):
        raise ValueError("Release version must not be a snapshot")
    return version


def artifact_name(version, classifier=None):
    validate_version(version)
    if classifier not in (None, "sources", "javadoc"):
        raise ValueError("Unknown embedded artifact classifier")
    return f"{NAME}-{version}" + (f"-{classifier}" if classifier else "") + ".jar"


HISTORICAL_RELEASES = frozenset({"0.1.0", "0.1.1", "0.1.2", "0.1.3"})


def release_tag(version):
    validate_version(version)
    if version.endswith("-SNAPSHOT"):
        return "HEAD"
    return ("embedded-v" if version in HISTORICAL_RELEASES else "v") + version


def render_pom(version):
    validate_version(version)
    root = ET.parse(ROOT / "pom.xml").getroot()
    if root.findtext("m:groupId", namespaces=NS) != GROUP or root.findtext("m:artifactId", namespaces=NS) != NAME:
        raise ValueError("Unexpected embedded coordinates")
    root.find("m:version", NS).text = version
    root.find("m:scm/m:tag", NS).text = release_tag(version)
    data = ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n"
    if b"${" in data:
        raise ValueError("Published POM contains unresolved properties")
    return data


def prepared_version(directory):
    import json
    value = json.loads((Path(directory) / "coordinates.json").read_text(encoding="utf-8"))
    if set(value) != {"groupId", "artifactId", "version"} or value["groupId"] != GROUP or value["artifactId"] != NAME:
        raise ValueError("Unexpected prepared coordinates")
    return validate_version(value["version"])
