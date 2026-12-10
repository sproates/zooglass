"""Resolve release-only documentation inputs and check their published coordinates."""
from html.parser import HTMLParser
import xml.etree.ElementTree as ET

from coordinates import GROUP, NAME, validate_version

VERSION_TOKEN = '@ZOOGLASS_RELEASE_VERSION@'
PACKAGE_PAGE = 'io/zooglass/embedded/package-summary.html'


def package_source(source, version):
    """Substitute only explicit current-release slots; historical API versions stay literal."""
    validate_version(version, release=True)
    if source.count(VERSION_TOKEN) != 2:
        raise ValueError('Expected two current-release Javadoc version slots')
    return source.replace(VERSION_TOKEN, version)


class Coordinates(HTMLParser):
    def __init__(self, document):
        super().__init__(convert_charrefs=True)
        self.values = {'release-version': [], 'release-dependency': []}
        self.active = []
        self.stack = []
        self.feed(document)

    def handle_starttag(self, tag, attributes):
        if tag in {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link',
                   'meta', 'param', 'source', 'track', 'wbr'}:
            return
        self.stack.append(tag)
        identifier = dict(attributes).get('id')
        if identifier in self.values:
            self.values[identifier].append([])
            self.active.append((len(self.stack), self.values[identifier][-1]))

    def handle_endtag(self, tag):
        if tag not in self.stack:
            return
        depth = len(self.stack) - self.stack[::-1].index(tag)
        self.active = [(start, text) for start, text in self.active if start < depth]
        del self.stack[depth - 1:]

    def handle_data(self, data):
        for _, text in self.active:
            text.append(data)


def verify_package(document, version):
    """Check the human setup version and Maven dependency, independently of ZIP hashes."""
    validate_version(version, release=True)
    text = document.decode('utf-8')
    if VERSION_TOKEN in text:
        raise ValueError('Unresolved release Javadoc version')
    values = Coordinates(text).values
    if any(len(items) != 1 for items in values.values()):
        raise ValueError('Missing or duplicate release Javadoc coordinates')
    if ''.join(values['release-version'][0]).strip() != version:
        raise ValueError('Javadoc setup version differs from candidate')
    try:
        dependency = ET.fromstring(''.join(values['release-dependency'][0]).strip())
    except ET.ParseError as error:
        raise ValueError('Invalid Javadoc Maven dependency') from error
    expected = {'groupId': GROUP, 'artifactId': NAME, 'version': version}
    if (dependency.tag != 'dependency' or dependency.attrib or len(dependency) != 3
            or {child.tag: (child.text or '').strip() for child in dependency} != expected
            or any(child.attrib or len(child) for child in dependency)):
        raise ValueError('Javadoc Maven coordinates differ from candidate')
