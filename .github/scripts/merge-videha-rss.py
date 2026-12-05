"""Reconcile the current issue with existing feed history without rolling back."""
import re
import sys
from datetime import datetime
from pathlib import Path
from xml.dom.minidom import parse
from xml.parsers.expat import ExpatError

ISSUE_GUID = re.compile(
    r"https://www\.videha\.co\.in/index\.htm#issue-([0-9]+)-([0-9]{4}-[0-9]{2}-[0-9]{2})"
)


def children(node, tag):
    return [
        child for child in node.childNodes
        if child.nodeType == child.ELEMENT_NODE and child.tagName == tag
    ]


def read_feed(path):
    doc = parse(str(path))
    if doc.documentElement.tagName != "rss":
        raise ValueError("not an RSS document")
    channel, = children(doc.documentElement, "channel")
    entries = []
    for item in children(channel, "item"):
        guid, = children(item, "guid")
        value = "".join(
            node.data for node in guid.childNodes
            if node.nodeType in (node.TEXT_NODE, node.CDATA_SECTION_NODE)
        ).strip()
        match = ISSUE_GUID.fullmatch(value)
        if match is None:
            raise ValueError("unexpected issue GUID")
        entries.append((int(match[1]), datetime.fromisoformat(match[2]).date(), item))
    if not entries:
        raise ValueError("RSS has no issue items")
    return doc, channel, entries


def read_optional_feed(path):
    try:
        return read_feed(path)
    except (OSError, ValueError, ExpatError) as exc:
        print(f"Ignoring unavailable or invalid optional feed {path}: {exc}", file=sys.stderr)
        return None


def snapshot(entries):
    return [(number, date, item.toxml()) for number, date, item in entries]


def merge(generated_path, existing_path, remote_path, output_path):
    generated = read_feed(generated_path)
    existing = read_feed(existing_path) if existing_path.exists() else None
    remote = read_optional_feed(remote_path)
    # Key by issue number. The checked-out homepage can correct the current
    # item (including its date); existing items take precedence for history.
    selected = {}
    for feed in (generated, existing, remote):
        if feed is not None:
            for entry in feed[2]:
                selected.setdefault(entry[0], entry)
    merged = [selected[number] for number in sorted(selected, reverse=True)]

    if existing is not None and snapshot(existing[2]) == snapshot(merged):
        result = existing_path.read_bytes()
    else:
        # Keep existing channel metadata and use the generator's build date
        # only when the actual issue list or item contents changed.
        doc, channel, originals = existing or generated
        build_date, = children(generated[1], "lastBuildDate")
        previous_dates = children(channel, "lastBuildDate")
        if previous_dates:
            channel.replaceChild(doc.importNode(build_date, True), previous_dates[0])
        else:
            channel.appendChild(doc.importNode(build_date, True))
        # Replace item nodes and their leading whitespace rather than adding
        # more blank lines with each sync.
        for _, _, item in originals:
            preceding = item.previousSibling
            if preceding is not None and preceding.nodeType == preceding.TEXT_NODE and not preceding.data.strip():
                channel.removeChild(preceding)
            channel.removeChild(item)
        for _, _, item in merged:
            channel.appendChild(doc.importNode(item, True))
            channel.appendChild(doc.createTextNode("\n"))
        result = doc.toxml(encoding="UTF-8") + b"\n"
    output_path.write_bytes(result)
    print(f"Latest Videha RSS issue: {merged[0][0]}; retained {len(merged)} issues.")


if __name__ == "__main__":
    merge(*map(Path, sys.argv[1:]))
